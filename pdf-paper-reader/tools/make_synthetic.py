"""生成带标准答案的合成 PDF，用来量化“阅读顺序”这种没有本地样本的能力。

本机没有任何双栏学术 PDF（要么单栏，要么扫描件），所以我们自造：
- 单栏 / 双栏 / 三栏
- 页眉页脚
- 跨栏大标题
- 题注与“表格”行
输出 PDF + 同名 .truth.json（按正确阅读顺序排列的行文本），
供 score.py 计算字符准确率与顺序准确率。
"""

import json
import os

PAGE_W, PAGE_H = 595.0, 842.0
MARGIN = 50.0
BODY = 9.0
LEAD = 12.0


def esc(s):
    return s.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


class Writer:
    def __init__(self):
        self.objs = {}   # num -> bytes
        self.next = 1

    def add(self, body):
        n = self.next
        self.next += 1
        self.objs[n] = body
        return n

    def build(self, root):
        out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        offs = {}
        for n in sorted(self.objs):
            offs[n] = len(out)
            out += b"%d 0 obj\n" % n + self.objs[n] + b"\nendobj\n"
        xref = len(out)
        count = self.next
        out += b"xref\n0 %d\n" % count
        out += b"0000000000 65535 f \n"
        for n in range(1, count):
            out += b"%010d 00000 n \n" % offs.get(n, 0)
        out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (count, root, xref)
        return bytes(out)


def page_stream(ops):
    return ("\n".join(ops)).encode("latin-1")


def text_op(x, y, size, s, font="F1"):
    return "BT /%s %.2f Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET" % (font, size, x, y, esc(s))


def make(name, ncols, nlines, header=None, footer=None, title=None, caption=None,
         table_rows=0, outdir="examples/synthetic"):
    """一页 PDF；返回 (path, truth)。

    truth 结构：{"page": 1, "columns": n, "lines": [按正确阅读顺序的行文本]}
    """
    w = Writer()
    font = w.add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    ops = []
    truth = []

    col_gap = 22.0
    usable = PAGE_W - 2 * MARGIN
    col_w = (usable - col_gap * (ncols - 1)) / ncols
    top = PAGE_H - 80.0
    if title:
        ops.append(text_op(MARGIN, top, 16.0, title))
        truth.append(title)
        top -= 40.0
    if header:
        ops.append(text_op(MARGIN, PAGE_H - 40.0, 8.0, header))

    y_start = top
    for ci in range(ncols):
        x = MARGIN + ci * (col_w + col_gap)
        y = y_start
        for li in range(nlines):
            line = "C%d L%02d " % (ci + 1, li + 1) + " ".join(
                ["w%d%d" % (li + 1, k + 1) for k in range(4)])
            if ci == 0 and li == 0 and caption:
                line = caption
            ops.append(text_op(x, y, BODY, line))
            truth.append(line)
            y -= LEAD
        if ci == ncols - 1 and table_rows:
            y -= LEAD
            for r in range(table_rows):
                cells = " ".join("R%dC%d" % (r + 1, k + 1) for k in range(3))
                ops.append(text_op(x, y, BODY, cells))
                truth.append(cells)
                y -= LEAD

    if footer:
        ops.append(text_op(MARGIN, 30.0, 8.0, footer))

    content = w.add(b"<< /Length %d >>\nstream\n" % len(page_stream(ops))
                    + page_stream(ops) + b"\nendstream")
    res = w.add(b"<< /Font << /F1 %d 0 R >> >>" % font)
    pages = w.add(b"")  # 占位，稍后回填
    page = w.add(("<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.0f %.0f] "
                  "/Resources %d 0 R /Contents %d 0 R >>"
                  % (pages, PAGE_W, PAGE_H, res, content)).encode())
    w.objs[pages] = b"<< /Type /Pages /Kids [%d 0 R] /Count 1 >>" % page
    cat = w.add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages)
    pdf = w.build(cat)

    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, name + ".pdf")
    with open(path, "wb") as f:
        f.write(pdf)
    tpath = os.path.join(outdir, name + ".truth.json")
    with open(tpath, "w", encoding="utf-8") as f:
        json.dump({"page": 1, "columns": ncols, "lines": truth}, f, ensure_ascii=False, indent=1)
    return path, truth


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    out = os.path.join(root, "examples", "synthetic")
    make("one-col", 1, 24, header="One Column Sample  page 1",
         footer="page 1", title="Single Column Document", outdir=out)
    make("two-col", 2, 22, header="Two Column Sample  page 1", footer="page 1",
         title="Two Column Paper", caption="Table 1: ablation results", outdir=out)
    make("three-col", 3, 18, header="Three Column Sample  page 1", footer="page 1",
         outdir=out)
    print("written to", out)


if __name__ == "__main__":
    main()
