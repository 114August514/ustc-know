# ADR-004：自动化优先的标准 IR 评测

- 状态：Accepted（设计决策，非实现完成）
- 日期：2026-12-17
- 来源：USTC-Know V2 Grill Me Q4

## 决策与理由

B+：TREC/BEIR 风格 60 条查询（六类各10），36 Dev / 24 Held-Out，按意图家族分组；多系统 Top-50 pooling 去重盲标 0–3。优先 ir_measures；独立模型可交叉预标注；Silver 自动标签、Gold 仅人工确认，人工不阻塞开发。记录模型、prompt、快照、标签来源与争议；无答案单列。

## 约束与取舍

不再强制 468 行 CSV 放行；不能以 Silver 宣称人工真值准确率。Recall@50 是基于已判断集合的估计，报告 Judged@50。正式发布证据区分代理评估和人工证据；未确认的准确率目标保持未验证。

## 关联任务

#18 #19 #28；统一实施、验收和变更流程见 [V2 优化共识蓝图](../V2_BLUEPRINT.md)。

## 初始实现状态（2026-12-17）

- 已实现 TREC qrels/run 读写、ir_measures 指标、Dev/Held-Out 校验、
  no-answer 单列、Top-5 stale rate、Judged@50、跨 split qrel 隔离和
  多系统 Top-20 候选池（盲表 + 系统/rank 审计）。
- 本地私有数据生成了 60 条 Silver 查询（36/24，六类各10）及747条
  规则来源可追溯的 Silver qrels；没有生成 Gold，也没有把真实语料评测
  数据提交 Git。
- SQLite 与真实本地 HBase 2.6.7 同快照基线见
  [V2_IR_EVALUATION.md](../V2_IR_EVALUATION.md)。全60条查询的完整分页
  候选 ID 集 60/60 一致（2,751 条跨查询文档出现）；Judged@50 约
  46%–47%，因此当前 Recall/NDCG 只能作为 Silver 诊断，不能作为发布
  准确率门禁。Gold pooling/人工复核仍未完成。
