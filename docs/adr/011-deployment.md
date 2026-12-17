# ADR-011：模块化部署与统一契约

- 状态：Accepted（设计决策，非实现完成）
- 日期：2026-12-17
- 来源：USTC-Know V2 Grill Me Q11

## 决策与理由

B：模块化单体+独立计算任务。Lite（API/静态前端/SQLite/预计算知识）、AI Local、AI API、Cluster 可组合。uv/pnpm 锁文件、Pydantic Settings、Compose Profiles、标准模型缓存、systemd/Cron。GPU 依赖可选，真实集群独立验收。

## 约束与取舍

无需求不引入 Kubernetes、Redis、Celery、Airflow、额外向量服务。代码/锁文件/配置/合成测试进 Git，私有语料、索引、模型权重、密钥不进 Git。

## 关联任务

#7 #24 #28 #33；统一实施、验收和变更流程见 [V2 优化共识蓝图](../V2_BLUEPRINT.md)。
