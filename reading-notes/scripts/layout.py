"""版面重建：Run -> 区域 -> 分栏 -> 行 -> 块。

顺序问题的根源在“按 y 聚行”这一步：双栏页上左右两栏的行 y 相同，
先聚行就会把两栏拼成一行。所以先找纵向空白 gutter 切栏，再在栏内聚行。

流程：
1. 找“跨栏行”（宽度超过内容区 60%），用它们把页面切成若干横向区域（如通栏标题）；
2. 每个区域内按 x 覆盖率找纵向空白带 -> 判定 1/2/3 栏；
3. 栏内按基线聚行、按行距合并成块；
4. 阅读顺序 = 自上而下的区域 × 区域内自左到右的栏 × 栏内自上而下的块。

不猜内容：提取不出的文字写进 notes，不伪造。
"""

import re
from statistics import median

CJK_RE = re.compile(r"[\u2e80-\u9fff\u3000-\u303f\uff00-\uffef]")
CAPTION_RE = re.compile(r"^(table|figure|fig\.?|图|表)\s*[\d一二三四五六七八九十]", re.I)
REF_HEAD_RE = re.compile(r"^(references?|bibliography|参考文献)\s*$", re.I)


def is_cjk(ch):
    return bool(ch) and bool(CJK_RE.match(ch))


def join_text(parts):
    """拼接片段：中文之间不补空格，西文之间补一个。"""
    out = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if not out:
            out = p
        elif is_cjk(out[-1]) or is_cjk(p[0]):
            out += p
        else:
            out += " " + p
    return out


def group_lines(runs):
    """按基线聚行，行内按 x 排序；输入应是同一栏内的 run。"""
    runs = [r for r in runs if r.text and r.text.strip()]
    if not runs:
        return []
    runs.sort(key=lambda r: (-r.y, r.x))
    lines, cur = [], [runs[0]]
    for r in runs[1:]:
        ref = cur[0]
        tol = 0.55 * max(ref.size, 1.0)
        if abs(r.y - ref.y) <= tol:
            cur.append(r)
        else:
            lines.append(cur)
            cur = [r]
    lines.append(cur)
    for ln in lines:
        ln.sort(key=lambda r: r.x)
    return lines


def line_text(line):
    """行内按几何间隙决定要不要补空格：间隙 > 0.2em 才算词间空格。

    只靠“run 断没断”补空格会把 8.4 变成 8 . 4（西文字距调整也会断 run）。
    """
    out = ""
    prev = None
    for r in line:
        t = r.text.strip()
        if not t:
            continue
        if prev is None:
            out = t
        else:
            gap = r.x - (prev.x + max(prev.w, 0.0))
            need = gap > 0.2 * max(r.size, prev.size, 1.0)
            if out.endswith(" ") or t.startswith(" "):
                out += t
            elif is_cjk(out[-1]) and is_cjk(t[0]):
                out += t
            elif need:
                out += " " + t
            else:
                out += t
        prev = r
    # 章节号在 PDF 里常被字距调整拆成 "8 . 4 . 1"，这里只修数字-点-数字这一种
    out = re.sub(r"(?<=\d)\s*\.\s*(?=\d)", ".", out)
    return out


def _bbox_of(items):
    return [round(min(r.x for r in items), 1),
            round(min(r.y for r in items), 1),
            round(max(r.x + max(r.w, 0.0) for r in items), 1),
            round(max(r.y + max(r.size, 0.0) for r in items), 1)]


def _span(line):
    return min(r.x for r in line), max(r.x + max(r.w, 0.0) for r in line)


def _empty_bands(runs, page_w):
    """x 轴覆盖率上的空白带（左闭右开）。"""
    W = int(page_w) + 1
    cov = [0] * W
    for r in runs:
        a, b = max(0, int(r.x)), min(W - 1, int(r.x + max(r.w, 0.0)))
        for x in range(a, b + 1):
            cov[x] += 1
    bands, i = [], 0
    while i < W:
        if cov[i] == 0:
            j = i
            while j < W and cov[j] == 0:
                j += 1
            bands.append((i, j))
            i = j
        else:
            i += 1
    return bands


def _start_cluster_cut(runs, left, right):
    """退化路径：正文行起始 x 呈双峰（两栏各自左对齐）时，用两峰之间的空隙切栏。

    通栏摘要/图注会让"空白带"检测失效（这些行本身跨越 gutter），但它们的起始 x 仍落在
    某一栏的左边界上，所以起始 x 的双峰比空白带更稳。
    """
    xs = sorted(r.x for r in runs)
    clusters, cur = [], [xs[0]]
    for x in xs[1:]:
        if x - cur[-1] <= 18:
            cur.append(x)
        else:
            clusters.append(cur)
            cur = [x]
    clusters.append(cur)
    if len(clusters) != 2:
        return []
    c1, c2 = clusters
    if min(len(c1), len(c2)) < 8:
        return []
    if c1[-1] - c1[0] > 30:
        return []
    # 右栏左边界；通栏摘要的起始 x 也在左栏，必须按"是否跨过右栏起点"剔除，否则会算出负空隙
    start2 = c2[0]
    width = right - left
    if start2 < left + 0.30 * width:
        return []
    in_c1 = [r for r in runs if abs(r.x - c1[0]) <= 18 and r.x + max(r.w, 0.0) < start2 - 4]
    if len(in_c1) < 8:
        return []
    end1 = max(r.x + max(r.w, 0.0) for r in in_c1)
    if start2 - end1 < 8:
        return []
    cut = (end1 + start2) / 2.0
    if (cut - left) < 80 or (right - cut) < 80:
        return []
    return [cut]


def _coverage(runs, left, right):
    W = int(round(right - left))
    if W <= 0:
        return [0]
    cov = [0] * (W + 1)
    span = max(right - left, 1.0)
    for r in runs:
        if max(r.w, 0.0) > 0.85 * span:      # 通栏元素不参与（否则整页都“有字”）
            continue
        a = max(0, int(round(r.x - left)))
        b = min(W, int(round(r.x + max(r.w, 0.0) - left)))
        for i in range(a, b + 1):
            cov[i] += 1
    return cov


def _center_cut(runs, left, right):
    """兜底：在页面中部找“最少被行覆盖”的位置切栏。

    中文期刊的双栏 gutter 常常只有 4–9pt，空白带检测会被跨栏的图/表切碎；
    但正文行的覆盖率在中缝处仍明显偏低，配合“跨越 gutter 的行必须很少”即可判定双栏。
    """
    width = right - left
    if width < 120 or len(runs) < 16:
        return []
    cov = _coverage(runs, left, right)
    W = len(cov) - 1
    lo, hi = int(0.30 * W), int(0.70 * W)
    if hi <= lo:
        return []
    best = min(range(lo, hi + 1), key=lambda i: (cov[i], abs(i - W / 2.0)))
    cut = left + best
    crossing = sum(1 for r in runs if r.x < cut < r.x + max(r.w, 0.0))
    if crossing > max(4, 0.08 * len(runs)):
        return []
    n_left = sum(1 for r in runs if r.x + max(r.w, 0.0) / 2 <= cut)
    n_right = len(runs) - n_left
    if min(n_left, n_right) < 6:
        return []
    if (cut - left) < 0.25 * width or (right - cut) < 0.25 * width:
        return []
    return [cut]


def find_gutters(runs, page_w, all_runs=None):
    """在区域中部找纵向空白带，返回切分点 x 列表（空列表 = 单栏）。

    只看窄行（runs）算空白带，但用全量 run（all_runs）验证：真分栏时几乎
    没有文字跨越 gutter；单栏页面的“空白带”会被大量正文行跨越，必须否决。
    """
    all_runs = all_runs if all_runs is not None else runs
    if len(runs) < 8:
        return []
    left = min(r.x for r in runs)
    right = max(r.x + max(r.w, 0.0) for r in runs)
    width = right - left
    if width < 120:
        return []
    bands = _empty_bands(runs, page_w)
    good = [(a, b) for a, b in bands
            if (b - a) >= 6
            and a > left + 0.18 * width
            and b < right - 0.18 * width]
    good.sort(key=lambda t: t[1] - t[0], reverse=True)
    cuts = []
    band_w = []
    for a, b in good:
        c = (a + b) / 2.0
        if any(abs(c - p) < 0.18 * width for p in cuts):
            continue
        crossing = sum(1 for r in all_runs if r.x < c < r.x + max(r.w, 0.0))
        # 通栏摘要/图注确实会跨越 gutter：容忍少量跨越（真实论文首页摘要常有 10 行左右），
        # 单栏页面的虚线空隙仍会被大量正文行否决。
        if crossing > max(4, 0.10 * len(all_runs)):
            continue
        cuts.append(c)
        band_w.append(b - a)
        if len(cuts) >= 2:
            break
    # 窄空白带（<12pt）多半是同一 gutter 被图表切碎的两个碎片，只保留最靠中间的一条
    if len(cuts) > 1 and min(band_w) < 12:
        center = (left + right) / 2.0
        keep = min(cuts, key=lambda c: abs(c - center))
        cuts, band_w = [keep], [12]
    order = sorted(range(len(cuts)), key=lambda i: cuts[i])
    cuts = [cuts[i] for i in order]
    # 每栏至少要有 80pt 宽
    edges = [left] + cuts + [right]
    for i in range(len(edges) - 1):
        if edges[i + 1] - edges[i] < 80:
            return []
    if not cuts:
        cuts = _start_cluster_cut(runs, left, right)
    if not cuts:
        cuts = _center_cut(runs, left, right)
    return cuts


def split_by_cuts(runs, cuts):
    cols = [[] for _ in range(len(cuts) + 1)]
    for r in runs:
        mid = r.x + max(r.w, 0.0) / 2
        idx = 0
        for c in cuts:
            if mid > c:
                idx += 1
        cols[idx].append(r)
    return cols


def build_blocks(lines):
    """同一栏内的行按行距/左边界/首行缩进合并成块。"""
    if not lines:
        return []
    lines = sorted(lines, key=lambda ln: (-ln[0].y, ln[0].x))
    col_left = min(min(r.x for r in ln) for ln in lines)
    col_right = max(max(r.x + max(r.w, 0.0) for r in ln) for ln in lines)
    blocks, cur = [], [lines[0]]
    for ln in lines[1:]:
        prev = cur[-1]
        gap = prev[0].y - ln[0].y
        h = max(prev[0].size, ln[0].size, 1.0)
        x_now = min(r.x for r in ln)
        x_prev = min(r.x for r in prev)
        aligned = abs(x_now - x_prev) <= 1.2 * h + 2
        indented = x_now > col_left + 0.9 * h and len(cur) >= 1
        prev_text = line_text(prev)
        caption_closed = bool(CAPTION_RE.match(prev_text)) and len(cur) == 1
        prev_short = (max(r.x + max(r.w, 0.0) for r in prev) - x_prev) < 0.55 * max(col_right - col_left, 1.0)
        tight = 0 < gap <= 1.15 * h
        spaced = 0 < gap <= 1.75 * h and (aligned or indented)
        # 字号变化即换块：小标题行常被行距吃掉，但字号仍比正文大
        cur_size = median([r.size for l in cur for r in l]) if cur else h
        size_break = h > 0 and abs(ln[0].size - cur_size) > 0.15 * cur_size
        if (tight or spaced) and not caption_closed and not prev_short and not size_break:
            cur.append(ln)
        else:
            blocks.append(cur)
            cur = [ln]
    blocks.append(cur)
    return blocks


def classify(block, page_w, page_h, body_size):
    text = join_text([line_text(ln) for ln in block])
    sizes = [r.size for ln in block for r in ln]
    size = median(sizes) if sizes else body_size
    ys = [r.y for ln in block for r in ln]
    y = max(ys) if ys else 0.0
    if y > page_h * 0.93 and len(text) < 90:
        return "page_header"
    if y < page_h * 0.075 and len(text) < 90:
        return "page_footer"
    if CAPTION_RE.match(text):
        return "caption"
    if REF_HEAD_RE.match(text.strip()):
        return "reference_heading"
    if size >= body_size * 1.22 and len(text) <= 140:
        return "heading"
    if len(text) <= 30 and not re.search(r"[。：；!?]\s*$", text) and size >= body_size * 1.05:
        return "heading"
    return "paragraph"


def _cluster_by_y(runs, tol):
    runs = sorted(runs, key=lambda r: -r.y)
    groups, cur = [], [runs[0]]
    for r in runs[1:]:
        # 与组内最后一行比较（链式），否则长摘要会被切成每两行一段
        if abs(cur[-1].y - r.y) <= tol:
            cur.append(r)
        else:
            groups.append(cur)
            cur = [r]
    groups.append(cur)
    return groups


def _blocks_in_region(runs, page_w, page_h, body_size, page_no, cuts=None):
    """区域内：找分栏 -> 每栏聚行成块。返回 [(column_index, lines)]，阅读顺序。"""
    if cuts is None:
        if runs:
            widest = max(max(r.w, 0.0) for r in runs)
            narrow = [r for r in runs if max(r.w, 0.0) < 0.80 * max(widest, 1.0)]
            cuts = find_gutters(narrow if len(narrow) >= 8 else runs, page_w, runs)
        else:
            cuts = []
    cols = split_by_cuts(runs, cuts) if cuts else [runs]
    out = []
    for ci, col_runs in enumerate(cols):
        if not col_runs:
            continue
        for blk in build_blocks(group_lines(col_runs)):
            out.append((ci + 1, blk))
    return out, len(cuts) + 1


def analyze_page(runs, page_w, page_h, page_no):
    runs = [r for r in runs if r.text and r.text.strip()]
    if not runs:
        return {"page": page_no, "width": round(page_w, 1), "height": round(page_h, 1),
                "columns": 1, "blocks": [], "notes": ["页面没有可提取的文字层"]}

    sizes = [r.size for ln in [runs] for r in ln]
    body_size = median(sizes) if sizes else 10.0
    left = min(r.x for r in runs)
    right = max(r.x + max(r.w, 0.0) for r in runs)
    content_w = max(right - left, 1.0)

    span_runs = []
    body_runs = runs
    # 只看页眉页脚之外的窄行来判断分栏：页眉常是左右两段，会被误判成一条 gutter
    mid = [r for r in runs if 0.10 * page_h < r.y < 0.90 * page_h]
    narrow = [r for r in mid if max(r.w, 0.0) < 0.80 * content_w]
    page_cuts = find_gutters(narrow, page_w, mid)
    if page_cuts:
        span_runs = [r for r in runs
                     if any(r.x < c < r.x + max(r.w, 0.0) for c in page_cuts)]
        # 同一视觉行里没跨过 gutter 的短行（通栏摘要的最后一行常如此）也算跨栏行，
        # 否则它会被当成正文塞进某一栏，读起来是断句。
        span_line_ys = [r.y for r in span_runs]
        if span_line_ys:
            span_seen = {id(r) for r in span_runs}
            for r in runs:
                if id(r) in span_seen:
                    continue
                if any(abs(r.y - y) <= 0.6 * body_size for y in span_line_ys):
                    span_runs.append(r)
        span_ids = {id(r) for r in span_runs}
        body_runs = [r for r in runs if id(r) not in span_ids]

    # 跨栏行（通栏标题、通栏摘要）把页面切成横向区域；
    # 容差取 1.5 倍行高：连续的通栏摘要行要合成一个段落，而不是每行一个块。
    span_groups = _cluster_by_y(span_runs, 1.5 * body_size) if span_runs else []
    span_ys = [max(r.y for r in g) for g in span_groups]

    regions = {}
    for r in body_runs:
        idx = sum(1 for sy in span_ys if sy > r.y)
        regions.setdefault(idx, []).append(r)

    blocks_out = []
    max_columns = len(page_cuts) + 1
    for idx in range(len(span_groups) + 1):
        region = regions.get(idx)
        if region:
            # gutter 是整页属性：区域内沿用页级切分点，避免图表把某一区域切碎后误判成单栏
            items, ncols = _blocks_in_region(region, page_w, page_h, body_size, page_no,
                                             cuts=page_cuts)
            max_columns = max(max_columns, ncols)
            for col, blk in items:
                text = join_text([line_text(ln) for ln in blk])
                if not text.strip():
                    continue
                blocks_out.append({
                    "id": "p%db%d" % (page_no, len(blocks_out) + 1),
                    "kind": classify(blk, page_w, page_h, body_size),
                    "column": col,
                    "bbox": _bbox_of([r for ln in blk for r in ln]),
                    "lines": len(blk),
                    "text": text,
                })
        if idx < len(span_groups):
            g = span_groups[idx]
            lines = group_lines(g)
            text = join_text([line_text(ln) for ln in lines])
            if text.strip():
                big = [r.size for r in g if r.size >= body_size * 1.15]
                kind = "heading_span" if big and len(text) <= 140 else "paragraph_span"
                blocks_out.append({
                    "id": "p%db%d" % (page_no, len(blocks_out) + 1),
                    "kind": kind,
                    "column": 0,
                    "bbox": _bbox_of(g),
                    "lines": len(lines),
                    "text": text,
                })
    return {"page": page_no, "width": round(page_w, 1), "height": round(page_h, 1),
            "columns": max_columns, "body_size": round(body_size, 1), "blocks": blocks_out}
