# 提交说明（提交文件 SUBMISSION.md；阅读10｜文献总结与结构化笔记）

本目录是本次提交的作品：一个名为 `reading-notes` 的 Skill，用于把论文 PDF 读成**可复核**的结构化笔记。

## 一、与题面交付要求的对应

题面要求"可复用的 Skill + 运行脚本/资源 + 使用与方法说明 + 最小调用示例"，逐项对应：

| 题面要求 | 本提交中的位置 |
|-|-|
| Skill 本体（带合法 `name`/`description` frontmatter） | `SKILL.md` |
| 运行脚本与资源 | `scripts/notes.py`、`scripts/layout.py`、`scripts/pdfcore.py` |
| 使用与方法说明 | `README.md`（流程、三证据定章节、锚点回查、降级策略、边界） |
| 最小调用示例（示例需标明为示例） | `examples/example_case.json` + `examples/make_example_paper.py`（生成自造示例 PDF，非真实论文）+ `examples/example_out_case/`（示例产物，非正式案例结果） |
| 运行状态与边界说明 | `README.md` 的"诚实降级"与"边界"，以及产物里的 `status`/`uncertainty`/`limits`/`change_records` |
| GitHub 公开链接 | `GITHUB_URL.txt` 第一行；仓库 `https://github.com/srh0819/product-arena-skills`，本题作品在 `reading-notes/` 目录 |

## 二、运行时契约遵循（task.md 第 74–85 行）

- 入口：`/app/submission/SKILL.md`（即本目录的 `SKILL.md`）；评测方安装到 `/skills/weekly-skill` 后由官方 Harness 调用。
- 输入：`/input/case.json` 与 `task.md`；本 Skill 用 `--input` 读 case.json 并**真实打开其中的 PDF**，不依据文件名或领域标签假设内容。
- 产物：写 `--out` 指定目录（评测时即 `/app/output`），`result.json` 含 `case_id` 与 `output_contract` 的全部字段；缺失字段置 `null` 而不是省略。
- 不在提交里放预制答案或正式测试输出：`examples/` 全部是自造示例，并在 README/SKILL.md 中明确标注"示例，非平台正式案例结果"。
- 预算：每个 case 只跑一次 `notes.py`（单进程、秒级），不需要模型请求；纯标准库，无网络。
- 资源约束：≤50 个 UTF-8 文本文件、单文件 ≤500KB、总 ≤2MB、无符号链接（见下节清单）。
- 诚实性：读不到就说读不到——`status` 三态、`uncertainty[]` 逐项、`limits[]` 写硬边界、`change_records[]` 记锚点迁移/丢弃，不编造数据与引用。

## 三、产物字段（`result.json`）

| 字段 | 含义 |
|-|-|
| `case_id` | 本次 case 标识（来自 case.json 或 `--case-id`） |
| `status` | `success` / `partial` / `failed` |
| `input` | 输入路径、sha256、字节数 |
| `paper` | 页数、字符数、语言、是否有文字层、标题、作者、年份 |
| `structure` | 章节树（`id`、`title`、`kind`、`level`、`anchor`、`page`、`blocks`、`char_count`） |
| `card` | 七要素卡片（`status`、`value`、`evidence[]`、`confidence`、`rule`） |
| `knowledge_points` | 缩写/指标值/方法名/数据集（带锚点与原文） |
| `answers` | 针对问题列表的回答（带 `evidence`、`confidence`、`answered_by`） |
| `uncertainty` | 不确定项清单（`scope` + `reason`） |
| `limits` | 方法硬边界 |
| `change_records` | 锚点迁移/证据丢弃记录 |
| `anchor_check` | 锚点校验统计（`total`/`valid`/`relocated`/`dropped`/`validity_rate`） |
| `artifacts` | 本次产出的文件清单 |
| `summary` | 一句话摘要 |

## 四、文件清单（提交时）

```
SKILL.md
README.md
SUBMISSION.md
GITHUB_URL.txt
scripts/notes.py
scripts/layout.py
scripts/pdfcore.py
examples/make_example_paper.py
examples/example_case.json
examples/example_out_case/result.json
examples/example_out_case/notes.md
examples/example_out_case/anchors.json
environment/resources.yaml
```

## 五、不做的事（避免误解）

- 没有把"平台固定案例"的答案写进作品：所有示例都是自造文本。
- 没有声明任何基准分数：本作品不产生 benchmark 数字，`examples` 里的表格是自造样例上的自测指标。
- 提交包内不含 `.jsonl`、`.pdf` 等非文本资源：平台提交预检只接受 UTF-8 文本资源，`index.jsonl` 由 `notes.py` 运行时生成，示例 PDF 由 `examples/make_example_paper.py` 现场生成。
- 没有引入网络依赖或第三方包，避免评测环境装包失败导致"跑不起来"。
