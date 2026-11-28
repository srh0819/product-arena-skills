#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pdfcore —— 纯标准库 PDF 读取与文本/坐标提取（零第三方依赖）。

设计取舍：
  * 只做「读」：解析间接对象、FlateDecode、字体 ToUnicode、内容流文本算子。
  * 不做完整 PDF 规范：不渲染、不解析全部滤镜、不支持加密（检测到就明确报错）。
  * 目标是「可核验」：每个文本片段都带页面号与 bbox，供上层的阅读顺序与证据映射使用。
"""
from __future__ import annotations

import re
import zlib
from dataclasses import dataclass, field

WS = b"\x00\t\n\x0c\r "


class PDFError(Exception):
    pass


@dataclass
class Ref:
    num: int
    gen: int = 0


@dataclass
class Stream:
    dict: dict
    raw: bytes


# --------------------------------------------------------------------------- 词法

class Lexer:
    """PDF 对象词法分析（够用版）。"""

    def __init__(self, data: bytes, pos: int = 0):
        self.d = data
        self.i = pos

    def skip_ws(self):
        d, n = self.d, len(self.d)
        while self.i < n:
            c = d[self.i]
            if c in WS:
                self.i += 1
            elif c == 0x25:  # % 注释
                while self.i < n and d[self.i] not in b"\r\n":
                    self.i += 1
            else:
                return

    def token(self):
        self.skip_ws()
        d, i = self.d, self.i
        if i >= len(d):
            return None
        c = d[i]
        if c == 0x2F:  # /Name
            j = i + 1
            while j < len(d) and d[j] not in WS and d[j] not in b"/[]()<>{}%":
                j += 1
            self.i = j
            # 名称去掉前导 '/'：字典键与 /Type 之类的值统一成不带斜杠的形式
            return d[i + 1:j].decode("latin-1")
        if c == 0x28:  # (string)
            return self._literal()
        if c == 0x3C:
            if d[i:i + 2] == b"<<":
                self.i = i + 2
                return "<<"
            return self._hexstring()
        if c == 0x3E and d[i:i + 2] == b">>":
            self.i = i + 2
            return ">>"
        if c in b"[]{}":
            self.i = i + 1
            return chr(c)
        # number / keyword
        j = i
        while j < len(d) and d[j] not in WS and d[j] not in b"/[]()<>{}%":
            j += 1
        if j == i:
            self.i = i + 1
            return chr(c)
        self.i = j
        s = d[i:j].decode("latin-1")
        try:
            return float(s) if ("." in s or "e" in s or "E" in s) else int(s)
        except ValueError:
            return s

    def _literal(self) -> bytes:
        d = self.d
        i = self.i + 1
        out = bytearray()
        depth = 1
        while i < len(d):
            c = d[i]
            if c == 0x5C:  # backslash
                i += 1
                if i >= len(d):
                    break
                e = d[i]
                mp = {0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}
                if e in mp:
                    out.append(mp[e]); i += 1
                elif 0x30 <= e <= 0x37:
                    oct_ = chr(e); i += 1
                    for _ in range(2):
                        if i < len(d) and 0x30 <= d[i] <= 0x37:
                            oct_ += chr(d[i]); i += 1
                        else:
                            break
                    out.append(int(oct_, 8) & 0xFF)
                elif e in b"\r\n":
                    i += 1
                else:
                    out.append(e); i += 1
                continue
            if c == 0x28:
                depth += 1
            elif c == 0x29:
                depth -= 1
                if depth == 0:
                    self.i = i + 1
                    return bytes(out)
            out.append(c)
            i += 1
        self.i = i
        return bytes(out)

    def _hexstring(self) -> bytes:
        d = self.d
        j = d.find(b">", self.i)
        if j < 0:
            j = len(d)
        h = re.sub(rb"[^0-9A-Fa-f]", b"", d[self.i + 1:j])
        if len(h) % 2:
            h += b"0"
        self.i = j + 1
        return bytes.fromhex(h.decode())


def parse_object(data: bytes, pos: int = 0):
    """解析一个对象（含嵌套数组/字典/引用）。"""
    lx = Lexer(data, pos)
    return _parse(lx)


def _parse(lx: Lexer):
    t = lx.token()
    return _parse_from(lx, t)


def _parse_from(lx: Lexer, t):
    if t == "[":
        arr = []
        while True:
            x = lx.token()
            if x is None or x == "]":
                return arr
            arr.append(_parse_from(lx, x))
    if t == "<<":
        dct = {}
        while True:
            k = lx.token()
            if k is None or k == ">>":
                return dct
            v = lx.token()
            dct[k] = _parse_from(lx, v)
    if isinstance(t, int):
        save = lx.i
        t2 = lx.token()
        if isinstance(t2, int):
            t3 = lx.token()
            if t3 == "R":
                return Ref(t, t2)
        lx.i = save
        return t
    return t


# --------------------------------------------------------------------------- 文档

class PDF:
    def __init__(self, path: str):
        with open(path, "rb") as f:
            self.data = f.read()
        if not self.data.startswith(b"%PDF"):
            raise PDFError("not a PDF file")
        if b"/Encrypt" in self.data:
            raise PDFError("encrypted PDF is not supported")
        self.objects: dict[int, object] = {}
        self._scan()
        self.pages = self._collect_pages()

    def _scan(self):
        for m in re.finditer(rb"(?<![0-9])(\d+)\s+(\d+)\s+obj\b", self.data):
            num = int(m.group(1))
            end = self.data.find(b"endobj", m.end())
            if end < 0:
                continue
            body = self.data[m.end():end]
            self.objects[num] = self._split_stream(body)
        self._expand_objstm()

    def _expand_objstm(self):
        """展开 /ObjStm 对象流：PDF 1.5+ 常把页面树、字体、内容放进压缩对象流。

        不处理它，现代 PDF 会表现为 pages=0（看起来像坏文件，其实是未展开）。
        """
        added = 0
        for num, obj in list(self.objects.items()):
            if not isinstance(obj, Stream):
                continue
            d = obj.dict
            if self.get(d.get("Type")) != "ObjStm":
                continue
            try:
                n = int(self.get(d.get("N")) or 0)
                first = int(self.get(d.get("First")) or 0)
                data = self.decode(obj)
            except Exception:
                continue
            if n <= 0 or first <= 0 or first > len(data):
                continue
            lx = Lexer(data[:first])
            pairs = []
            for _ in range(n):
                a = lx.token()
                b = lx.token()
                if not isinstance(a, int) or not isinstance(b, int):
                    break
                pairs.append((a, b))
            for onum, off in pairs:
                if onum in self.objects:
                    continue
                start = first + off
                if start >= len(data):
                    continue
                try:
                    o = parse_object(data[start:])
                except Exception:
                    continue
                if o is not None:
                    self.objects[onum] = o
                    added += 1
        self.objstm_expanded = added
        return added

    @staticmethod
    def _split_stream(body: bytes):
        si = body.find(b"stream")
        if si < 0:
            try:
                return parse_object(body)
            except Exception:
                return {}
        head = body[:si]
        p = si + 6
        if body[p:p + 2] == b"\r\n":
            p += 2
        elif body[p:p + 1] in (b"\n", b"\r"):
            p += 1
        ei = body.rfind(b"endstream")
        raw = body[p:ei] if ei > 0 else body[p:]
        try:
            dct = parse_object(head)
        except Exception:
            dct = {}
        if not isinstance(dct, dict):
            dct = {}
        return Stream(dct, raw)

    def get(self, o, depth: int = 0):
        if depth > 32:
            return None
        if isinstance(o, Ref):
            return self.get(self.objects.get(o.num), depth + 1)
        return o

    def decode(self, stream: Stream) -> bytes:
        d = stream.dict
        filters = self.get(d.get("Filter"))
        if filters is None:
            return stream.raw
        if not isinstance(filters, list):
            filters = [filters]
        data = stream.raw
        for f in filters:
            f = self.get(f)
            if f == "FlateDecode":
                data = _inflate(data)
            else:
                raise PDFError(f"unsupported filter {f}")
        return data

    # ---------------------------------------------------------------- 页面
    def _collect_pages(self) -> list[dict]:
        root = None
        for num, o in self.objects.items():
            oo = o.dict if isinstance(o, Stream) else o
            if isinstance(oo, dict) and self.get(oo.get("Type")) == "Catalog":
                root = oo
                break
        pages: list[dict] = []
        if root is not None:
            self._walk(self.get(root.get("Pages")), pages, {})
        if not pages:  # 回退：直接扫 /Type /Page
            for num in sorted(self.objects):
                o = self.objects[num]
                oo = o.dict if isinstance(o, Stream) else o
                if isinstance(oo, dict) and self.get(oo.get("Type")) == "Page":
                    pages.append(oo)
        return pages

    def _walk(self, node, out: list, inherited: dict):
        node = self.get(node)
        if not isinstance(node, dict):
            return
        inh = dict(inherited)
        for k in ("Resources", "MediaBox"):
            if k in node:
                inh[k] = node[k]
        kids = self.get(node.get("Kids"))
        if self.get(node.get("Type")) == "Pages" and isinstance(kids, list):
            for k in kids:
                self._walk(k, out, inh)
        elif self.get(node.get("Type")) == "Page":
            page = dict(node)
            for k, v in inh.items():
                page.setdefault(k, v)
            out.append(page)

    def page_size(self, page: dict) -> tuple[float, float]:
        mb = self.get(page.get("MediaBox"))
        if isinstance(mb, list) and len(mb) == 4:
            try:
                x0, y0, x1, y1 = [float(self.get(v)) for v in mb]
                return abs(x1 - x0), abs(y1 - y0)
            except Exception:
                pass
        return 595.0, 842.0

    def page_content(self, page: dict) -> bytes:
        c = self.get(page.get("Contents"))
        if isinstance(c, Stream):
            return self.decode(c)
        if isinstance(c, list):
            return b"\n".join(self.decode(self.get(x)) for x in c if isinstance(self.get(x), Stream))
        return b""

    def page_fonts(self, page: dict) -> dict:
        res = self.get(page.get("Resources"))
        if not isinstance(res, dict):
            return {}
        fonts = self.get(res.get("Font"))
        if not isinstance(fonts, dict):
            return {}
        out = {}
        for name, ref in fonts.items():
            f = self.get(ref)
            if isinstance(f, dict):
                out[name] = f
        return out


def _inflate(data: bytes) -> bytes:
    try:
        return zlib.decompress(data)
    except zlib.error:
        pass
    for wbits in (-15, 47):
        try:
            return zlib.decompressobj(wbits).decompress(data)
        except zlib.error:
            continue
    raise PDFError("FlateDecode failed")


# --------------------------------------------------------------------------- 字体

class Font:
    """把 PDF 字符串解码成 unicode 文本，并给出每字符宽度（以 em 为单位）。"""

    def __init__(self, pdf: PDF, fdict: dict):
        self.pdf = pdf
        self.subtype = pdf.get(fdict.get("Subtype"))
        self.two_byte = self.subtype == "Type0"
        self.tounicode = self._load_tounicode(fdict)
        self.widths = self._load_widths(fdict)
        self.cid_widths = self._load_w_array(fdict) if self.two_byte else None
        dw = pdf.get(fdict.get("DW"))
        if self.two_byte and self.cid_widths is None:
            # Type0 的字宽通常放在 DescendantFonts 的 CIDFont 里
            desc = pdf.get(fdict.get("DescendantFonts"))
            if isinstance(desc, list) and desc:
                sub = pdf.get(desc[0])
                if isinstance(sub, dict):
                    self.cid_widths = self._load_w_array(sub)
                    dw = dw if dw is not None else pdf.get(sub.get("DW"))
        self.default_width = (float(dw) / 1000.0) if isinstance(dw, (int, float)) else (
            1.0 if self.two_byte else 0.5)
        if not self.widths and not self.cid_widths:
            # 字宽缺失时宁可用近似值，也不假装精确（uncertainty 由上层统计）
            self.default_width = 0.5 if not self.two_byte else 0.6

    def _load_w_array(self, fdict):
        """Type0 字体的 /W 数组：[c [w1 w2 ...] | cfirst clast w]。"""
        w = self.pdf.get(fdict.get("W"))
        if not isinstance(w, list):
            return None
        out = {}
        i = 0
        while i + 1 < len(w):
            first = self.pdf.get(w[i])
            nxt = self.pdf.get(w[i + 1])
            if isinstance(nxt, list):
                if isinstance(first, int):
                    for k, val in enumerate(nxt):
                        try:
                            out[first + k] = float(self.pdf.get(val)) / 1000.0
                        except Exception:
                            pass
                i += 2
            elif i + 2 < len(w):
                last = nxt
                try:
                    val = float(self.pdf.get(w[i + 2])) / 1000.0
                except Exception:
                    i += 3
                    continue
                if isinstance(first, int) and isinstance(last, int) and 0 <= last - first < 70000:
                    for c in range(first, last + 1):
                        out[c] = val
                i += 3
            else:
                break
        return out or None

    def _load_tounicode(self, fdict):
        ref = fdict.get("ToUnicode")
        obj = self.pdf.get(ref)
        if not isinstance(obj, Stream):
            return None
        try:
            return _parse_cmap(self.pdf.decode(obj))
        except Exception:
            return None

    def _load_widths(self, fdict):
        w = self.pdf.get(fdict.get("Widths"))
        first = self.pdf.get(fdict.get("FirstChar"))
        if isinstance(w, list) and isinstance(first, int):
            vals = []
            for x in w:
                try:
                    vals.append(float(self.pdf.get(x)) / 1000.0)
                except Exception:
                    vals.append(None)
            return (first, vals)
        return None

    def decode(self, s: bytes) -> list[tuple[str, float]]:
        """返回 [(文本片段, 宽度em)]。"""
        out: list[tuple[str, float]] = []
        if self.two_byte:
            for i in range(0, len(s) - 1, 2):
                code = (s[i] << 8) | s[i + 1]
                ch = self._map(code)
                w = self.default_width
                if self.cid_widths and code in self.cid_widths:
                    w = self.cid_widths[code]
                out.append((ch, w))
            if len(s) % 2:
                out.append((self._map(s[-1]), self.default_width))
            return out
        for b in s:
            ch = self._map(b)
            w = self.default_width
            if self.widths:
                first, vals = self.widths
                idx = b - first
                if 0 <= idx < len(vals) and vals[idx]:
                    w = vals[idx]
            out.append((ch, w))
        return out

    def _map(self, code: int) -> str:
        if self.tounicode:
            u = self.tounicode.get(code)
            if u is not None:
                return u
        if 32 <= code < 127:
            return chr(code)
        if self.two_byte:
            return "\ufffd"
        try:
            return bytes([code]).decode("latin-1")
        except Exception:
            return "\ufffd"


def _parse_cmap(data: bytes) -> dict[int, str]:
    out: dict[int, str] = {}
    txt = data
    for blk in re.findall(rb"beginbfchar(.*?)endbfchar", txt, re.S):
        for src, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", blk):
            out[int(src, 16)] = _u16(dst)
    for blk in re.findall(rb"beginbfrange(.*?)endbfrange", txt, re.S):
        for lo, hi, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", blk):
            a, b = int(lo, 16), int(hi, 16)
            base = int(dst, 16)
            for k in range(a, min(b, a + 65535) + 1):
                out[k] = chr(base + (k - a)) if base + (k - a) < 0x110000 else "\ufffd"
        for lo, hi, arr in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[(.*?)\]", blk, re.S):
            a = int(lo, 16)
            items = re.findall(rb"<([0-9A-Fa-f]+)>", arr)
            for i, dst in enumerate(items):
                out[a + i] = _u16(dst)
    return out


def _u16(h: bytes) -> str:
    try:
        b = bytes.fromhex(h.decode())
    except Exception:
        return "\ufffd"
    if len(b) % 2:
        b = b"\x00" + b
    return b.decode("utf-16-be", errors="replace")


# --------------------------------------------------------------------------- 内容流

@dataclass
class Run:
    text: str
    x: float
    y: float
    w: float
    h: float
    page: int
    size: float

    def bbox(self):
        return [round(self.x, 2), round(self.y, 2), round(self.x + self.w, 2), round(self.y + self.h, 2)]


def _mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + b1 * c2, a1 * b2 + b1 * d2,
            c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
            e1 * a2 + f1 * c2 + e2, e1 * b2 + f1 * d2 + f2)


def extract_runs(pdf: PDF, page: dict) -> list[Run]:
    data = pdf.page_content(page)
    fonts = {k: Font(pdf, v) for k, v in pdf.page_fonts(page).items()}
    runs: list[Run] = []
    lx = Lexer(data)
    ctm = (1, 0, 0, 1, 0, 0)
    gstack = []
    tm = tlm = (1, 0, 0, 1, 0, 0)
    font = None
    size = 12.0
    leading = 0.0
    char_sp = 0.0
    word_sp = 0.0
    hscale = 1.0
    rise = 0.0
    operands: list = []

    state = {"text": [], "x0": None, "x1": None, "y": 0.0, "size": size}

    def flush():
        st = state
        txt = "".join(st["text"]).lstrip()
        if txt.strip() and st["x0"] is not None and (st["x1"] or 0) > st["x0"]:
            runs.append(Run(txt, st["x0"], st["y"],
                            st["x1"] - st["x0"], st["size"], 0, st["size"]))
        st["text"] = []
        st["x0"] = None

    def add_space():
        """把词间空格写进文本本身，而不是依赖 run 边界去猜。"""
        if state["text"] and not state["text"][-1].isspace():
            state["text"].append(" ")

    def show(s: bytes):
        nonlocal tm
        if font is None:
            return
        a, b, c, d, e, f = _mul(tm, ctm)
        cursor = e
        scale = abs(a) or 1.0
        vscale = abs(d) or 1.0
        for ch, w in font.decode(s):
            adv = (w * size + char_sp + (word_sp if ch == " " else 0.0)) * hscale * scale
            if not ch.strip():
                add_space()
                if state["x1"] is not None:
                    state["x1"] = cursor + adv
                cursor += adv
                continue
            if state["x0"] is None or cursor - (state["x1"] or cursor) > 0.45 * size * max(hscale, 1):
                flush()
                state["x0"] = cursor
                state["y"] = f + rise
                state["size"] = size * vscale
            state["text"].append(ch)
            state["x1"] = cursor + adv
            cursor += adv
        tm = (tm[0], tm[1], tm[2], tm[3], tm[4] + (cursor - e) / scale, tm[5])

    while True:
        tok = lx.token()
        if tok is None:
            break
        if isinstance(tok, bytes):
            operands.append(tok)
            continue
        if tok in ("<<", "["):
            operands.append(_parse_from(lx, tok))
            continue
        if isinstance(tok, (int, float, str)) and not (isinstance(tok, str) and tok in _OPS):
            operands.append(tok)
            continue
        op = tok
        if op in ("BT", "ET", "Tm", "Td", "TD", "T*", "'", '"'):
            flush()
        if op == "q":
            gstack.append((ctm,))
        elif op == "Q":
            if gstack:
                ctm = gstack.pop()[0]
        elif op == "cm" and len(operands) >= 6:
            m = tuple(float(v) for v in operands[-6:])
            ctm = _mul(m, ctm)
        elif op == "BT":
            tm = tlm = (1, 0, 0, 1, 0, 0)
        elif op == "Tf" and len(operands) >= 2:
            font = fonts.get(operands[-2])
            try:
                size = float(operands[-1])
            except Exception:
                pass
        elif op == "TL" and operands:
            leading = float(operands[-1])
        elif op == "Tc" and operands:
            char_sp = float(operands[-1])
        elif op == "Tw" and operands:
            word_sp = float(operands[-1])
        elif op == "Tz" and operands:
            hscale = float(operands[-1]) / 100.0
        elif op == "Ts" and operands:
            rise = float(operands[-1])
        elif op == "Tm" and len(operands) >= 6:
            tm = tlm = tuple(float(v) for v in operands[-6:])
        elif op in ("Td", "TD") and len(operands) >= 2:
            tx, ty = float(operands[-2]), float(operands[-1])
            if op == "TD":
                leading = -ty
            tlm = _mul((1, 0, 0, 1, tx, ty), tlm)
            tm = tlm
        elif op == "T*":
            tlm = _mul((1, 0, 0, 1, 0, -leading), tlm)
            tm = tlm
        elif op == "Tj" and operands and isinstance(operands[-1], bytes):
            show(operands[-1])
        elif op == "TJ" and operands and isinstance(operands[-1], list):
            for item in operands[-1]:
                if isinstance(item, bytes):
                    show(item)
                elif isinstance(item, (int, float)):
                    adv = -float(item) / 1000.0 * size * hscale
                    # 负的 TJ 位移多半就是 TeX 的词间空格（约 0.25em），够大就补空格
                    if adv > 0.15 * size * max(hscale, 1):
                        add_space()
                    tm = _mul((1, 0, 0, 1, adv, 0), tm)
        elif op == "'" and operands and isinstance(operands[-1], bytes):
            tlm = _mul((1, 0, 0, 1, 0, -leading), tlm)
            tm = tlm
            show(operands[-1])
        elif op == '"' and len(operands) >= 3 and isinstance(operands[-1], bytes):
            word_sp = float(operands[-3]); char_sp = float(operands[-2])
            tlm = _mul((1, 0, 0, 1, 0, -leading), tlm)
            tm = tlm
            show(operands[-1])
        operands = []
    flush()
    return runs


_OPS = {
    "q", "Q", "cm", "BT", "ET", "Tf", "TL", "Tc", "Tw", "Tz", "Ts", "Tm", "Td", "TD",
    "T*", "Tj", "TJ", "'", '"', "gs", "rg", "RG", "g", "G", "k", "K", "cs", "CS", "sc",
    "SC", "scn", "SCN", "w", "J", "j", "M", "d", "ri", "i", "re", "S", "s", "f", "F",
    "f*", "B", "B*", "b", "b*", "n", "W", "W*", "Do", "BI", "ID", "EI", "sh", "Tx",
    "Tr", "d0", "d1", "BDC", "BMC", "EMC", "MP", "DP",
}
