# ADR-012：小步交付与自动化门禁

- 状态：Accepted（设计决策，非实现完成）
- 日期：2026-12-17
- 来源：USTC-Know V2 Grill Me Q12

## 决策与理由

B：PR 合并门禁与 Release Gate 分离；复用 pytest/Hypothesis、Vitest/Playwright、Schemathesis、Locust、ir_measures、Ruff/Pyright/ESLint 等按需。合并需相关测试/静态检查/安全/变更范围合格；发布需真实候选、双后端、端到端、性能、隐私回滚、独立评测和交付证据。

## 约束与取舍

不以全部疑难文件或100%行覆盖阻塞集成。关键行为100%覆盖、关键分支90%、行80%是目标，非已达到。无严重风险才能发布。

## 关联任务

#7 #17–#29 #33；统一实施、验收和变更流程见 [V2 优化共识蓝图](../V2_BLUEPRINT.md)。
