# pdf-paper-reader

把科研 PDF 解析成**可核验**的结构化结果：正文逐字提取、栏序正确、按块给出页码与 bbox 证据；读不出来就如实标注，不猜、不补。

面向「文献文档解析」类任务：回答问题时要指回原文，而不是给一段看起来像全文的文本。

## 为什么需要它

通用 PDF 提取常见三种失败：

1. **双栏串行** —— 左右栏按 y 坐标交错，句子被拼成"左半句 + 右半句"，后续问答全部读错；
2. **证据缺失** —— 只有一大段文本，无法回答"依据在第几页哪一段"；
3. **扫描件幻觉** —— 无文字层时模型凭封面信息编造内容。

本 Skill 针对这三点：先版面（先找栏再聚行）、再证据（每块带页码/栏号/bbox）、最后诚实边界（failed/partial + uncertainty）。

## 安装

零第三方依赖，Python ≥ 3.8 即可：

```bash
python3 scripts/extract.py --input paper.pdf --out output
```

无需 pip install，无网络请求。

## 目录

```
pdf-paper-reader/
├── SKILL.md              # 入口：何时用、输入输出契约、方法与限制（Agent 读这个）
├── README.md
├── scripts/
│   ├── pdfcore.py        # PDF 对象层/字体层/内容流：ObjStm、ToUnicode、Type0 /W 字宽、文字算子
│   ├── layout.py         # 版面层：空白带找栏 → 跨栏行切区域 → 行 → 块 → 阅读顺序
│   ├── extract.py        # CLI 入口：PDF 或 case.json → result.json / report.md / pages/
│   └── find.py           # 证据检索：按关键词或页码找块，输出 p{页}/{块id}/bbox
├── examples/
│   ├── synthetic/        # 三份合成样张（单栏/双栏/三栏）+ 标准答案 truth.json
│   └── out/              # two-col 的示例输出（示例，非正式结果）
└── tools/                # 开发自测，运行时不依赖
    ├── make_synthetic.py # 生成带标准答案的 PDF
    └── score.py          # 字符准确率 / 顺序倒置 / 栏数对比
```

## 十秒开始

```bash
# 1) 解析
python3 scripts/extract.py --input examples/synthetic/two-col.pdf --out /tmp/out --case-id demo
# → status=success pages=1 chars=896

# 2) 找证据
python3 scripts/find.py --index /tmp/out/result.json --query "w11"
# → [p1 p1b14 paragraph bbox=[308.5, 722.0, 407.5, 731.0]] 命中: 11, 2

# 3) 自测 benchmark
python3 tools/score.py examples/synthetic
```

## 输出

`result.json` 关键字段：

| 字段 | 说明 |
|---|---|
| `case_id` / `status` | 输入标识；`success` / `partial` / `failed` |
| `document.pages[].columns` | 该页判定栏数（1/2/3） |
| `document.pages[].blocks[]` | 阅读顺序排列；每块 `id`、`kind`、`column`、`bbox`、`text` |
| `evidence[]` | 页级来源与 bbox 单位说明 |
| `uncertainty[]` | 空页、乱码率过高、分栏不确定等，逐条给页码与原因 |
| `limits[]` | 本版本明确不做的事 |
| `stats` | 字符数、耗时 |

`report.md` 为人读版，`pages/pNNN.md` 为单页文本（块 id 可直接引用）。

## Benchmark（本机实测，可复现）

| 样本 | 页数 | 字符 | status | 字符准确率 | 顺序 |
|---|---|---|---|---|---|
| synthetic one-col | 1 | 513 | success | 0.9750 | 25/25，0 倒置 |
| synthetic two-col | 1 | 896 | success | 0.9859 | 45/45，0 倒置 |
| synthetic three-col | 1 | 1053 | success | 0.9870 | 54/54，0 倒置 |
| LaTeX 论文（英文双栏） | 53 | 103173 | success | — | 栏数 2/2 |
| 中文手册（海报式排版） | 21 | 8081 | success | — | 栏数 1/1 |
| 扫描件（无文字层） | 6 | 0 | failed | — | 如实失败 |

字符准确率 = `difflib.SequenceMatcher(None, truth, extracted, autojunk=False)`，对合成样张的逐字比对。

## 方法概览

1. **对象层**：正则扫 `N 0 obj`，展开 PDF 1.5+ `/ObjStm`（不展开时现代 PDF 会显示 0 页）；`/Encrypt` 直接报错。
2. **字体层**：`ToUnicode` CMap（bfchar/bfrange）+ Type0 双字节；字宽取 `/Widths`，Type0 取 `DescendantFonts[0]` 的 `/W`、`/DW`。
3. **文字层**：解析 `Tj/TJ/'/"`，按 `Tm/Td/TD/T*/cm` 定位置；词间空格 = 空格字形或 ≥ 0.15 em 的 TJ 负位移；`8 . 4` 类假空格只修"数字-点-数字"。
4. **版面层**：窄行 x 覆盖率找纵向空白带 → 用"几乎无文字跨越"验证是真 gutter（页眉假空白会被否决）→ 跨栏行（通栏标题）切横向区域 → 区域×栏×行×块。
5. **证据层**：每块记页码、栏号、bbox、行数；不确定项进 `uncertainty`，不进正文。

## 适用与限制

适用：数字版 PDF 论文/报告（单栏、双栏、三栏、中英文混排）。

不做：表格单元格重建、公式语义解析、OCR、图片文字提取、加密 PDF 破解、环绕/斜排等非规则版面的栏判定保证。

## 复现自测

```bash
python3 tools/make_synthetic.py examples/synthetic   # 重新生成样张与 truth
python3 tools/score.py examples/synthetic
```

期望：三份样张均 0 倒置、栏数全对、字符准确率 > 0.97。

## 维护

- 版本：v0.1.0（2026-11）。
- 已知边界：海报式/装饰性排版会退化为"每行一块"（阅读顺序仍正确，段落粒度变粗）。
- 修改 `layout.py` 的分栏参数后，务必重跑 `tools/score.py` 防退化。
