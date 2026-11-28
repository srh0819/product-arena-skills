"""生成一份可复跑的示例论文 PDF（双栏、带章节/数值/缩写/局限），仅用于演示 paper-notes 的输入输出。

不是真实论文，也不冒充平台正式案例；示例输出一律在 notes.md 顶部标注为「示例」。
用法：python examples/make_example_paper.py [out.pdf]
"""

import os
import sys

PAGE_W, PAGE_H = 595.0, 842.0
MARGIN = 50.0
GUTTER = 20.0
BOTTOM = 60.0
COL_W = (PAGE_W - 2 * MARGIN - GUTTER) / 2.0
BODY, LEAD = 9.0, 12.0
CHARS_PER_LINE = 52

TITLE = "Efficient Long-Document Question Answering with Sparse Retrieval"
AUTHORS = "A. Researcher, B. Scientist, C. Engineer - Institute of Information Systems"
ABSTRACT = (
    "Real-world question answering over long documents is limited by context budgets. "
    "We study sparse lexical retrieval combined with a light reranker for long-document question answering. "
    "We evaluate on three public benchmarks: NQ-Long, HotpotQA-Long and ReportQA, and we collect 1,200 "
    "human-annotated questions. Our method, SLR-QA (Sparse Lexical Retrieval for Question Answering), "
    "reduces retrieval cost by 63% while reaching 78.4% answer accuracy, 2.1 points above the dense "
    "baseline. Results hold under the assumption that documents are segmented at section boundaries; "
    "without such segmentation accuracy drops to 71.2%. SLR-QA requires an English dependency parser "
    "and we only evaluated on English documents, which limits generalization."
)

SECTIONS = [
    ("1 Introduction", [
        "Long documents routinely exceed the context window of current language models, so question "
        "answering systems must decide which passages to read. Dense retrieval (DR) is accurate but "
        "expensive: encoding every section with a neural encoder costs more than the answer generation "
        "itself. We ask whether sparse lexical retrieval can preserve answer coverage while cutting cost.",
        "We propose SLR-QA, a two-stage pipeline that retrieves with BM25 inside section boundaries and "
        "reranks the top twenty passages with a small cross-encoder. Our contributions are threefold: "
        "a section-aware sparse index, a cost-controlled reranking schedule, and a controlled evaluation "
        "on three long-document benchmarks.",
    ]),
    ("2 Related Work", [
        "Dense passage retrieval improves recall over BM25 on short passages, but its cost grows linearly "
        "with document length. Sparse methods such as BM25 remain competitive when documents are "
        "segmented at natural boundaries. Prior work reports that reranking the top twenty candidates "
        "recovers most of the gap, which motivates the budget we use here.",
    ]),
    ("3 Method", [
        "We segment each document at section boundaries using the heading hierarchy recovered from the "
        "document layout. We use a BM25 index per section and retrieve the top two hundred passages. "
        "We apply a cross-encoder reranker to the top twenty candidates and compute answer spans with a "
        "span extractor trained on SQuAD 2.0.",
        "The reranker requires a dependency parse for each candidate sentence. Under the assumption that "
        "documents follow a consistent section structure, the pipeline needs no document-level training, "
        "which keeps the compute budget fixed across document lengths.",
    ]),
    ("4 Experiments", [
        "We evaluate on three datasets: NQ-Long, HotpotQA-Long and ReportQA. We collect n = 1,200 "
        "questions from domain experts, each with a gold answer span and a supporting page. We compare "
        "against a dense retrieval baseline with identical reranking, so only the first stage differs.",
        "We train the reranker for three epochs with a batch size of 32 and a learning rate of 2e-5. "
        "All numbers are averaged over five runs; we report standard deviations in the appendix.",
    ]),
    ("5 Results", [
        "SLR-QA achieves 78.4% answer accuracy, 2.1 points above the dense baseline of 76.3%, and the "
        "difference is significant (p < 0.01). Retrieval cost is reduced by 63% because BM25 runs on "
        "section-sized units. On ReportQA the gain is larger (3.4 points), while on HotpotQA-Long the "
        "two systems are within 0.4 points.",
        "Ablations show that section-aware segmentation contributes 3.1 points and the reranker 1.8 "
        "points; removing both returns the system to the dense baseline. Results hold across document "
        "lengths from 8 to 96 pages.",
    ]),
    ("6 Discussion", [
        "The gains come mostly from segmentation: when sections are recovered correctly, BM25 finds the "
        "gold passage within the first twenty candidates 91% of the time. Errors concentrate on tables "
        "and figures, where our text extraction loses cell structure.",
    ]),
    ("7 Limitations", [
        "SLR-QA requires an English dependency parser, and we only evaluated on English documents. "
        "Documents without section structure degrade to the dense baseline. Our extraction does not "
        "recover tables, so answers grounded in tables are systematically missed. We did not test "
        "multilingual or scanned documents, which remains future work.",
    ]),
    ("8 Conclusion", [
        "Sparse retrieval inside section boundaries is a cheap and effective alternative to dense "
        "retrieval for long-document question answering. The method is simple to reproduce and its "
        "gains are stable across three benchmarks, provided that section boundaries are available.",
    ]),
    ("References", [
        "[1] A. Author. Dense retrieval for open-domain QA. In Proceedings of ACL, 2020.",
        "[2] B. Author. BM25 revisited for long documents. In Proceedings of SIGIR, 2019.",
        "[3] C. Author. Reranking with cross-encoders. arXiv:2104.01234, 2021.",
    ]),
]


def esc(s):
    return s.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


class Writer:
    def __init__(self):
        self.objs, self.next = {}, 1

    def add(self, body):
        n = self.next
        self.next += 1
        self.objs[n] = body
        return n

    def build(self, root):
        out, offs = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"), {}
        for n in sorted(self.objs):
            offs[n] = len(out)
            out += b"%d 0 obj\n" % n + self.objs[n] + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n" % self.next
        out += b"0000000000 65535 f \n"
        for n in range(1, self.next):
            out += b"%010d 00000 n \n" % offs.get(n, 0)
        out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (self.next, root, xref)
        return bytes(out)


def wrap(text, width=CHARS_PER_LINE):
    words, lines, cur = text.split(), [], ""
    for w in words:
        cand = (cur + " " + w).strip()
        if len(cand) <= width:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def main(out_path):
    w = Writer()
    font = w.add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    pages = w.add(b"")
    ops_pages = []
    state = {"ops": [], "y": PAGE_H - 80.0, "col": 0, "page": 1}

    def new_page():
        if state["ops"]:
            ops_pages.append(state["ops"])
        state["ops"], state["y"], state["col"], state["page"] = [], PAGE_H - 80.0, 0, state["page"] + 1

    def col_x():
        return MARGIN + state["col"] * (COL_W + GUTTER)

    def put(text, size=BODY, lead=LEAD, indent=0.0):
        nonlocal_ops = state["ops"]
        nonlocal_ops.append("BT /F1 %.2f Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET" % (
            size, col_x() + indent, state["y"], esc(text)))
        state["y"] -= lead

    def ensure_space(h):
        if state["y"] - h < BOTTOM:
            if state["col"] == 0:
                state["col"] = 1
                state["y"] = state.get("body_top") or PAGE_H - 80.0
            else:
                new_page()
                state["body_top"] = PAGE_H - 80.0
                state["y"] = PAGE_H - 80.0

    # 通栏标题 + 作者（用第 1 页宽度做居中近似）
    state["ops"].append("BT /F1 16.00 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET" % (
        MARGIN, state["y"], esc(TITLE)))
    state["y"] -= 24
    state["ops"].append("BT /F1 10.00 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET" % (
        MARGIN, state["y"], esc(AUTHORS)))
    state["y"] -= 26
    # 通栏摘要：真实论文常见形态（整行跨越 gutter）
    put("Abstract", 11.0, 16.0)
    for ln in wrap(ABSTRACT, 108):
        ensure_space(LEAD)
        state["ops"].append("BT /F1 9.00 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET" % (MARGIN, state["y"], esc(ln)))
        state["y"] -= LEAD
    # 正文从摘要下方的双栏顶部开始
    state["y"] -= 28
    state["col"] = 0
    state["body_top"] = state["y"]

    for head, paras in SECTIONS:
        ensure_space(40)
        put(head, 11.0, 15.0)
        for p in paras:
            for ln in wrap(p):
                ensure_space(LEAD)
                put(ln)
            state["y"] -= 4
    ops_pages.append(state["ops"])

    kids = []
    for i, ops in enumerate(ops_pages, 1):
        content = ("\n".join(ops) + "\nBT /F1 8 Tf 1 0 0 1 %.2f 30 Tm (page %d) Tj ET" % (MARGIN, i)).encode("latin-1")
        cnum = w.add(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        res = w.add(b"<< /Font << /F1 %d 0 R >> >>" % font)
        pnum = w.add(("<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.0f %.0f] /Resources %d 0 R "
                      "/Contents %d 0 R >>" % (pages, PAGE_W, PAGE_H, res, cnum)).encode())
        kids.append(pnum)
    w.objs[pages] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % k for k in kids), len(kids))
    cat = w.add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages)
    data = w.build(cat)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(data)
    print("wrote %s (%d bytes, %d pages)" % (out_path, len(data), len(kids)))


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "example_paper.pdf")
    main(target)
