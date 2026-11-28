"""PDF 文献解析入口：把一份 PDF 变成带页码/bbox 证据的结构化结果。

用法：
  python extract.py --input paper.pdf --out /app/output
  python extract.py --input /input/case.json --out /app/output     # 自动找 case 里的 PDF

产物：
  result.json    符合赛题 output 契约的结构化结果（主结果 + 证据 + 状态 + 不确定性）
  report.md      人读版：逐页正文、块编号、页眉页脚、异常说明
  pages/pNN.md   单页文本，块编号可直接引用（用于回答时给页码证据）

只做“提得全 + 排得对 + 核得回”这一条线：
- 文字逐字来自 PDF 内容流（不翻译、不改写、不补全）；
- 阅读顺序由版面重建决定；
- 每个块带 page + block_id + bbox，可回指原文。
表格只按文本行提取，不做单元格结构重建；不做 OCR；这些写在 limits 里，不假装做到。
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import layout  # noqa: E402
import pdfcore  # noqa: E402

VERSION = "0.1.0"
REPLACEMENT = "\ufffd"


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_input(path):
    """--input 可能是 PDF，也可能是 case.json（里面写着 PDF 路径）。"""
    if path.lower().endswith(".pdf"):
        return path, None
    if path.lower().endswith(".json"):
        data = json.load(open(path, encoding="utf-8"))
        case_id = data.get("case_id") or data.get("id") or os.path.splitext(os.path.basename(path))[0]
        keys = ("pdf", "file", "path", "input", "document", "material", "source")
        candidates = []
        for k in keys:
            v = data.get(k)
            if isinstance(v, str) and v.lower().endswith(".pdf"):
                candidates.append(v)
            elif isinstance(v, dict):
                for kk in keys:
                    if isinstance(v.get(kk), str) and v[kk].lower().endswith(".pdf"):
                        candidates.append(v[kk])
            elif isinstance(v, list):
                candidates += [x for x in v if isinstance(x, str) and x.lower().endswith(".pdf")]
        base = os.path.dirname(os.path.abspath(path))
        for c in candidates:
            for cand in (c, os.path.join(base, c), os.path.join("/input", c)):
                if os.path.exists(cand):
                    return cand, case_id
        for root in (base, "/input"):
            if os.path.isdir(root):
                for name in sorted(os.listdir(root)):
                    if name.lower().endswith(".pdf"):
                        return os.path.join(root, name), case_id
        raise SystemExit("case.json 里找不到 PDF 路径，也没有同目录 PDF")
    raise SystemExit("不支持的输入类型：%s" % path)


def page_md(page, blocks):
    out = ["# 第 %d 页（%s×%spt，%d 栏）" % (page["page"], page["width"], page["height"], page["columns"]), ""]
    for b in blocks:
        out.append("<!-- %s | %s | bbox=%s -->" % (b["id"], b["kind"], b["bbox"]))
        out.append(b["text"])
        out.append("")
    return "\n".join(out)


def run(input_path, out_dir, case_id=None):
    t0 = time.time()
    pdf_path, cid = resolve_input(input_path)
    case_id = case_id or cid or os.path.splitext(os.path.basename(pdf_path))[0]
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(os.path.join(out_dir, "pages"), exist_ok=True)

    result = {
        "case_id": case_id,
        "status": "failed",
        "input": {"file": os.path.basename(pdf_path), "sha256": sha256_of(pdf_path)},
        "engine": {"name": "pdf-skill", "version": VERSION, "backend": "pure-python",
                   "dependencies": ["python>=3.8 stdlib only"]},
        "document": {"page_count": 0, "pages": []},
        "evidence": [],
        "uncertainty": [],
        "limits": [],
        "change_log": [],
    }

    try:
        doc = pdfcore.PDF(pdf_path)
    except Exception as exc:
        result["uncertainty"].append({"scope": "file", "reason": str(exc)})
        result["limits"].append("无法打开该 PDF（加密、损坏或非 PDF）：已如实报错，未做任何猜测性提取。")
        json.dump(result, open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        return result

    pages_out = []
    empty_pages, garbled_pages = [], []
    total_chars = 0
    for i, pg in enumerate(doc.pages):
        pno = i + 1
        try:
            w, h = doc.page_size(pg)
            runs = pdfcore.extract_runs(doc, pg)
            page = layout.analyze_page(runs, w, h, pno)
        except Exception as exc:
            page = {"page": pno, "width": 0, "height": 0, "columns": 1,
                    "blocks": [], "notes": ["解析失败：%s" % exc]}
            result["uncertainty"].append({"scope": "page %d" % pno, "reason": str(exc)})
        text = "".join(b["text"] for b in page["blocks"])
        total_chars += len(text)
        bad = text.count(REPLACEMENT)
        if not page["blocks"]:
            empty_pages.append(pno)
        elif bad > max(5, 0.05 * len(text)):
            garbled_pages.append(pno)
            result["uncertainty"].append({
                "scope": "page %d" % pno,
                "reason": "字体缺少 ToUnicode 映射，%d/%d 字符无法还原，已保留原码位而非猜测" % (bad, len(text)),
            })
        page["char_count"] = len(text)
        pages_out.append(page)
        result["evidence"].append({
            "page": pno, "blocks": len(page["blocks"]), "columns": page["columns"],
            "source": "PDF 内容流文字（字体 ToUnicode / 标准编码解码），按版面顺序重排",
            "bbox_unit": "pt, origin=left-bottom",
        })
        with open(os.path.join(out_dir, "pages", "p%03d.md" % pno), "w", encoding="utf-8") as f:
            f.write(page_md(page, page["blocks"]))

    result["document"] = {"page_count": len(doc.pages), "pages": pages_out}
    result["input"]["pages"] = len(doc.pages)
    result["stats"] = {"chars": total_chars, "seconds": round(time.time() - t0, 2)}

    if total_chars == 0:
        result["status"] = "failed"
        result["uncertainty"].append({
            "scope": "file",
            "reason": "所有页面都没有文字层（扫描件/图片型 PDF）。本 Skill 不做 OCR，不伪造文字。",
        })
    elif empty_pages or garbled_pages:
        result["status"] = "partial"
        if empty_pages:
            result["uncertainty"].append({
                "scope": "pages %s" % ", ".join(map(str, empty_pages)),
                "reason": "这些页面没有可提取文字（可能是图片/扫描页），需要 OCR 才能继续",
            })
    else:
        result["status"] = "success"

    result["limits"] = [
        "表格按文本行提取，不重建单元格结构（跨行跨列合并需人工或下游处理）。",
        "不解析公式语义；公式按字符保留，上下标位置以 bbox 近似还原。",
        "不处理扫描件 OCR；无文字层页面会标记为 partial 并列出页码。",
        "加密 PDF 直接报错，不做破解。",
        "阅读顺序基于纵向空白带判定，装饰性色块/杂志式非规则版面可能判错，相关页面写入 uncertainty。",
    ]
    result["change_log"] = [
        "v0.1.0 首版：纯标准库 PDF 解析（含 ObjStm/ToUnicode/Type0），版面重建（分栏+行+块），输出页码/bbox 证据。",
    ]

    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as f:
        f.write(build_report(result))
    return result


def build_report(result):
    d = result["document"]
    out = ["# %s 解析报告" % result["case_id"], "",
           "- 状态：**%s**" % result["status"],
           "- 文件：`%s`（sha256 `%s`）" % (result["input"]["file"], result["input"]["sha256"][:16]),
           "- 页数：%d，提取字符数：%d" % (d["page_count"], result.get("stats", {}).get("chars", 0)),
           "- 引擎：%s %s（%s）" % (result["engine"]["name"], result["engine"]["version"], result["engine"]["backend"]),
           ""]
    if result["uncertainty"]:
        out += ["## 不确定 / 未完成", ""]
        for u in result["uncertainty"]:
            out.append("- **%s**：%s" % (u["scope"], u["reason"]))
        out.append("")
    out += ["## 逐页结构", ""]
    for p in d["pages"]:
        kinds = {}
        for b in p["blocks"]:
            kinds[b["kind"]] = kinds.get(b["kind"], 0) + 1
        out.append("- 第 %d 页：%d 栏，%d 块（%s）" % (
            p["page"], p["columns"], len(p["blocks"]),
            ", ".join("%s×%d" % (k, v) for k, v in sorted(kinds.items())) or "空"))
    out += ["", "## 阅读顺序全文", ""]
    for p in d["pages"]:
        out.append("### 第 %d 页" % p["page"])
        out.append("")
        for b in p["blocks"]:
            out.append("**[%s · %s]** %s" % (b["id"], b["kind"], b["text"]))
        out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="PDF 文献解析：文字 + 阅读顺序 + 页码证据")
    ap.add_argument("--input", required=True, help="PDF 路径或 case.json")
    ap.add_argument("--out", default="output", help="输出目录")
    ap.add_argument("--case-id", default=None)
    args = ap.parse_args(argv)
    res = run(args.input, args.out, args.case_id)
    print("status=%s pages=%d chars=%d" % (
        res["status"], res["document"]["page_count"], res.get("stats", {}).get("chars", 0)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
