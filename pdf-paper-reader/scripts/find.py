"""在解析结果里按关键词找证据，便于“回答问题并给出依据”。

用法：
  python find.py --index out/result.json --query "学习率 warmup 收敛" [--k 5]
  python find.py --index out/result.json --page 3          # 列某页全部块

输出每条命中的：页码、块编号、bbox、命中词、原文片段。不做任何改写或总结。
"""

import argparse
import json
import re
import sys

TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z\-']+|\d+(?:\.\d+)?|[\u4e00-\u9fff]")


def tokens(s):
    return [t.lower() for t in TOKEN_RE.findall(s or "")]


def load(index_path):
    with open(index_path, encoding="utf-8") as f:
        return json.load(f)


def blocks_of(result):
    for page in result.get("document", {}).get("pages", []):
        for b in page.get("blocks", []):
            yield page["page"], b


def snippet(text, terms, width=160):
    low = text.lower()
    pos = -1
    for t in terms:
        p = low.find(t)
        if p >= 0 and (pos < 0 or p < pos):
            pos = p
    if pos < 0:
        return text[:width]
    start = max(0, pos - 40)
    return ("…" if start else "") + text[start:start + width]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", required=True)
    ap.add_argument("--query", default="")
    ap.add_argument("--page", type=int, default=0)
    ap.add_argument("--k", type=int, default=5)
    args = ap.parse_args(argv)

    result = load(args.index)
    if args.page:
        for pno, b in blocks_of(result):
            if pno == args.page:
                print("[p%d %s bbox=%s] %s" % (pno, b["id"], b["bbox"], b["text"]))
        return 0

    terms = tokens(args.query)
    if not terms:
        print("请给 --query 或 --page", file=sys.stderr)
        return 2
    scored = []
    for pno, b in blocks_of(result):
        low = b["text"].lower()
        tset = set(tokens(b["text"]))
        hit = [t for t in terms if t in tset or t in low]
        if not hit:
            continue
        # 命中的查询词越多越靠前；正文块略优先于页眉页脚
        score = len(set(hit)) * 2 + (0.5 if b["kind"] == "paragraph" else 0)
        scored.append((score, len(hit), pno, b, hit))
    scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
    if not scored:
        print("没有命中：请换关键词（结果里不含该词，不要据此编造答案）")
        return 1
    for score, n, pno, b, hit in scored[:args.k]:
        print("[p%d %s %s bbox=%s] 命中: %s" % (
            pno, b["id"], b["kind"], b["bbox"], ", ".join(sorted(set(hit)))))
        print("    " + snippet(b["text"], terms))
    return 0


if __name__ == "__main__":
    sys.exit(main())
