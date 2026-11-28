#!/usr/bin/env python3
"""paper-notes：把一篇真实论文变成"章节对得上、字段留得住、锚点找得回、笔记用得上"的结构化笔记。

用法：
  python scripts/notes.py --input /input/case.json --out /app/output
  python scripts/notes.py --input paper.pdf --out out --questions questions.txt
  python scripts/notes.py --input case.json --out out --print

产物（默认写进 --out）：
  result.json   主结果：状态 + 论文卡片 + 章节树 + 知识点 + 问答 + 证据锚点 + 不确定性
  notes.md      人读版笔记（卡片表 / 章节树 / 知识点 / 局限）
  index.jsonl   可检索索引：每条笔记一行（kind / text / anchors / terms）
  anchors.json  锚点自检报告（有效 / 迁移 / 丢弃）

锚点格式：p{页码}b{页内块号}#{块内字符区间}，例如 p3b7#0-186。
所有引文都是原文逐字子串，程序会自检；对不上就迁移或丢弃，并写进 change_records。
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from statistics import median

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import layout  # noqa: E402
import pdfcore  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

VERSION = "0.1.0"
SKILL_NAME = "paper-notes"
CJK_RE = re.compile(r"[\u2e80-\u9fff]")

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "which", "have",
    "has", "但是", "我们", "they", "their", "these", "those", "into", "than", "then", "also",
    "such", "more", "most", "not", "can", "may", "our", "its", "it", "as", "at", "on", "of",
    "in", "to", "is", "be", "by", "an", "a", "we", "or", "if", "while", "when", "how", "what",
}

KNOWN_HEADINGS = {
    "introduction": "introduction", "related work": "related_work", "background": "background",
    "method": "method", "methods": "method", "methodology": "method", "approach": "method",
    "experiments": "experiments", "experiment": "experiments", "evaluation": "experiments",
    "results": "results", "result": "results", "discussion": "discussion",
    "conclusion": "conclusion", "conclusions": "conclusion", "limitations": "limitations",
    "future work": "future_work", "references": "references", "bibliography": "references",
    "acknowledgements": "acknowledgements", "acknowledgments": "acknowledgements",
    "appendix": "appendix", "abstract": "abstract", "摘要": "abstract", "引言": "introduction",
    "相关工作": "related_work", "方法": "method", "实验": "experiments", "结果": "results",
    "讨论": "discussion", "结论": "conclusion", "局限": "limitations", "参考文献": "references",
}

NUM_HEAD_RE = re.compile(r"^\s*(\d+(?:\.\d+){0,3})\.?\s+(\S.{0,78})$")
ROMAN_HEAD_RE = re.compile(r"^\s*([IVX]{1,4})\.\s+(\S.{0,78})$")
NUMBERED_RE = re.compile(r"^\s*(?:\d+(?:\.\d+)*|[IVX]{1,4})[.、]?\s+\S")
JUNK_HEAD_RES = [
    re.compile(r"@|e-?mail|corresponding author|通信作者", re.I),
    re.compile(r"^[·•\-\u2022]\s*\d+\s*[·•\-\u2022]?\s*$"),
    re.compile(r"第\s*\d+\s*卷|第\s*\d+\s*期|vol\.?\s*\d+|no\.\s*\d+", re.I),
    re.compile(r"\bdoi\b|issn|https?://", re.I),
    re.compile(r"^[\d\s.、,，·•\-]+$"),
]


def junk_heading(text):
    """明显不是章节标题的行：邮箱、页眉页脚、卷期、页码、纯数字等。"""
    t = (text or "").strip()
    if not t:
        return True
    if len(t) > 120:
        return True
    if any(p.search(t) for p in JUNK_HEAD_RES):
        return True
    if t[-1] in "，,、；;":
        return True
    cjk = len(CJK_RE.findall(t))
    if cjk >= 2:
        if "，" in t:  # 中文标题里几乎不会出现逗号
            return True
        if len(t) > 40:
            return True
    return False


def norm_heading(title):
    """把 "3 Method" / "III. RESULTS" / "Method:" 归一成 KNOWN_HEADINGS 的键。"""
    t = re.sub(r"^\s*(?:\d+(?:\.\d+)*|[IVXLC]{1,5})[.、]?\s+", "", (title or "").strip())
    return re.sub(r"[\s:：]+$", "", t).lower()


def norm_reading_key(text):
    """去掉空白与标点后的小写串，用于判断两行是否为同一标题。"""
    return re.sub(r"[\W_]+", "", (text or "").lower())

SECTION_BONUS = {"abstract": 2.0, "introduction": 1.2, "method": 1.6, "experiments": 1.6,
                 "results": 1.8, "discussion": 1.4, "conclusion": 1.5, "limitations": 1.8,
                 "front_matter": 1.0, "appendix": 0.6}

FIELD_DEFS = [
    ("research_question", "研究问题/目标",
     ["abstract", "introduction", "front_matter"],
     [r"\bwe (?:study|investigate|examine|explore|address|ask|aim|propose|present|introduce|target)\b",
      r"\bthis (?:paper|study|work|article|review) (?:studies|investigates|examines|proposes|presents|reports|addresses|explores)\b",
      r"\bresearch question\b", r"\bwe aim to\b", r"研究问题", r"本文(?:研究|提出|聚焦|综述|旨在|尝试|关注)",
      r"本文.{0,8}(?:综述|梳理|总结|回顾)", r"本研究", r"旨在(?:综述|总结|梳理|解决)", r"重点关注"]),
    ("data", "数据/样本/材料",
     ["abstract", "experiments", "method", "results"],
     [r"\bdataset\b", r"\bdata ?set\b", r"\bcorpus\b", r"\bbenchmark\b", r"\bwe (?:collect|curate|use|gather|annotate)\b",
      r"\bn\s*=\s*\d+", r"\b(?:participants|subjects|samples|images|documents|cases)\b",
      r"数据集", r"数据(?:库|来源|集)", r"样本", r"语料"]),
    ("method", "方法与关键步骤",
     ["method", "abstract", "introduction", "experiments"],
     [r"\bwe (?:use|apply|train|fine-tune|finetune|design|develop|build|model|implement|combine|extract|compute)\b",
      r"\bour (?:method|model|approach|framework|pipeline|system|algorithm)\b", r"\bthe method\b",
      r"技术路线", r"计算方法", r"(?:本文|我们)(?:提出|构建|设计|采用)", r"(?:本文|我们)采用"]),
    ("conditions", "结论成立的前提条件",
     ["method", "experiments", "limitations", "discussion", "conclusion"],
     [r"\bunder (?:the )?(?:assumption|condition|setting)", r"\bassuming\b", r"\bprovided that\b", r"\bonly (?:if|when)\b",
      r"\brequires?\b", r"\bwithout\b", r"\bin the (?:case|setting|presence) of\b", r"\bgiven\b",
      r"前提", r"假设", r"仅当", r"依赖(?:于)?", r"成立(?:的)?条件"]),
    ("findings", "主要发现与关键数值",
     ["results", "experiments", "conclusion", "abstract", "discussion"],
     [r"\bresults? (?:show|indicate|suggest|demonstrate|reveal)\b", r"\bwe (?:find|found|observe|show|demonstrate)\b",
      r"\boutperform\b", r"\bimprov(?:e|es|ed|ement)\b", r"\bachiev(?:e|es|ed)\b", r"\b\d+(?:\.\d+)?\s*%",
      r"\bp\s*[<>]\s*0?\.\d+", r"(?:结果|实验)表明", r"(?:显著)?(?:提升|提高|优于|降低)", r"发现"]),
    ("limitations", "局限与未报告项",
     ["limitations", "discussion", "conclusion", "method", "experiments"],
     [r"\blimitation", r"\bfuture work\b", r"\bwe (?:do not|cannot|did not)\b", r"\bonly (?:test|evaluat|use)\w*\b",
      r"\bremains?\b", r"\bhowever\b", r"局限", r"不足", r"未来(?:工作|方向)", r"有待", r"尚未"]),
    ("contributions", "贡献清单",
     ["introduction", "abstract", "conclusion"],
     [r"\bwe (?:propose|introduce|present|contribute|design|release)\b", r"\bour contributions?\b",
      r"\bthis paper makes\b", r"主要贡献", r"贡献(?:在于|如下)", r"(?:本文|我们)(?:提出|构建|开发|发布)"]),
]


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def norm_ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


def resolve_input(path):
    """--input 可以是 PDF，也可以是 case.json（自动找到 PDF 与 case_id）。"""
    if path.lower().endswith(".pdf"):
        return path, None, {}
    if not path.lower().endswith(".json"):
        raise SystemExit("不支持的输入类型：%s（需要 .pdf 或 .json）" % path)
    data = json.load(open(path, encoding="utf-8-sig"))
    case_id = data.get("case_id") or data.get("id") or os.path.splitext(os.path.basename(path))[0]
    keys = ("pdf", "file", "path", "input", "document", "material", "source", "paper", "attachment")
    candidates = []

    def walk(v):
        if isinstance(v, str):
            if v.lower().endswith(".pdf"):
                candidates.append(v)
        elif isinstance(v, dict):
            for vv in v.values():
                walk(vv)
        elif isinstance(v, list):
            for vv in v:
                walk(vv)

    for k in keys:
        walk(data.get(k))
    walk(data)
    base = os.path.dirname(os.path.abspath(path))
    for c in candidates:
        for cand in (c, os.path.join(base, c), os.path.join("/input", c)):
            if os.path.exists(cand):
                return cand, case_id, data
    for root in (base, "/input", "/app/work"):
        if not os.path.isdir(root):
            continue
        pdfs = sorted(n for n in os.listdir(root) if n.lower().endswith(".pdf"))
        if len(pdfs) == 1:
            return os.path.join(root, pdfs[0]), case_id, data
        if len(pdfs) > 1:
            # 多份 PDF 时只认与 case_id 同名的，避免张冠李戴
            hit = [n for n in pdfs if case_id and case_id.lower() in n.lower()]
            if len(hit) == 1:
                return os.path.join(root, hit[0]), case_id, data
            raise SystemExit("目录内有 %d 份 PDF 且无法确定用哪份（case 里未写 pdf 路径）：%s"
                             % (len(pdfs), ", ".join(pdfs)))
    raise SystemExit("case.json 里找不到 PDF 路径，也没有唯一的同目录 PDF")


def extract_questions(case, task_text=None):
    """从 case.json / task.md 提取要回答的问题（若有）。"""
    out = []
    if isinstance(case, dict):
        for key in ("questions", "question", "queries", "asks", "tasks", "prompts", "items"):
            v = case.get(key)
            if isinstance(v, str):
                out.append(v)
            elif isinstance(v, list):
                for it in v:
                    if isinstance(it, str):
                        out.append(it)
                    elif isinstance(it, dict):
                        q = it.get("question") or it.get("prompt") or it.get("q") or it.get("ask")
                        if isinstance(q, str):
                            out.append(q)
    if not out and task_text:
        for m in re.finditer(r"(?:^|\n)\s*(?:\d+[.、)]|[-*])\s*(.{4,200}?[？?])", task_text):
            out.append(m.group(1).strip())
    seen, uniq = set(), []
    for q in out:
        q = norm_ws(q)
        if q and q not in seen:
            seen.add(q)
            uniq.append(q)
    return uniq[:12]


# --------------------------------------------------------------------- 文档模型

def attach_sizes(runs, page):
    for b in page.get("blocks", []):
        x0, y0, x1, y1 = b.get("bbox") or [0, 0, 0, 0]
        lo_x, hi_x = min(x0, x1), max(x0, x1)
        lo_y, hi_y = min(y0, y1), max(y0, y1)
        sizes = []
        for r in runs:
            cx, cy = r.x + max(r.w, 0) / 2.0, r.y + max(r.h, 0) / 2.0
            if lo_x - 1 <= cx <= hi_x + 1 and lo_y - 1 <= cy <= hi_y + 1:
                sizes.append(r.size)
        b["size"] = round(median(sizes), 2) if sizes else None


def load_document(pdf_path):
    doc = pdfcore.PDF(pdf_path)
    pages, blocks, warnings = [], [], []
    for i, pg in enumerate(doc.pages):
        pno = i + 1
        try:
            w, h = doc.page_size(pg)
            runs = [r for r in pdfcore.extract_runs(doc, pg) if r.text and r.text.strip()]
            page = layout.analyze_page(runs, w, h, pno)
            attach_sizes(runs, page)
        except Exception as exc:  # 单页失败不拖垮全篇
            page = {"page": pno, "width": 0, "height": 0, "columns": 1, "blocks": [],
                    "notes": ["解析失败：%s" % exc]}
            warnings.append("第 %d 页解析失败：%s" % (pno, exc))
        pages.append(page)
        for b in page.get("blocks", []):
            b["page"] = pno
            b["text"] = norm_ws(b.get("text", ""))
            blocks.append(b)
    return {"pages": pages, "blocks": blocks, "warnings": warnings}


def body_size_of(doc):
    sizes = [b["size"] for b in doc["blocks"] if b.get("kind") == "paragraph" and b.get("size")]
    if not sizes:
        sizes = [b["size"] for b in doc["blocks"] if b.get("size")]
    return median(sizes) if sizes else 10.0


def heading_level(block, body_size):
    """返回 (level, title) 或 None。level 1 = 一级节。"""
    text = block["text"].strip()
    if not text or len(text) > 170 or junk_heading(text):
        return None
    size = block.get("size") or body_size
    kind = block.get("kind")
    m = NUM_HEAD_RE.match(text)
    if m and not text.endswith("."):
        # 题注里保留编号（"3 Method"），与论文原文对得上；判类时再剥掉编号
        if len(text) <= 90 and not re.match(r"^[a-z]", m.group(2)):
            return (m.group(1).count(".") + 1, text.strip())
    m = ROMAN_HEAD_RE.match(text)
    if m and (size >= body_size * 1.05 or kind in ("heading", "heading_span")):
        return (1, m.group(2).strip())
    key = re.sub(r"[\s:：]+$", "", text).lower()
    if key in KNOWN_HEADINGS:
        return (1, text)
    if norm_reading_key(text) in KNOWN_HEADINGS:  # "参 考 文 献" 这类字间空格的标题
        return (1, text)
    if kind in ("heading", "heading_span") and len(text) <= 60:
        # 视觉标题：必须明显大于正文，且不是一句话（避免正文行被当成标题）
        if size >= body_size * 1.25 and not re.search(r"[。.!?]\s*$", text):
            return (1 if size >= body_size * 1.35 else 2, text)
        if text.isupper() and len(text) <= 40:
            return (2, text)
    return None


def heading_candidates(blocks, body_size):
    """两遍扫描：先收候选，再按"重复出现的页眉"和"紧贴上一行的正文行"过滤。"""
    cands = []
    for i, b in enumerate(blocks):
        lvl = heading_level(b, body_size)
        if lvl:
            cands.append((i, lvl[0], lvl[1]))
    pages_of = {}
    for i, _, title in cands:
        pages_of.setdefault(norm_heading(title), set()).add(blocks[i]["page"])
    kept = []
    for i, level, title in cands:
        key = norm_heading(title)
        # 同一行文字在多页重复出现 → 页眉/页脚/期刊名，不是章节
        if len(pages_of.get(key, ())) >= 2 and len(title) <= 90:
            continue
        numbered = (bool(NUMBERED_RE.match(title)) or key in KNOWN_HEADINGS
                    or norm_reading_key(title) in KNOWN_HEADINGS)
        if not numbered:
            prev = blocks[i - 1] if i > 0 else None
            b = blocks[i]
            size = b.get("size") or body_size
            if prev is not None and prev["page"] == b["page"]:
                gap = prev["bbox"][1] - b["bbox"][3]  # y 向上：上一块底 - 本块顶
                if gap < max(2.0, 0.6 * size):
                    continue  # 与上一行几乎贴在一起，多半是正文行
        kept.append((i, level, title))
    return kept


def build_structure(doc, body_size):
    blocks = doc["blocks"]
    front = {"title": None, "authors": None, "abstract": None, "front_blocks": []}
    # ---- 标题：首页最大的几行
    first_page = [b for b in blocks if b["page"] == 1]
    title_block = None
    if first_page:
        candidates = [(i, b) for i, b in enumerate(first_page)
                      if (b.get("size") or 0) >= body_size * 1.2 and len(b["text"]) >= 6]
        candidates.sort(key=lambda ib: (-(ib[1].get("size") or 0), ib[0]))
        if candidates:
            t_idx, t_block = candidates[0]
            title_block = t_block
            title_parts = [t_block["text"]]
            # 只有"副标题级"字号（明显大于正文）才续接，避免把作者行/英文题名拼进题名
            for j in range(t_idx + 1, min(t_idx + 3, len(first_page))):
                nb = first_page[j]
                if (nb.get("size") or 0) >= body_size * 1.35 and len(nb["text"]) < 160 \
                        and not re.search(r"[。.!?]\s*$", nb["text"]):
                    title_parts.append(nb["text"])
                else:
                    break
            front["title"] = norm_ws(" ".join(title_parts))[:300]

    # ---- 作者：题名之后几行里找作者行（可能落在第 2 页）
    if not front.get("authors"):
        pos = next((i for i, b in enumerate(blocks) if b is title_block), None)
        window = blocks[pos + 1: pos + 9] if pos is not None else blocks[:9]
        for nb in window:
            txt = nb["text"]
            if len(txt) >= 300 or "[J]" in txt or re.search(r"\bdoi\b|@|https?://", txt, re.I):
                continue
            if ":" in txt or "：" in txt:
                continue
            if re.search(r"^[\u4e00-\u9fa5]{2,4}(?:[,\s，、]+[\u4e00-\u9fa5]{2,4})+", txt) \
                    or re.search(r" and |University|大学|学院", txt):
                front["authors"] = txt[:300]
                break

    head_at = {i: (level, title) for i, level, title in heading_candidates(blocks, body_size)}
    max_size = max([(b.get("size") or 0) for b in blocks] or [body_size])

    sections = []
    current = None
    in_front = True
    ref_mode = False
    for i, b in enumerate(blocks):
        kind = b.get("kind")
        # 首页题名/作者是跨栏块：题名进 front，作者行进 front，都不算章节
        if in_front and kind == "heading_span":
            front.setdefault("title_parts", []).append(b["text"])
            continue
        if in_front and kind == "paragraph_span" and current is None:
            txt = b["text"]
            if front.get("authors") is None and re.search(r"@|,| and |University|大学|学院", txt) and len(txt) < 300:
                front["authors"] = txt[:300]
            else:
                front.setdefault("abstract_text", []).append(txt)
            continue
        if ref_mode:
            if current is not None:
                current["blocks"].append(b)
            continue
        lvl = head_at.get(i)
        if lvl:
            level, title = lvl
            in_front = False
            slug = KNOWN_HEADINGS.get(norm_heading(title)) or KNOWN_HEADINGS.get(norm_reading_key(title))
            # 全文最大字号的行就是题名（常见于首页为封面、题名落在第 2 页）
            if slug is None and not sections and (b.get("size") or 0) >= max_size * 0.95 and b["page"] <= 2:
                if not front.get("title"):
                    front["title"] = title[:300]
                elif norm_reading_key(title) != norm_reading_key(front["title"]):
                    front.setdefault("title_alt", []).append(title)
                continue
            # 与题名重复（常见：中文题名的英文副标题）归入题名信息，不算章节
            if slug is None and not sections and front.get("title"):
                latin = len(re.findall(r"[A-Za-z]", title)) / max(len(title), 1)
                if norm_reading_key(title) == norm_reading_key(front["title"]) or \
                        (len(title) >= 30 and latin > 0.6 and b["page"] <= 2 and not NUMBERED_RE.match(title)):
                    front.setdefault("title_alt", []).append(title)
                    continue
            if slug == "references":
                ref_mode = True
            current = {"id": "s%02d" % (len(sections) + 1), "title": title[:160], "kind": slug,
                       "level": level, "anchor": b["id"], "page": b["page"], "blocks": [],
                       "subsections": []}
            sections.append(current)
            if slug == "abstract":
                front["abstract"] = current
        elif current is not None:
            current["blocks"].append(b)
        else:
            front["front_blocks"].append(b)
    if front.get("title_parts") and not front.get("title"):
        front["title"] = norm_ws(" ".join(front.pop("title_parts")))[:300]
    else:
        front.pop("title_parts", None)
    if not front.get("title"):
        cand = [b for b in blocks if b["page"] <= 2 and len(b["text"]) >= 6]
        cand.sort(key=lambda b: -(b.get("size") or 0))
        if cand:
            front["title"] = cand[0]["text"][:300]

    # ---- 摘要：很多期刊把"摘 要/ABSTRACT"写在正文段落里（没有独立标题块），
    # 这里从首页前置块里认出来，补一个 abstract 章节，供卡片字段检索。
    if not any(section_kind(s) == "abstract" for s in sections):
        front_blocks = front.get("front_blocks") or []
        abs_blocks = []
        for idx, fb in enumerate(front_blocks):
            if re.match(r"^\s*(摘\s*要|ABSTRACT)(?:[\s:：]|$)", fb["text"], re.I):
                abs_blocks.append(fb)
                for nb in front_blocks[idx + 1: idx + 9]:
                    t = nb["text"]
                    if len(t) >= 150 and not re.match(
                            r"^\s*(收稿日期|基金项目|关键词|KEY\s*WORDS)", t, re.I) and "✉" not in t:
                        abs_blocks.append(nb)
                    else:
                        break
                break
        if abs_blocks:
            sections.insert(0, {"id": "s00", "title": "摘要", "kind": "abstract", "level": 1,
                                "anchor": abs_blocks[0]["id"], "page": abs_blocks[0]["page"],
                                "blocks": abs_blocks, "subsections": []})
    return front, sections


KIND_HINTS = [
    ("references", ("参考文献", "參考文獻", "引用文献")),
    ("abstract", ("摘要",)),
    ("conclusion", ("结论", "总结", "结语")),
    ("limitations", ("局限", "不足与", "未来工作", "展望")),
    ("discussion", ("讨论", "探讨")),
    ("experiments", ("实验", "评估方法", "验证", "实验设置")),
    ("results", ("结果", "性能", "效果")),
    ("introduction", ("引言", "绪论", "前言", "概述", "综述", "文献检索", "研究背景")),
    ("method", ("方法", "模型", "表示", "框架", "算法", "数据策略", "技术路线", "流程")),
]


def section_kind(sec):
    if sec.get("kind"):
        return sec["kind"]
    head = norm_heading(sec["title"])
    if head in KNOWN_HEADINGS:
        return KNOWN_HEADINGS[head]
    title = sec.get("title") or ""
    for kind, words in KIND_HINTS:
        if any(w in title for w in words):
            return kind
    return "other"


def split_sentences(text):
    out, start, i, n = [], 0, 0, len(text)
    while i < n:
        ch = text[i]
        if ch in ".!?。！？;；":
            if ch == "." and 0 < i < n - 1 and text[i - 1].isdigit() and text[i + 1].isdigit():
                i += 1
                continue
            j = i + 1
            while j < n and text[j] in " \t":
                j += 1
            if j >= n or text[j].isupper() or CJK_RE.match(text[j]) or text[j] in "(\"'“":
                seg = text[start:i + 1].strip()
                if len(seg) >= 8:
                    out.append((start, i + 1, seg))
                start, i = j, j
                continue
        i += 1
    tail = text[start:].strip()
    if len(tail) >= 8:
        out.append((start, len(text), tail))
    return out


def anchor_of(block, start=None, end=None):
    if start is None:
        return block["id"]
    return "%s#%d-%d" % (block["id"], start, end)


def section_text(sec):
    return " ".join(b["text"] for b in sec.get("blocks", []))


# --------------------------------------------------------------------- 卡片字段

def field_candidates(sections, field, patterns, preferred):
    hits = []
    for sec in sections:
        kind = section_kind(sec)
        bonus = SECTION_BONUS.get(kind, 0.3)
        pref = preferred.index(kind) if kind in preferred else None
        pref_bonus = (1.6 if pref == 0 else 1.0 if pref == 1 else 0.3) if pref is not None else 0.0
        for b in sec.get("blocks", []):
            for (s0, s1, sent) in split_sentences(b["text"]):
                if len(sent) < 25:
                    continue
                n_hit = sum(1 for p in patterns if re.search(p, sent, re.I))
                if not n_hit:
                    continue
                score = 2.0 * n_hit + (bonus if kind in preferred else 0.0) + pref_bonus
                if re.search(r"\d", sent):
                    score += 0.4
                if len(sent) > 340:
                    score -= 0.4
                hits.append({"score": round(score, 3), "section": kind, "anchor": anchor_of(b, s0, s1),
                             "page": b["page"], "quote": sent, "block": b, "span": (s0, s1)})
    hits.sort(key=lambda h: -h["score"])
    return hits


def card_from_sections(sections, scanned):
    card, not_reported = {}, []
    for key, label, preferred, patterns in FIELD_DEFS:
        hits = field_candidates(sections, key, patterns, preferred)
        chosen, seen = [], set()
        for h in hits:
            sig = re.sub(r"\W+", "", h["quote"].lower())[:80]
            if sig in seen:
                continue
            seen.add(sig)
            chosen.append(h)
            if len(chosen) >= (3 if key in ("findings", "contributions") else 2):
                break
        if chosen:
            top = chosen[0]
            conf = "high" if top["section"] in preferred[:2] else "medium" if top["section"] in preferred else "low"
            card[key] = {
                "label": label,
                "status": "reported",
                "value": top["quote"][:400],
                "evidence": [{"anchor": c["anchor"], "page": c["page"], "section": c["section"],
                              "quote": c["quote"][:300]} for c in chosen],
                "confidence": conf,
                "rule": "cue-pattern + section-priority（规则可复跑，非人工补写）",
                "machine_checkable": True,
            }
        else:
            card[key] = {
                "label": label,
                "status": "not_reported",
                "value": None,
                "evidence": [],
                "confidence": "medium",
                "rule": "在 %s 等章节按规则检索，未找到可引用的原句" % "、".join(preferred[:3]),
                "machine_checkable": True,
                "scanned_sections": scanned,
                "note": "未报告 ≠ 论文没有：只说明按本规则在这些章节没有找到明确表述，需人工复核。",
            }
            not_reported.append(key)
    return card, not_reported


# --------------------------------------------------------------------- 知识点

ACRO_STOP = {"PDF", "AND", "THE", "FOR", "WITH", "THIS", "THAT", "NOT", "BUT", "OUR", "ALL",
             "ET", "AL", "FIG", "TABLE", "PP", "URL", "HTTP", "HTTPS", "IEEE", "ACM", "DOI"}

METRIC_NAMES = ["accuracy", "f1", "precision", "recall", "bleu", "rouge", "perplexity", "map",
                "auc", "mse", "rmse", "wer", "cer", "iou", "psnr", "ssim", "exact match"]


def knowledge_points(sections, max_items=48):
    body = [b for sec in sections if section_kind(sec) != "references" for b in sec.get("blocks", [])]
    text_all = " ".join(b["text"] for b in body)
    kps, seen = [], set()

    def add(kind, term, definition, anchor=None, quote=None, page=None, aliases=None):
        key = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", term.lower())
        if not key or key in seen:
            return
        seen.add(key)
        kps.append({"id": "kp%02d" % (len(kps) + 1), "type": kind, "term": term[:120],
                    "definition": (definition or "").strip()[:300], "aliases": aliases or [],
                    "evidence": [{"anchor": anchor, "quote": (quote or "")[:300], "page": page}] if anchor else [],
                    "confidence": "high" if anchor else "medium", "machine_checkable": bool(anchor)})

    # 1) 缩写 + 定义
    acro_counts = {}
    for m in re.finditer(r"\b([A-Z][A-Za-z0-9\-]{1,7})\b", text_all):
        t = m.group(1)
        if t.upper() == t and len(t) >= 2 and t not in ACRO_STOP:
            acro_counts[t] = acro_counts.get(t, 0) + 1
    for acro, cnt in sorted(acro_counts.items(), key=lambda kv: -kv[1]):
        if cnt < 2:
            continue
        m = re.search(r"%s\s*[\(\（]([^)\）]{3,140})[\)\）]" % re.escape(acro), text_all) or \
            re.search(r"([A-Za-z][A-Za-z0-9 \-\u4e00-\u9fff]{3,80})\s*[\(\（]%s[\)\）]" % re.escape(acro), text_all)
        if m:
            defn = norm_ws(m.group(1))
            block = next((b for b in body if acro in b["text"] and defn[:20] in b["text"]), None)
            add("acronym", acro, defn, anchor=block["id"] if block else None,
                quote=block["text"][:300] if block else None, page=block["page"] if block else None)

    # 2) 指标 + 报告值（值必须与指标名相邻，避免把 "2.1 points above" 这类比较值当成指标值）
    for metric in METRIC_NAMES:
        pats = [
            re.compile(r"\b" + re.escape(metric) +
                       r"\b\s*(?:of|is|was|reaches?|achieves?|at|=|:)?\s*(\d+(?:\.\d+)?)\s*(%|percent\b)?", re.I),
            re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s*(?:of\s+)?(?:answer\s+|test\s+|top-1\s+)?" +
                       re.escape(metric) + r"\b", re.I),
        ]
        m = next((p.search(text_all) for p in pats if p.search(text_all)), None)
        if m:
            block = next((b for b in body if m.group(0)[:40] in b["text"]), None)
            add("metric", metric.upper(), m.group(0)[:220], anchor=block["id"] if block else None,
                quote=block["text"][:300] if block else None, page=block["page"] if block else None)

    # 3) 提出的方法/模型名
    for m in re.finditer(r"\bwe (?:propose|introduce|present|design|develop)\s+([A-Z][A-Za-z0-9\-]{1,24}(?:\s+[A-Z][A-Za-z0-9\-]{1,24}){0,2})", text_all):
        name = norm_ws(m.group(1))
        block = next((b for b in body if name in b["text"]), None)
        add("method", name, "文中提出的方法/模型：%s" % name, anchor=block["id"] if block else None,
            quote=block["text"][:300] if block else None, page=block["page"] if block else None)

    # 4) 数据集（先取 "datasets: A, B and C" 这类枚举，再兜底单词形式）
    for m in re.finditer(r"(?:datasets?|benchmarks?|corpora|corpus)\b\s*(?:are|is|include|includes|:|：)?\s*"
                         r"([A-Z][A-Za-z0-9\-]{1,24}(?:\s*(?:,|，|and)\s*[A-Z][A-Za-z0-9\-]{1,24})*)", text_all):
        chunk = m.group(1)
        for name in re.split(r"\s*(?:,|，|and)\s*", chunk):
            name = name.strip()
            if not name or name.upper() in ACRO_STOP:
                continue
            block = next((b for b in body if name in b["text"]), None)
            add("dataset", name, "论文使用的数据集/语料：%s" % name, anchor=block["id"] if block else None,
                quote=block["text"][:300] if block else None, page=block["page"] if block else None)
    for m in re.finditer(r"\b([A-Z][A-Za-z0-9\-]{2,20})\s+(?:dataset|corpus|benchmark)\b", text_all):
        name = m.group(1)
        block = next((b for b in body if m.group(0) in b["text"]), None)
        add("dataset", name, "论文使用的数据集/语料：%s" % m.group(0), anchor=block["id"] if block else None,
            quote=block["text"][:300] if block else None, page=block["page"] if block else None)

    return kps[:max_items]


# --------------------------------------------------------------------- 问答

def tokenize(s):
    s = (s or "").lower()
    toks = [t for t in re.findall(r"[a-z][a-z0-9\-]{1,}", s) if t not in STOPWORDS]
    cjk = re.findall(r"[\u4e00-\u9fff]+", s)
    for seg in cjk:
        toks += [seg[i:i + 2] for i in range(max(0, len(seg) - 1))]
    return toks


def qa_answer(question, blocks, card):
    cue = [
        (r"研究问题|研究目标|research question|aim|objective|问题是什么", "research_question"),
        (r"数据|样本|数据集|data|dataset|sample|corpus", "data"),
        (r"方法|做法|method|approach|模型|步骤", "method"),
        (r"条件|前提|假设|condition|assumption|when does", "conditions"),
        (r"发现|结果|结论|finding|result|conclusion|提升|accuracy", "findings"),
        (r"局限|不足|限制|limitation|weakness|future work", "limitations"),
        (r"贡献|contribution", "contributions"),
    ]
    for pat, key in cue:
        if re.search(pat, question, re.I) and card.get(key, {}).get("status") == "reported":
            f = card[key]
            return {"question": question, "answer": f["value"], "answer_type": "field:" + key,
                    "anchors": [e["anchor"] for e in f["evidence"]], "evidence": f["evidence"],
                    "confidence": f["confidence"], "uncertainty": []}

    q_terms = set(tokenize(question))
    if not q_terms:
        return {"question": question, "answer": None, "answer_type": "unsupported",
                "anchors": [], "evidence": [], "confidence": "low",
                "uncertainty": ["问题里没有可检索的关键词"]}
    df = {}
    block_terms = []
    for b in blocks:
        ts = tokenize(b["text"])
        block_terms.append(ts)
        for t in set(ts):
            df[t] = df.get(t, 0) + 1
    n_doc = len(blocks)
    best = []
    for b, ts in zip(blocks, block_terms):
        if not ts:
            continue
        tf = {}
        for t in ts:
            tf[t] = tf.get(t, 0) + 1
        score = 0.0
        for t in q_terms:
            if t in tf:
                idf = 1.0 + (n_doc / (1.0 + df.get(t, 0)))
                score += (tf[t] / (tf[t] + 1.2)) * idf
        if score > 0:
            best.append((score, b, ts))
    best.sort(key=lambda x: -x[0])
    if not best:
        return {"question": question, "answer": None, "answer_type": "no_evidence",
                "anchors": [], "evidence": [], "confidence": "low",
                "uncertainty": ["全文检索没有命中问题关键词，拒绝编造"]}
    top_score = best[0][0]
    picks = []
    for score, b, ts in best[:3]:
        sents = split_sentences(b["text"])
        if not sents:
            continue
        scored = sorted(((sum(1 for t in set(tokenize(s)) if t in q_terms), s) for s in sents), key=lambda x: -x[0])
        for _, s in scored[:2]:
            if len(picks) >= 2:
                break
            picks.append({"anchor": anchor_of(b, s[0], s[1]), "page": b["page"], "quote": s[2][:300]})
        if len(picks) >= 2:
            break
    conf = "high" if top_score >= 6 else "medium" if top_score >= 3 else "low"
    return {"question": question, "answer": " ".join(p["quote"] for p in picks)[:700],
            "answer_type": "retrieval_extractive", "anchors": [p["anchor"] for p in picks],
            "evidence": picks, "confidence": conf,
            "uncertainty": [] if conf != "low" else ["检索命中较弱，答案仅为原文摘录，建议人工复核"]}


# --------------------------------------------------------------------- 锚点自检

def validate_evidence(blocks_by_id, card, answers, kps):
    change_records = []
    stats = {"total": 0, "valid": 0, "relocated": 0, "dropped": 0}

    def check(item):
        anchor = item.get("anchor")
        quote = norm_ws(item.get("quote") or "")
        stats["total"] += 1
        block = blocks_by_id.get((anchor or "").split("#")[0])
        if block and quote and quote[:60] in block["text"]:
            stats["valid"] += 1
            return True
        # 迁移：按引文前缀在全文中找
        head = quote[:40]
        if head:
            for bid, b in blocks_by_id.items():
                if head in b["text"]:
                    old = anchor
                    item["anchor"] = bid
                    item["page"] = b["page"]
                    item["relocated_from"] = old
                    stats["relocated"] += 1
                    change_records.append({"what": "anchor_relocated", "from": old, "to": bid,
                                           "reason": "引文在原文中可定位，原锚点块号偏移"})
                    return True
        stats["dropped"] += 1
        change_records.append({"what": "evidence_dropped", "anchor": anchor,
                               "reason": "引文无法在原块中逐字核对，已丢弃，避免不可核验的引用"})
        return False

    for key, f in card.items():
        if f.get("status") != "reported":
            continue
        f["evidence"] = [e for e in f["evidence"] if check(e)]
    for a in answers:
        a["evidence"] = [e for e in a.get("evidence", []) if check(e)]
        a["anchors"] = [e["anchor"] for e in a["evidence"]]
    for kp in kps:
        kp["evidence"] = [e for e in kp.get("evidence", []) if check(e)]
    rate = (stats["valid"] + stats["relocated"]) / stats["total"] if stats["total"] else 1.0
    return stats, round(rate, 4), change_records


# --------------------------------------------------------------------- 渲染

def fmt_evidence(ev, limit=1):
    if not ev:
        return "—"
    return "；".join("%s（p%s）" % (e["anchor"], e.get("page")) for e in ev[:limit])


def render_notes_md(result):
    p = result.get("paper", {})
    lines = ["# 阅读笔记：%s" % (p.get("title") or result.get("input", {}).get("file")), "",
             "- case_id：`%s`" % result.get("case_id"),
             "- 作者：%s" % (p.get("authors") or "未识别（PDF 未给出可定位的作者行）"),
             "- 页数：%s ｜ 语言：%s ｜ 解析引擎：%s %s" % (
                 p.get("pages"), p.get("language"), SKILL_NAME, VERSION), ""]
    card = result.get("card", {})
    lines += ["## 论文卡片（统一字段，可并排比较）", "",
              "| 字段 | 内容 | 锚点 | 置信 |", "|---|---|---|---|"]
    for key, label, _, _ in FIELD_DEFS:
        f = card.get(key) or {}
        if f.get("status") == "reported":
            val = (f.get("value") or "").replace("|", "\\|")
            lines.append("| %s | %s | %s | %s |" % (label, val, fmt_evidence(f.get("evidence")), f.get("confidence")))
        else:
            lines.append("| %s | 未报告（按规则检索未命中，需人工复核） | — | %s |" % (label, f.get("confidence")))
    lines += ["", "## 章节结构（与论文自身顺序一致，不套通用模板）", ""]
    for sec in result.get("structure", {}).get("sections", []):
        indent = "  " * max(0, sec.get("level", 1) - 1)
        lines.append("%s- **%s**（p%s，锚点 `%s`，正文 %d 块）" % (
            indent, sec["title"], sec.get("page"), sec.get("anchor"), len(sec.get("blocks", []))))
        if sec.get("body"):
            lines.append("%s  承接：%s" % (indent, sec["body"]))
    lines += ["", "## 知识点（可检索条目）", "", "| id | 类型 | 术语 | 定义/值 | 锚点 |", "|---|---|---|---|---|"]
    for kp in result.get("knowledge_points", []):
        lines.append("| %s | %s | %s | %s | %s |" % (
            kp["id"], kp["type"], kp["term"], (kp.get("definition") or "").replace("|", "\\|")[:160],
            fmt_evidence(kp.get("evidence"))))
    if result.get("answers"):
        lines += ["", "## 问题与证据", ""]
        for a in result["answers"]:
            lines.append("- **%s**  \n  答：%s  \n  证据：%s ｜ 置信：%s" % (
                a["question"], a.get("answer") or "（无充分证据）", fmt_evidence(a.get("evidence")), a.get("confidence")))
    lines += ["", "## 局限与不确定性", ""]
    if result.get("uncertainty"):
        for u in result["uncertainty"]:
            lines.append("- %s" % (u.get("reason") if isinstance(u, dict) else u))
    else:
        lines.append("- 无（未发现页面级解析失败）")
    ac = result.get("anchor_check") or {}
    lines += ["", "## 锚点格式与自查", "",
              "- 锚点：`p{页}b{页内块号}#{块内字符起-止}`，例如 `p3b7#0-186`；引文均为原文逐字子串。"]
    if ac.get("total"):
        lines.append("- 自查：共 %d 条引文，有效 %d、迁移 %d、丢弃 %d，有效率 %s。" % (
            ac.get("total", 0), ac.get("valid", 0), ac.get("relocated", 0),
            ac.get("dropped", 0), ac.get("validity_rate")))
    else:
        lines.append("- 自查：本次没有可校验的引文（无文字层或未识别到字段/知识点）。")
    lines += ["", "> 本文件由 `paper-notes` 规则引擎生成；凡标 `not_reported` 的字段表示按规则未检索到，"
                  "不代表论文没有该内容，需人工复核。"]
    return "\n".join(lines) + "\n"


def build_index(result):
    rows = []
    for key, label, _, _ in FIELD_DEFS:
        f = result["card"].get(key) or {}
        if f.get("status") == "reported":
            rows.append({"kind": "card", "id": key, "text": f["value"],
                         "anchors": [e["anchor"] for e in f["evidence"]],
                         "terms": tokenize(f["value"])[:20]})
    for sec in result["structure"]["sections"]:
        rows.append({"kind": "section", "id": sec["id"], "text": sec["title"],
                     "anchors": [sec["anchor"]], "terms": tokenize(sec["title"])})
    for kp in result["knowledge_points"]:
        rows.append({"kind": "knowledge_point", "id": kp["id"], "text": "%s — %s" % (kp["term"], kp.get("definition", "")),
                     "anchors": [e["anchor"] for e in kp.get("evidence", [])],
                     "terms": tokenize(kp["term"] + " " + kp.get("definition", ""))[:20]})
    for i, a in enumerate(result.get("answers", []), 1):
        rows.append({"kind": "answer", "id": "a%02d" % i, "text": a.get("answer") or "",
                     "anchors": a.get("anchors", []), "terms": tokenize(a["question"])})
    return rows


# --------------------------------------------------------------------- 主流程

def run(input_path, out_dir, case_id=None, questions_override=None, task_md=None, echo=True):
    t0 = time.time()
    os.makedirs(out_dir, exist_ok=True)
    if not os.path.exists(input_path):
        result = {"case_id": case_id or os.path.splitext(os.path.basename(input_path))[0], "status": "failed",
                  "skill": {"name": SKILL_NAME, "version": VERSION},
                  "paper": {}, "structure": {"sections": []}, "card": {}, "knowledge_points": [], "answers": [],
                  "uncertainty": [{"scope": "file", "reason": "输入文件不存在：%s" % input_path}],
                  "limits": ["输入缺失时不做任何猜测性产物。"], "change_records": [],
                  "anchor_check": {"total": 0, "valid": 0, "relocated": 0, "dropped": 0, "validity_rate": None},
                  "artifacts": {}}
        json.dump(result, open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        if echo:
            print(json.dumps({"case_id": result["case_id"], "status": "failed", "reason": "input missing",
                              "out": out_dir}, ensure_ascii=False, indent=1))
        return result

    try:
        pdf_path, cid, case = resolve_input(input_path)
    except (SystemExit, ValueError, OSError) as exc:
        result = {"case_id": case_id or os.path.splitext(os.path.basename(input_path))[0], "status": "failed",
                  "skill": {"name": SKILL_NAME, "version": VERSION}, "paper": {}, "structure": {"sections": []},
                  "card": {}, "knowledge_points": [], "answers": [],
                  "uncertainty": [{"scope": "input", "reason": str(exc)}],
                  "limits": ["输入不符合约定（需要 PDF 或含 PDF 的 case.json），未做猜测性提取。"],
                  "change_records": [],
                  "anchor_check": {"total": 0, "valid": 0, "relocated": 0, "dropped": 0, "validity_rate": None},
                  "artifacts": {}}
        json.dump(result, open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        if echo:
            print(json.dumps({"case_id": result["case_id"], "status": "failed", "reason": str(exc), "out": out_dir},
                             ensure_ascii=False, indent=1))
        return result
    case_id = case_id or cid or os.path.splitext(os.path.basename(pdf_path))[0]

    result = {"case_id": case_id, "status": "failed", "skill": {"name": SKILL_NAME, "version": VERSION,
              "engine": "pure-python PDF parser + layout reconstruction + rule-based notes"},
              "input": {"file": os.path.basename(pdf_path), "sha256": sha256_of(pdf_path)},
              "paper": {}, "structure": {"sections": [], "order": "原文顺序", "alignment": "标题块定位，不套模板"},
              "card": {}, "knowledge_points": [], "answers": [], "uncertainty": [], "limits": [],
              "change_records": [], "anchor_check": {}, "artifacts": {}}

    try:
        doc = load_document(pdf_path)
    except Exception as exc:
        result["uncertainty"].append({"scope": "file", "reason": str(exc)})
        result["limits"].append("无法打开该 PDF（加密/损坏/非 PDF）：如实报错，未做猜测性提取。")
        json.dump(result, open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        if echo:
            print(json.dumps({"case_id": case_id, "status": result["status"], "reason": str(exc), "out": out_dir},
                             ensure_ascii=False, indent=1))
        return result

    blocks = doc["blocks"]
    text_all = " ".join(b["text"] for b in blocks)
    pages = len(doc["pages"])
    result["paper"] = {
        "pages": pages,
        "chars": len(text_all),
        "language": "zh" if (text_all and len(CJK_RE.findall(text_all)) / max(len(text_all), 1) > 0.15) else "en",
        "text_layer": len(text_all) >= 200,
    }
    for w in doc["warnings"]:
        result["uncertainty"].append({"scope": "page", "reason": w})

    if len(text_all) < 200:
        result["status"] = "partial"
        result["uncertainty"].append({"scope": "document", "reason": "PDF 没有可提取文字层（疑似扫描件/图片版）"})
        result["limits"].append("扫描件需先 OCR；本 Skill 不伪造文字，因此只报 partial，并给出可人工接管的位置。")
        result["anchor_check"] = {"total": 0, "valid": 0, "relocated": 0, "dropped": 0, "validity_rate": None}
        result["summary"] = {"sections": 0, "knowledge_points": 0, "field_reported": 0, "anchors": 0,
                             "anchor_validity": None, "answers": 0,
                             "elapsed_s": round(time.time() - t0, 1)}
        notes = render_notes_md(result)
        open(os.path.join(out_dir, "notes.md"), "w", encoding="utf-8").write(notes)
        result["artifacts"] = {"notes_md": "notes.md"}
        json.dump(result, open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        if echo:
            print(json.dumps({"case_id": case_id, "status": result["status"], "summary": result["summary"],
                              "out": out_dir}, ensure_ascii=False, indent=1))
        return result

    body_size = body_size_of(doc)
    front, sections = build_structure(doc, body_size)
    result["paper"]["title"] = front.get("title")
    result["paper"]["authors"] = front.get("authors")
    result["paper"]["year"] = None
    m = re.search(r"\b(19|20)\d{2}\b", text_all[:3000]) or re.search(r"arXiv:\s*(19|20)\d{2}", text_all[:6000])
    if m:
        result["paper"]["year"] = m.group(0)

    for sec in sections:
        sec_text = section_text(sec)
        first = split_sentences(sec_text)[:1]
        sec["body"] = (first[0][2][:220] if first else "")
        sec["char_count"] = len(sec_text)
    result["structure"]["sections"] = [
        {"id": s["id"], "title": s["title"], "kind": section_kind(s), "level": s["level"],
         "anchor": s["anchor"], "page": s["page"], "blocks": [b["id"] for b in s["blocks"]],
         "body": s.get("body"), "char_count": s.get("char_count")} for s in sections
    ]
    result["structure"]["section_count"] = len(sections)

    card, not_reported = card_from_sections(sections, [section_kind(s) for s in sections])
    result["card"] = card
    kps = knowledge_points(sections)
    result["knowledge_points"] = kps

    questions = list(questions_override or [])
    if not questions and isinstance(case, dict):
        questions = extract_questions(case, task_md)
    if not questions and task_md:
        questions = extract_questions({}, task_md)
    result["answers"] = [qa_answer(q, blocks, card) for q in questions]

    blocks_by_id = {b["id"]: b for b in blocks}
    stats, rate, changes = validate_evidence(blocks_by_id, card, result["answers"], kps)
    result["anchor_check"] = dict(stats, validity_rate=rate)
    result["change_records"] = changes

    if result["paper"].get("title") is None:
        result["uncertainty"].append({"scope": "title", "reason": "首页未找到明显的大字号标题行，title 置空而非猜测"})
    if not sections:
        result["uncertainty"].append({"scope": "structure", "reason": "未识别到章节标题，结构为空；不套用通用模板"})
    if not_reported:
        result["uncertainty"].append({"scope": "card", "reason": "以下字段未检索到可引用原句：%s" % "、".join(not_reported)})

    ok_card = sum(1 for k, _, _, _ in FIELD_DEFS if card[k]["status"] == "reported")
    if ok_card >= 3 and len(sections) >= 3:
        result["status"] = "success"
    else:
        result["status"] = "partial"
        result["limits"].append("结构或卡片覆盖不足，按 partial 报出，附带已完成的字段与证据。")

    notes = render_notes_md(result)
    open(os.path.join(out_dir, "notes.md"), "w", encoding="utf-8").write(notes)
    rows = build_index(result)
    with open(os.path.join(out_dir, "index.jsonl"), "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    json.dump({"anchor_check": result["anchor_check"], "change_records": changes},
              open(os.path.join(out_dir, "anchors.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    result["summary"] = {"sections": len(sections), "knowledge_points": len(kps),
                         "field_reported": ok_card, "anchors": stats["total"], "anchor_validity": rate,
                         "answers": len(result["answers"]), "elapsed_s": round(time.time() - t0, 1)}
    result["artifacts"] = {"notes_md": "notes.md", "index_jsonl": "index.jsonl", "anchors_json": "anchors.json"}

    # case 里若有 output_contract，逐项回显字段，缺的显式置 null（不编造）
    contract = case.get("output_contract") if isinstance(case, dict) else None
    if isinstance(contract, dict):
        keys = contract.get("fields") if isinstance(contract.get("fields"), list) else list(contract.keys())
        echo_map = {}
        for k in keys:
            if k in result:
                echo_map[k] = result[k]
            elif k in card:
                echo_map[k] = card[k]
            else:
                echo_map[k] = None
                result["uncertainty"].append({"scope": "output_contract", "reason": "契约字段 %s 无法由本 Skill 产出，已置 null" % k})
        result["output_contract"] = echo_map

    result["elapsed_s"] = round(time.time() - t0, 1)
    json.dump(result, open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    if echo:
        print(json.dumps({"case_id": case_id, "status": result["status"], "summary": result["summary"],
                          "anchor_check": result["anchor_check"], "out": out_dir}, ensure_ascii=False, indent=1))
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description="paper-notes: chapter-aligned structured reading notes with anchors")
    ap.add_argument("--input", required=True, help="PDF 路径或 case.json")
    ap.add_argument("--out", default="output", help="输出目录（默认 output）")
    ap.add_argument("--case-id", default=None)
    ap.add_argument("--questions", default=None, help="问题列表文件（一行一问），或 JSON 数组")
    ap.add_argument("--task-md", default=None, help="可选的 task.md，用来自动抽取问题")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    questions = None
    if args.questions:
        raw = open(args.questions, encoding="utf-8-sig").read()
        if args.questions.lower().endswith(".json"):
            try:
                data = json.loads(raw)
            except ValueError:
                data = None
            if isinstance(data, list):
                questions = [x if isinstance(x, str) else (x.get("question") or x.get("prompt") or "")
                             for x in data]
                questions = [q for q in questions if q]
            else:
                questions = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        else:
            questions = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    task_md = (open(args.task_md, encoding="utf-8-sig", errors="replace").read()
               if args.task_md and os.path.exists(args.task_md) else None)
    res = run(args.input, args.out, case_id=args.case_id, questions_override=questions,
              task_md=task_md, echo=not args.quiet)
    return 0 if res.get("status") in ("success", "partial") else 1


if __name__ == "__main__":
    sys.exit(main())
