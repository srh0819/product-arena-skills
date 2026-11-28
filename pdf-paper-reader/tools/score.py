"""对照标准答案评分：字符准确率 + 阅读顺序倒置数 + 栏数是否判对。

用法:
  python score.py examples/synthetic            # 跑目录下所有 pdf+truth.json
  python score.py cases/two-col.pdf cases/two-col.truth.json
"""

import difflib
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import layout  # noqa: E402
import pdfcore  # noqa: E402


def norm(s):
    return re.sub(r"\s+", "", s)


def extract(pdf_path):
    doc = pdfcore.PDF(pdf_path)
    pages = []
    for i, pg in enumerate(doc.pages):
        w, h = doc.page_size(pg)
        pages.append(layout.analyze_page(pdfcore.extract_runs(doc, pg), w, h, i + 1))
    return pages


def score_one(pdf_path, truth_path):
    truth = json.load(open(truth_path, encoding="utf-8"))
    pages = extract(pdf_path)
    page = pages[truth["page"] - 1]
    ext = norm("".join(b["text"] for b in page["blocks"]))
    gt = norm("".join(truth["lines"]))
    ratio = difflib.SequenceMatcher(None, gt, ext, autojunk=False).ratio()

    positions, found = [], 0
    cursor = 0
    for line in truth["lines"]:
        t = norm(line)
        i = ext.find(t, cursor)
        if i >= 0:
            cursor = i + len(t)
            positions.append(i)
            found += 1
        else:
            j = ext.find(t)
            positions.append(j if j >= 0 else None)
    inv = 0
    vals = [p for p in positions if p is not None]
    for a in range(len(vals)):
        for b in range(a + 1, len(vals)):
            if vals[b] < vals[a]:
                inv += 1
    return {
        "case": os.path.basename(pdf_path),
        "char_ratio": round(ratio, 4),
        "lines": len(truth["lines"]),
        "lines_in_order": found,
        "inversions": inv,
        "columns_expected": truth["columns"],
        "columns_detected": page["columns"],
        "chars_extracted": len(ext),
    }


def main(argv):
    target = argv[1] if len(argv) > 1 else "examples/synthetic"
    rows = []
    if os.path.isdir(target):
        for name in sorted(os.listdir(target)):
            if name.endswith(".pdf"):
                t = os.path.join(target, name[:-4] + ".truth.json")
                if os.path.exists(t):
                    rows.append(score_one(os.path.join(target, name), t))
    else:
        rows.append(score_one(argv[1], argv[2]))
    print("%-16s %8s %7s %7s %6s %6s" % ("case", "characc", "inorder", "inv", "cols", "chars"))
    for r in rows:
        print("%-16s %8.4f %4d/%-3d %7d %6s %6d" % (
            r["case"], r["char_ratio"], r["lines_in_order"], r["lines"],
            r["inversions"], "%d/%d" % (r["columns_detected"], r["columns_expected"]),
            r["chars_extracted"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
