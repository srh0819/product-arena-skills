# 阅读笔记：Efficient Long-Document Question Answering with Sparse Retrieval

- case_id：`example-longdoc-qa`
- 作者：A. Researcher, B. Scientist, C. Engineer - Institute of Information Systems
- 页数：2 ｜ 语言：en ｜ 解析引擎：paper-notes 0.1.0

## 论文卡片（统一字段，可并排比较）

| 字段 | 内容 | 锚点 | 置信 |
|---|---|---|---|
| 研究问题/目标 | We study sparse lexical retrieval combined with a light reranker for long-document question answering. | p1b4#81-183（p1） | high |
| 数据/样本/材料 | We collect n = 1,200 questions from domain experts, each with a gold answer span and a supporting page. | p1b15#68-171（p1） | high |
| 方法与关键步骤 | We use a BM25 index per section and retrieve the top two hundred passages. | p1b11#111-185（p1） | high |
| 结论成立的前提条件 | The reranker requires a dependency parse for each candidate sentence. | p1b12#0-69（p1） | high |
| 主要发现与关键数值 | SLR-QA achieves 78.4% answer accuracy, 2.1 points above the dense baseline of 76.3%, and the difference is significant (p < 0.01). | p1b18#0-130（p1） | high |
| 局限与未报告项 | We did not test multilingual or scanned documents, which remains future work. | p1b23#254-331（p1） | high |
| 贡献清单 | We propose SLR-QA, a two-stage pipeline that retrieves with BM25 inside section boundaries and reranks the top twenty passages with a small cross-encoder. | p1b7#0-154（p1） | high |

## 章节结构（与论文自身顺序一致，不套通用模板）

- **Abstract**（p1，锚点 `p1b3`，正文 1 块）
  承接：Real-world question answering over long documents is limited by context budgets.
- **1 Introduction**（p1，锚点 `p1b5`，正文 2 块）
  承接：Long documents routinely exceed the context window of current language models, so question answering systems must decide which passages to read.
- **2 Related Work**（p1，锚点 `p1b8`，正文 1 块）
  承接：Dense passage retrieval improves recall over BM25 on short passages, but its cost grows linearly with document length.
- **3 Method**（p1，锚点 `p1b10`，正文 3 块）
  承接：We segment each document at section boundaries using the heading hierarchy recovered from the document layout.
- **4 Experiments**（p1，锚点 `p1b14`，正文 2 块）
  承接：We evaluate on three datasets: NQ-Long, HotpotQA-Long and ReportQA.
- **5 Results**（p1，锚点 `p1b17`，正文 2 块）
  承接：SLR-QA achieves 78.4% answer accuracy, 2.1 points above the dense baseline of 76.3%, and the difference is significant (p < 0.01).
- **6 Discussion**（p1，锚点 `p1b20`，正文 1 块）
  承接：The gains come mostly from segmentation: when sections are recovered correctly, BM25 finds the gold passage within the first twenty candidates 91% of the time.
- **7 Limitations**（p1，锚点 `p1b22`，正文 1 块）
  承接：SLR-QA requires an English dependency parser, and we only evaluated on English documents.
- **8 Conclusion**（p2，锚点 `p2b1`，正文 1 块）
  承接：Sparse retrieval inside section boundaries is a cheap and effective alternative to dense retrieval for long-document question answering.
- **References**（p2，锚点 `p2b3`，正文 4 块）
  承接：Dense retrieval for open-domain QA.

## 知识点（可检索条目）

| id | 类型 | 术语 | 定义/值 | 锚点 |
|---|---|---|---|---|
| kp01 | acronym | SLR-QA | Sparse Lexical Retrieval for Question Answering | p1b4（p1） |
| kp02 | metric | ACCURACY | 78.4% answer accuracy | p1b4（p1） |
| kp03 | dataset | NQ-Long | 论文使用的数据集/语料：NQ-Long | p1b4（p1） |
| kp04 | dataset | HotpotQA-Long | 论文使用的数据集/语料：HotpotQA-Long | p1b4（p1） |
| kp05 | dataset | ReportQA | 论文使用的数据集/语料：ReportQA | p1b4（p1） |

## 问题与证据

- **这篇论文的研究问题是什么？**  
  答：We study sparse lexical retrieval combined with a light reranker for long-document question answering.  
  证据：p1b4#81-183（p1） ｜ 置信：high
- **用了哪些数据集和样本规模？**  
  答：We collect n = 1,200 questions from domain experts, each with a gold answer span and a supporting page.  
  证据：p1b15#68-171（p1） ｜ 置信：high
- **方法的核心步骤是什么？**  
  答：We use a BM25 index per section and retrieve the top two hundred passages.  
  证据：p1b11#111-185（p1） ｜ 置信：high
- **主要结果的关键数值是多少？**  
  答：SLR-QA achieves 78.4% answer accuracy, 2.1 points above the dense baseline of 76.3%, and the difference is significant (p < 0.01).  
  证据：p1b18#0-130（p1） ｜ 置信：high
- **结论在什么前提下成立？**  
  答：The reranker requires a dependency parse for each candidate sentence.  
  证据：p1b12#0-69（p1） ｜ 置信：high
- **作者自己报告的局限有哪些？**  
  答：We did not test multilingual or scanned documents, which remains future work.  
  证据：p1b23#254-331（p1） ｜ 置信：high

## 局限与不确定性

- 无（未发现页面级解析失败）

## 锚点格式与自查

- 锚点：`p{页}b{页内块号}#{块内字符起-止}`，例如 `p3b7#0-186`；引文均为原文逐字子串。
- 自查：共 33 条引文，有效 33、迁移 0、丢弃 0，有效率 1.0。

> 本文件由 `paper-notes` 规则引擎生成；凡标 `not_reported` 的字段表示按规则未检索到，不代表论文没有该内容，需人工复核。
