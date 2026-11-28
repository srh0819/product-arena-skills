---
name: pdf-paper-reader
description: 把科研 PDF 解析成可核验的结构化结果（正文 + 阅读顺序 + 页码/块/bbox 证据），用于"读一篇论文/PDF、回答问题并给出原文依据、提取正文与章节、纠正双栏串栏、核对页码位置、判断扫描件无法提取"这类任务。当输入是 PDF 或 case.json 且需要逐字原文与出处时使用；遇到无文字层扫描件会如实报 partial/failed，不做 OCR 也不猜测。
---

# PDF 文献解析（阅读顺序 + 页码证据）

## 1. 何时使用

用：
- 任务要求读一份 PDF（论文、报告、手册），回答里面的问题，并**给出依据**（页码/段落/图表位置）；
- 要求"逐字提取正文、保持阅读顺序、按章节切分、保留页码锚点"；
- 需要判断"材料里没写 / 读不出来"，而不是要一段看起来像全文的文本。

不用：
- 输入不是 PDF（docx/pptx/xlsx 走对应的 office skill）；
- 需要理解公式的数学含义、或需要识别图片里的内容（本 Skill 只把公式当字符保留，不做 OCR/图像理解）；
- 需要重建表格单元格结构（跨行跨列合并）。表格按文本行提取，结构重建不在范围内。

## 2. 输入

| 输入 | 说明 |
|---|---|
| `--input <pdf>` | 直接给 PDF 路径 |
| `--input <case.json>` | 平台标准输入：自动在 case.json 的 `pdf/file/path/input/document/material/source` 字段里找 PDF，找不到则用 case.json 同目录（或 `/input`）下的第一个 PDF，并把 `case_id` 带进结果 |
| `--out <dir>` | 输出目录，默认 `output`；内部会建 `pages/` 子目录 |

原论文/原始文件是唯一事实依据：不依据文件名、领域标签或常识补内容。

## 3. 输出契约

`<out>/result.json`（UTF-8），字段固定：

```json
{
  "case_id": "由 case.json 或文件名推断",
  "status": "success | partial | failed",
  "input": {"file": "论文.pdf", "sha256": "...", "pages": 53},
  "engine": {"name": "pdf-skill", "version": "0.1.0", "backend": "pure-python", "dependencies": ["python>=3.8 stdlib only"]},
  "document": {
    "page_count": 53,
    "pages": [{
      "page": 1, "width": 595.0, "height": 842.0, "columns": 2, "body_size": 10.0,
      "char_count": 3120,
      "blocks": [{
        "id": "p1b3", "kind": "paragraph|heading|heading_span|caption|reference_heading|page_header|page_footer",
        "column": 1, "bbox": [x0, y0, x1, y1], "lines": 6,
        "text": "逐字原文"
      }]
    }]
  },
  "evidence": [{"page": 1, "blocks": 12, "columns": 2, "source": "PDF 内容流文字…", "bbox_unit": "pt, origin=left-bottom"}],
  "uncertainty": [{"scope": "page 7", "reason": "字体缺少 ToUnicode 映射，128/187 字符无法还原…"}],
  "limits": ["表格只按文本行提取…"],
  "change_log": ["v0.1.0 首版：…"],
  "stats": {"chars": 103055, "seconds": 12.4}
}
```

- `blocks` 的顺序**就是阅读顺序**（区域自上而下 × 栏自左而右 × 栏内自上而下）。
- `bbox` 单位 pt，原点左下角；`id`（`p{页}b{序}`）是引用锚点，回答问题时必须带上它或页码。
- `status`：全部页面有文字且乱码率低 = `success`；有空页/乱码页 = `partial`；全文 0 字符 = `failed`。

同时产出：
- `<out>/report.md`：人读版，逐页块列表 + 阅读顺序全文；
- `<out>/pages/pNNN.md`：单页文本，块编号可直接引用。

## 4. 调用步骤

```bash
# 1) 解析（平台标准输入）
python scripts/extract.py --input /input/case.json --out /app/output

# 2) 按问题找证据（每个问题一次；无命中就说明未报告）
python scripts/find.py --index /app/output/result.json --query "learning rate warmup" --k 5

# 3) 需要通读某页时
python scripts/find.py --index /app/output/result.json --page 12
```

自检（不依赖第三方库）：

```bash
python tools/score.py examples/synthetic     # 合成样张：字符准确率 + 顺序倒置数 + 栏数
```

## 5. 处理方法（为什么这样能纠正串栏）

1. **对象层**：正则扫 `N 0 obj`，并展开 PDF 1.5+ 的 `/ObjStm` 对象流（不展开时现代 PDF 会表现为 0 页）；遇到 `/Encrypt` 直接报错。
2. **字体层**：`ToUnicode` CMap（bfchar/bfrange/bfrange 数组）+ Type0 双字节码；字宽取 `/Widths`，Type0 取 `DescendantFonts` 里的 `/W` 与 `/DW`（缺字宽时用 0.5–0.6 em 近似，并在统计上偏向保守）。
3. **文字层**：解析内容流算子，按 `Tj/TJ/'/"` 取字，按 `Tm/Td/TD/T*/cm` 推位置；词间空格 = 空格字形或 ≥0.15 em 的 TJ 负位移；`8 . 4` 这类字距假空格只修"数字-点-数字"。
4. **版面层**（关键）：**先找栏，再聚行**。用窄行的 x 覆盖率找纵向空白带，再用"几乎没有文字跨越"验证是真 gutter（页眉左右两段的假空白会被否决）；跨栏行（通栏标题）把页面切成横向区域；最后 区域→栏→行→块 生成阅读顺序。
5. **证据层**：每个块记页码、栏号、bbox、行数；不确定项写 `uncertainty`，不写进正文。

## 6. 证据与边界规则（必须遵守）

- 引用结论时写 `p{页} {块id}`，例如 `p6 p6b3`；区块定位用 `bbox`。
- 材料里没有：写"**未报告**"，并给出检索过的关键词，不写"大概是"。
- 提取失败（无文字层/乱码）：写"**无法判断**"，附 `uncertainty` 里的原因和页码。
- 材料自相矛盾：两处都引，标明冲突，不做取舍。
- 不把 `page_header/page_footer` 的页码、团队号当正文证据。

## 7. 依赖与运行

- Python ≥ 3.8，**只用标准库**（`zlib`/`re`/`json`/`hashlib`），无需 pip 安装，无网络请求。
- 文件：`scripts/pdfcore.py`（PDF 结构/字体/内容流）、`scripts/layout.py`（版面重建）、`scripts/extract.py`（入口）、`scripts/find.py`（证据检索）；`tools/` 只用于开发自测，运行时不依赖。
- 资源限制：纯文本文件，单文件 < 500 KB，总计 < 2 MB，无符号链接。

## 8. 失败与降级

| 情况 | 行为 |
|---|---|
| 加密 PDF | 抛 `encrypted PDF is not supported`，result.json 写 `failed` + `uncertainty`，不尝试破解 |
| 扫描件/无文字层 | `status=failed`（全篇）或 `partial`（部分页），列出页码，说明需要 OCR |
| 字体无 ToUnicode | 按编码回退解码，乱码率 > 5% 的页面进 `uncertainty`，保留原码位不猜测 |
| 页面解析异常 | 该页 `blocks=[]` + `uncertainty` 记录异常信息，其余页继续 |
| 装饰性/杂志式版面 | 栏判定可能出错，相关页面在 `uncertainty` 标注"分栏判定不确定" |

## 9. 限制

- 表格：按文本行提取，**不重建单元格结构**（跨行跨列、多层表头需下游处理）。
- 公式：字符与位置保留，**不解析数学语义**，上下标以 bbox 近似。
- OCR：不做；扫描件如实失败。
- 图片内文字：不提取。
- 阅读顺序基于纵向空白带 + 跨栏行切分，对非规则排版（环绕图、斜排文字）可能判错。

## 10. 自查清单

- [ ] `result.json` 的 `status` 与 `uncertainty` 是否和实际相符（没有把 partial 写成 success）？
- [ ] 每个答案是否带 `p{页}` 或块 id？有没有把页眉页脚当正文？
- [ ] 双栏页面 `columns` 是否为 2，左右栏文本是否没有互相串？
- [ ] 检索无命中时，是否写了"未报告"而不是编造？
- [ ] 合成样张 `tools/score.py` 是否仍是 0 倒置、栏数全对？

## 11. 最小示例（示例输出）

输入 `examples/synthetic/two-col.pdf`（合成双栏样张，自带标准答案）：

```bash
python scripts/extract.py --input examples/synthetic/two-col.pdf --out /tmp/out --case-id demo
python tools/score.py examples/synthetic
```

示例输出（节选，**为示例**）：

```
status=success pages=1 chars=1145
[p1b1 page_header col1] Two Column Sample  page 1
[p1b2 heading col1] Two Column Paper
[p1b3 caption col1] Table 1: ablation results
[p1b4 paragraph col1] C1 L01 w11 w12 w13 w14 …（左栏自上而下）
[p1b5 paragraph col2] C2 L01 w11 w12 w13 w14 …（右栏接在左栏之后）
```

自测结果（示例，可复现）：`two-col` 字符准确率 0.9859、45/45 行按序、0 倒置、栏数 2/2。

## 12. 版本

- v0.1.0：纯标准库 PDF 解析（ObjStm/ToUnicode/Type0/W 字宽）+ 版面重建（区域/分栏/行/块）+ 页码 bbox 证据 + 证据检索 CLI。
