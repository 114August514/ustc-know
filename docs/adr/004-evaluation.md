# ADR-004：自动化优先的标准 IR 评测

- 状态：Accepted（TREC/ir_measures 框架与 Silver 基线已实现；Gold 验收未完成）
- 日期：2026-12-17
- 来源：USTC-Know V2 Grill Me Q4

## 决策与理由

B+：TREC/BEIR 风格 60 条查询（六类各10），36 Dev / 24 Held-Out，按意图家族分组；多系统 Top-50 pooling 去重盲标 0–3。优先 ir_measures；独立模型可交叉预标注；Silver 自动标签、Gold 仅人工确认，人工不阻塞开发。记录模型、prompt、快照、标签来源与争议；无答案单列。

## 约束与取舍

不再强制 468 行 CSV 放行；不能以 Silver 宣称人工真值准确率。Recall@50 是基于已判断集合的估计，报告 Judged@50。正式发布证据区分代理评估和人工证据；未确认的准确率目标保持未验证。

## 关联任务

#18 #19 #28；统一实施、验收和变更流程见 [V2 优化共识蓝图](../V2_BLUEPRINT.md)。

## 当前实现状态（2026-12-17）

- 已实现 TREC qrels/run 读写、ir_measures 指标、Dev/Held-Out 校验、
  no-answer 单列、Top-5 stale rate、Judged@50、跨 split qrel 隔离、
  完整分页候选 ID parity 和多系统 Top-20 盲池。
- 当前本地私有 Silver v13 有60条查询（36/24，六类各10）和271条 qrels：
  grade 1/2/3 分别为10/84/177。标签采用标题别名、少量可审计正文政策
  证据、有效发布日期与检索去重键；restricted/excluded 文档不参与。
- SQLite 与真实本地 HBase 2.6.7 同快照基线见
  [V2_IR_EVALUATION.md](../V2_IR_EVALUATION.md)。两后端完整分页候选 ID
  集60/60一致（2,990条跨查询文档出现）；Top-20盲池602条。
- SQLite/HBase Dev/Held-Out nDCG@10 分别为0.926/0.923、0.919/0.942；
  no-answer nonempty 均为0/10。Judged@50 为49.2%/47.1%，仍有大量
  unjudged 候选，因此 Recall/NDCG 仅作 Silver 诊断，不能作为发布门禁。
- 真实语料 query/qrels/run/pool 均留在 ignored data/ir-eval，不提交 Git。
  Gold pooling 的人工复核与最终标注仍未完成。
