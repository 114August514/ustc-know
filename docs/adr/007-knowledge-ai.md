# ADR-007：离线 AI、成熟 NLP、可插拔模型

- 状态：Accepted（设计决策，非实现完成）
- 日期：2026-12-17
- 来源：USTC-Know V2 Grill Me Q7

## 决策与理由

B：确定性文件关系/偏移校验，成熟 NLP 日期实体识别，离线结构化 LLM 做复杂语义、表单、期限、材料与关系。Pydantic/JSON Schema 验证；本地 CPU/GPU 或主动配置外部 API（优先成熟 SDK 如 LiteLLM）；无模型回落本地提取。关系区分 supersedes/revision_of/annual_series/related_to；仅有依据才标记替代。

## 约束与取舍

不能把同主题年度通知等同政策替代；不得因 JSON 合法认定事实正确。受限或未授权数据不发送外部 API。版本、prompt、schema、正文指纹绑定缓存。

## 关联任务

#18 #19 #29；统一实施、验收和变更流程见 [V2 优化共识蓝图](../V2_BLUEPRINT.md)。
