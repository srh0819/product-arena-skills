# Product Arena 技能作品集

玻尔 Playground「Product Arena」系列赛题的 Skill 作品。每个子目录是一份自包含的 Skill：装上即用，无需联网、无需第三方库。

评测方把子目录整体装到 `/skills/weekly-skill`，按题面契约（输入 `/input/case.json`，产物写 `/app/output`）运行即可。

## 作品

| 目录 | Skill name | 一句话 |
|---|---|---|
| [pdf-paper-reader/](pdf-paper-reader/) | `pdf-paper-reader` | 把科研 PDF 解析成可核验的结构化结果：正文 + 阅读顺序 + 页码/块 bbox 证据，双栏串行可纠、扫描件如实报失败 |

## 目录约定

- 每个子目录根部都有 `GITHUB_URL.txt`，第一行是本作品的公开地址（可直接写进平台提交目录）。
- 每个子目录都是独立可提交单元：`SKILL.md`（frontmatter 含 `name` / `description`）+ `scripts/` + `examples/` + `README.md`。

## 环境

- Python 3.8+，仅标准库（`pdf-paper-reader` 用自写的 PDF 解析器，不依赖 PyMuPDF/pdfplumber）。
- 单文件最大 500 KB、总大小 < 2 MB，符合平台资源限制。

## 联系

作者：srh0819 <2026110067@buct.edu.cn>
- [`reading-notes`](https://github.com/srh0819/product-arena-skills/tree/main/reading-notes) — 阅读10｜文献总结与结构化笔记：论文 PDF → 可复核的结构化笔记（章节树、七要素卡片、知识点、带锚点问答；纯 Python 标准库）
