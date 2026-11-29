---
name: reading-notes
description: 把一篇学术论文 PDF 读成可复核的结构化笔记：先按版面把页面切成栏与块，再识别章节树、抽取七项研究要素卡片、梳理术语与知识点、回答针对本文的问题；每条结论都带"页码+块号+字符区间"锚点，锚点会被逐字校验，校验不过就迁移或丢弃，绝不把读不到的内容写成事实。适合需要"文献总结与结构化笔记"的场景。
version: 0.1.0
license: MIT
---

# reading-notes

把论文 PDF 变成**可复核**的结构化笔记：结构树 + 要素卡片 + 知识点 + 带锚点的问答。

## 何时使用

- 需要把一篇论文/综述总结成结构化笔记，且**每条结论都能回到原文位置**（页码 + 块 + 字符区间）。
- 需要"研究问题 / 数据样本 / 方法步骤 / 前提条件 / 关键数值 / 局限 / 贡献"这类固定字段的速览卡片。
- 需要就本文回答若干问题（中英文都可），并要求答案有出处，不确定时明确说"论文未报告"。
- 输入是**有文字层的 PDF**。扫描件（图片 PDF）不做 OCR：会返回 `status=partial` 并说明原因。

## 输入

两种输入都可以：

1. **PDF 路径**：直接解析这一篇。
2. **case.json**：从 JSON 里找 PDF 与 `case_id`（递归扫描 `pdf/file/path/input/document/material/source/paper/attachment` 等键；同目录下有多份 PDF 时只认名字含 `case_id` 的那份，否则报错而不是瞎猜）。若 JSON 里带 `output_contract`，输出的 `result.json` 会**逐字段回显**该契约（缺失字段置 `null`），保证下游字段名对得上。

## 调用

```bash
python3 scripts/notes.py --input paper.pdf --out out/ [--case-id ID] [--questions q.json|q.txt] [--task-md task.md]
```

- `--input`：PDF 或 case.json。
- `--out`：输出目录（不存在会创建）。
- `--case-id`：覆盖/补齐 `case_id`。
- `--questions`：问题列表，JSON 数组或每行一问（UTF-8，容忍 BOM）。
- `--task-md`：题面文本，用于把题面里"要求回答的问题"也纳入回答范围。
- `--quiet`：不打印过程。

退出码：`success`/`partial` → 0，`failed` → 1。**三种情况都会写 `result.json`**，失败也是可检查的结果，不是静默崩溃。

## 输出契约

产物（`--out` 下）：

| 文件 | 内容 |
|-|-|
| `result.json` | 主结果：`case_id`、`status`、`skill`、`input`、`paper`、`structure`、`card`、`knowledge_points`、`answers`、`uncertainty`、`limits`、`change_records`、`anchor_check`、`artifacts`、`summary`、`elapsed_s` |
| `notes.md` | 人读版笔记：结构树 + 卡片（带锚点）+ 知识点 + 问答 |
| `index.jsonl` | 一行一个可检索块（`id`、`page`、`kind`、`section`、`text`、`anchor`），便于二次检索/RAG |
| `anchors.json` | 锚点 → 原文位置的映射与校验结果 |

`status` 取值：`success`（章节 ≥3 且卡片报告字段 ≥3）、`partial`（有产出但要素不足，或无文字层）、`failed`（输入不存在/不是 PDF/无法定位）。

## 方法（为什么这样做）

1. **版面优先，不靠正则猜行**：用 PDF 的字符级坐标把每页切成"行 → 栏 → 块"。双栏、三栏、通栏标题/摘要、页眉页脚都先由几何判定；栏切分先找空白带，找不到再按行首双峰，最后按"中部覆盖率最低点 + 跨越行必须很少"兜底——中文期刊的双栏中缝常常只有几磅宽，只靠空白带会漏。
2. **章节靠"编号 + 字号 + 贴行"三证据**：`1.2.3` 这类编号给层级；字号明显大于正文才算视觉标题；候选标题若与上一行几乎贴齐则判为正文（防止正文行误升标题）；同一行文字跨多页重复出现则判为页眉页脚丢弃。
3. **要素卡片靠"章节优先 + 线索词 + 句级选取"**：每个字段先在偏好章节里找（如方法先看 Methods），再按线索词命中数打分，取整句而不是截断的半句；找不到就明确写 `not_reported`，并说明"未报告 ≠ 论文没有"。
4. **锚点即承诺**：每条引文写成 `p{页}b{块}#{起}-{止}`，然后**逐字回查**原文块。校验失败先尝试迁移到同文其他块，仍失败就丢弃并记录 `change_records`，绝不留下指不到原文的引文。

## 证据与边界

- 每个 `card` 字段与 `answers` 条目都带 `evidence[].anchor`，格式 `p{page}b{block}#{start}-{end}`，块内字符偏移从 0 开始。
- `anchor_check` 给出总条数、有效条数、迁移条数、丢弃条数与有效率；**有效率不是 1.0 时说明有引文被降级**，`change_records` 里有原因。
- `uncertainty[]` 逐项写不确定点（文件、文字层、章节、字段、问题），带 `scope` 与 `reason`。
- `limits[]` 写本次方法的硬边界：扫描件不 OCR、图表内容不解析、公式不重建、跨页断句可能不完整。
- 不做的事：不猜论文没写的数据、不把图表数值读成正文结论、不生成"看起来像"的引用。

## 依赖与资源

- 纯 **Python 标准库**（`zlib`/`re`/`statistics`/`json` 等），无第三方依赖，无需联网。
- 解析器自带宽度：支持未加密 PDF、FlateDecode 内容流、常见字体编码；对象流/加密 PDF 会自动降级并写进 `uncertainty`。
- 资源约束内（≤50 个文本文件、单文件 ≤500KB、总 ≤2MB，无符号链接）。

## 目录

```
reading-notes/
├── SKILL.md                  # 本文件
├── README.md                 # 方法说明 + 最小示例
├── SUBMISSION.md              # 与赛题交付要求的对应关系
├── GITHUB_URL.txt            # 作品公开链接（第一行）
├── scripts/
│   ├── notes.py              # 主流程：结构树 + 卡片 + 知识点 + 问答 + 锚点校验
│   ├── layout.py             # 版面：行/栏/块切分与分类
│   └── pdfcore.py            # PDF 解析：对象、流、字体、字符坐标
├── examples/
│   ├── make_example_paper.py # 生成"自造示例论文"PDF（不是真实论文；PDF 不进包，运行时生成）
│   ├── example_case.json     # 示例 case.json（6 个中文问题 + output_contract）
│   └── example_out_case/     # 示例产物（**示例，不是正式案例结果**）
└── environment/
    └── resources.yaml        # 运行时资源声明
```

## 最小示例

```bash
python3 examples/make_example_paper.py examples/example_paper.pdf   # 先生成示例 PDF
python3 scripts/notes.py --input examples/example_case.json --out /tmp/example_out
```

输出摘要（示例数据，**非**平台正式案例结果）：

```json
{"case_id": "example-longdoc-qa", "status": "success",
 "structure": {"sections": 10},
 "card": {"research_question": {"status": "reported"}, "method": {"status": "reported"}},
 "anchor_check": {"total": 33, "valid": 33, "validity_rate": 1.0},
 "answers": 6}
```

## 自查清单

- [ ] `result.json` 存在且 `status` 诚实（读不出就是 `partial`/`failed`，不伪装 `success`）。
- [ ] `case.output_contract` 存在时，`result.json` 里能找到其中每个键。
- [ ] 抽查 3 条 `evidence[].anchor`，能在 `index.jsonl` 的对应块里逐字找到引文。
- [ ] `uncertainty`/`limits` 写清本次具体缺什么，而不是套话。
- [ ] 扫描件、损坏文件、路径不存在三种输入分别跑一次，确认都能给出可检查的产物。
