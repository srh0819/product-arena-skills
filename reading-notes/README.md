# reading-notes — 把论文 PDF 读成可复核的笔记

> 作品定位：**文献总结与结构化笔记**（阅读类 Skill）。纯 Python 标准库实现，不联网、不依赖第三方包。
> 设计目标不是"写得像综述"，而是"每条结论都能被逐字回查"。

## 它解决什么问题

读一篇论文时，最容易出错的不是"读不懂"，而是：

1. **读串行**：双栏排版被当单栏读，左右两栏的文字交错成一句假话。
2. **读丢结构**：页眉、页脚、图注、参考文献被当成章节，章节树一塌糊涂。
3. **读假**：把图表旁的数值、别人的相关工作写成本文结论；把"没报告"写成"没有"。
4. **读不回去**：笔记写着"某研究表明…"，但你翻不回原文哪一页哪一段。

本作品针对这四点：版面先判对，章节按证据定，结论只从原文句子里取，且每条都带锚点并逐字校验。

## 处理流程

```
PDF ──► pdfcore：对象/内容流/字体/字符坐标
     ──► layout ：字符 → 行 → 栏 → 块（双面栏、通栏标题、页眉页脚、图注）
     ──► notes  ：标题/作者 → 章节树 → 要素卡片 → 知识点 → 问答 → 锚点校验
     ──► 产物   ：result.json / notes.md / index.jsonl / anchors.json
```

### 1. 版面：先判栏，再聚块

- 以字符坐标建行；行内按几何间隙决定是否补空格（避免 `8.4` 被拆成 `8 . 4`）。
- 判栏三路并用：**空白带**（窄行 x 覆盖率上的空带）→ **行首双峰**（两栏各自左对齐）→ **中部最低覆盖点**（要求跨越该点的行极少）。中文期刊双栏中缝常只有 4–9pt，只靠空白带会漏判。
- 通栏元素（标题、摘要、跨栏图注）按"跨过切分点"识别，独立成 `heading_span`/`paragraph_span` 块，不塞进任一栏。
- 页内按通栏元素切成横向区域，**续用页级 gutter** 在每个区域内分栏，避免图表把某区域切碎后误判成单栏。

### 2. 结构：三证据定章节

| 证据 | 用法 |
|-|-|
| 编号 | `1` / `2.1` / `III` 给层级，编号深度即层级深度 |
| 字号 | 明显大于正文（≥1.25×）才算视觉标题；分两级 |
| 位置 | 候选标题若与上一块几乎贴齐（gap < 0.6×字号），判为正文行 |

另有两条过滤器：**跨页重复**（同一行文字在多页出现 → 页眉页脚）与 **垃圾标题**（邮箱、DOI、页码 `· 2290 ·`、卷期、纯数字行）。

参考文献一旦识别到 `参考文献/References` 标题，后续所有块归入参考文献章节，不再新建章节。

### 3. 卡片：章节优先 + 句级线索

七个字段：研究问题、数据样本、方法步骤、前提条件、关键数值、局限、贡献。

- 每个字段有偏好章节表（如"方法"先看 Methods/Abstract/Introduction）。
- 在偏好章节内按线索词命中数打分，**按整句取**，不截半句。
- 全都没命中就写 `not_reported`，并附 `scanned_sections` 与"未报告 ≠ 论文没有"的说明。
- 中英文线索词都支持（`本文系统综述了…` / `We study …`；`结果表明…` / `results show …`）。

### 4. 锚点：写下的引文必须回查得到

每条引文锚点写成 `p{页}b{块}#{起}-{止}`，然后**逐字回查**该块原文：

- 命中 → 有效（`valid`）。
- 该块被合并/迁移 → 记 `change_records: anchor_relocated` 后重查。
- 仍失败 → 丢弃该引文，记 `change_records: evidence_dropped`，并在 `anchor_check` 里体现。

所以 `anchor_check.validity_rate` 是可核验的自评，不是自夸。

### 5. 诚实降级

| 情况 | 行为 |
|-|-|
| 扫描件（无文字层） | `status=partial`，说明"不 OCR"，仍写全部产物 |
| 损坏/非 PDF | `status=failed` + `uncertainty`，退出码 1，产物照写 |
| 输入不存在 | `status=failed`，不抛 traceback |
| case.json 无 PDF / 多份 PDF 无 `case_id` | 报错成 `failed` 结果，不瞎挑一份 |
| 题目带 `output_contract` | 逐字段回显，缺失键置 `null` |

## 快速开始

```bash
# 1) 直接喂 PDF
python3 scripts/notes.py --input paper.pdf --out out/

# 2) 喂 case.json（含问题与 output_contract）
python3 scripts/notes.py --input examples/example_case.json --out /tmp/example_out

# 3) 重造示例 PDF（自造文本，不是真实论文）
python3 examples/make_example_paper.py examples/example_paper.pdf
```

产物示例（**示例数据，非平台正式案例结果**）：

```
out/
├── result.json      # 主结果，含 case_id / status / structure / card / knowledge_points / answers / anchor_check
├── notes.md         # 人读笔记
├── index.jsonl      # 可检索块（id/page/kind/section/text/anchor）
└── anchors.json     # 锚点 → 原文位置与校验结果
```

> 提交包里不带 `index.jsonl`、也不带示例 PDF：平台的提交预检只接受 UTF-8 文本资源，
> `.jsonl` 与 `.pdf` 都会被判“格式不匹配”。两者都在运行时生成（`notes.py` 产出 `index.jsonl`，
> `examples/make_example_paper.py` 产出示例 PDF）。

## 示例：自造双栏论文上的表现

示例 PDF 是为验证流程自造的 2 页双栏论文（标题 *Efficient Long-Document Question Answering with Sparse Retrieval*），
由 `examples/make_example_paper.py` 现场生成（`python3 examples/make_example_paper.py examples/example_paper.pdf`），
**不是任何真实论文**，也不冒充平台案例；因为它不是文本文件，不随提交包分发。

| 指标 | 结果 |
|-|-|
| 页面/栏判定 | p1: 2 栏 23 块；p2: 1 栏 7 块 |
| 章节树 | 10 节（Abstract → References） |
| 卡片字段 | 7/7 reported |
| 知识点 | 5 条（缩写 SLR-QA、指标 accuracy、三个数据集） |
| 问题回答 | 6/6，全部 high 置信度 |
| 锚点校验 | 33/33 有效（validity_rate = 1.0） |
| `output_contract` | 10/10 键回显 |

## 边界（明确不做）

- 不做 OCR：扫描件只报告"无文字层"。
- 不解析图表内部数值（图注文字会进结构，但曲线读数不猜）。
- 不重建公式（公式以文本碎片出现，必要时标为不确定）。
- 不做跨文档综合：一次一篇。
- 跨页断句可能不完整：`limits` 里会写明。

## 文件与许可

- `scripts/pdfcore.py`：PDF 对象/流/字体/字符坐标解析（复用并加固自本机既有 PDF 工具）。
- `scripts/layout.py`：版面分析（行、栏、块、块分类）。
- `scripts/notes.py`：结构树、卡片、知识点、问答、锚点校验、产物落盘。
- `examples/`：自造示例与产物（明确标注为示例）。
- 许可：MIT。
