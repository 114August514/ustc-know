# ADR-009：React 与成熟前端生态

- 状态：Accepted（设计决策，非实现完成）
- 日期：2026-12-17
- 来源：USTC-Know V2 Grill Me Q9

> V1 保留方式已由 [ADR-020](020-v2-main.md) 更新为版本标签。本文的技术栈和阅读要求继续适用。

## 决策与理由

B：React/TypeScript/Vite、Material UI、TanStack Router/Query、PDF.js、OpenAPI 生成客户端、FastAPI/Pydantic；静态前端部署。复用 V1 视觉、PDF 阅读经验，不兼容旧 API；URL 全筛选、offset、请求取消、A→B→A 防竞态、文档 ID 精确选择。

## 约束与取舍

不引入 Next.js 服务端职责重叠；V1 保底，先搜索阅读核心闭环，再高级工作区。

## 2026-12-18 设计澄清

复用 V1 的品牌、搜索优先、原文核对和阅读经验。具体版式与交互由学生任务、对应成熟产品的实际设计和 Material Design 3 共同指导。允许改进旧版布局和信息层级，按[设计契约](../../web/design-contract.md)用实际截图与任务验证。技术栈与数据边界不变。

## 关联任务

#19 #22 #23 #29；统一实施、验收和变更流程见 [V2 优化共识蓝图](../V2_BLUEPRINT.md)。
