# ADR-016：契约先行，多工作线并行

- 状态：Accepted（设计决策，非实现完成）
- 日期：2026-12-17
- 来源：USTC-Know V2 Grill Me Q16

> 下文中的合并目标和切换时点已由 [ADR-020](020-v2-main.md) 取代。保留工作线规划，生产发布另行验收。

## 决策与理由

B：Phase 0 蓝图和 PR34，Phase 1 权限/安全/完整性/接口边界，Phase 2A Retrieval/2B Ingestion/2C API-Web/2D Intelligence 并行，Phase 3 集成验收，Phase 4 正式发布。Core、Retrieval、Ingestion、Web、Intelligence、QA/Delivery 分工；小 PR squash 到 rewrite/v2。

## 约束与取舍

满足预算/质量即停止替换，无显著收益不引入；未完成 release gate 不切 main；只关闭具备证据的 issue。

## 关联任务

#7 #17–#29 #33；统一实施、验收和变更流程见 [V2 优化共识蓝图](../V2_BLUEPRINT.md)。
