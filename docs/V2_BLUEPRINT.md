# 科大知道 V2 的系统边界

学生可以从一条通知追到原文、相关表格和修订版，也可以只勾选几份材料对照。产品取舍见 [ADR-010](adr/010-product-scope.md)，各技术决策见 [ADR 索引](adr/README.md)。[Issues](https://github.com/114August514/ustc-know/issues) 记录正在推进的任务。

## 一次构建与一次查询

```mermaid
flowchart TD
    A["采集与解析"] --> B["不可变文档快照"]
    B --> C["SQLite 全文索引"]
    B --> D["Kafka → HDFS"]
    D --> E["Spark 倒排索引"]
    D --> F["MapReduce / Spark / Hive 交叉统计"]
    E --> G["HBase 独立检索"]
    B --> K["文档关系与证据"]
    C --> R["按版本选定一个检索后端"]
    G --> R
    R --> Q["检索与阅读服务"]
    K --> Q
    Q --> W["网页与原文回查"]
```

图示描述工件之间的关系。真实材料进入服务前先按[发布规则](V2_PUBLICATION.md)生成获批投影，再对该投影独立构建。课程网页使用固定虚构快照，集群验证单独运行。两套检索后端可相互核对，查询期间不自动切换。

| 交界处 | 必须守住的行为 | 实现依据与复核 |
| --- | --- | --- |
| 来源 → 快照 | 保留来源、解析状态、权限和附件关系。不能把下载失败当成删除，不能把部分正文说成全文 | [采集与解析](V2_KNOWLEDGE.md) · [增量更新](adr/008-incremental.md) |
| 快照 → 索引 | 各阶段认同一份输入。失败批次不能覆盖旧工件，单表写入成功也不能激活全链路 | [流水线](V2_PIPELINE.md) · [单机实测](V2_PIPELINE_INTEGRATION.md) · [HBase 证据](V2_HBASE_PERFORMANCE.md) |
| 索引 → 结果 | 先核对文档身份和完整匹配集合，再比较排名。两端词项分数可以不同 | [检索语义](V2_RETRIEVAL.md) · [相关性评测](V2_IR_EVALUATION.md) |
| 结果 → 阅读 | 用同一版本中的文档标识回查，保留勾选顺序。没有正文时不提供问答。引文能定位仍需核对解释 | [服务边界](V2_API.md) · [界面验收](../web/acceptance.md) · [演示问答](adr/019-demo-reading.md) |

## 验收分界

- 变更合并、课程提交和真实语料发布分别验收，见 [ADR-020](adr/020-v2-main.md) 和[课程演示](COURSE_DELIVERY.md)。检索回归尤其要覆盖长倒排表、组合筛选、稳定分页、旧版与附件，阅读回归覆盖切换文档时的迟到回答、权限拒绝和失效引用。
- [离线判断](AI_JUDGMENT_PIPELINE.md)只处理独立授权的评测输入，生产查询不依赖它。人工真值、自动诊断与未判数据的区别见 [ADR-017](adr/017-ai-judgment-pipeline.md)。实验结果和局限保存在[试点报告](phase2/README.md)。
- 如需追溯早期目标和问题编号，可复查 [#81 时的验收矩阵](https://github.com/114August514/ustc-know/blob/7f3b1ade7959a666b2a9f60538753b087f8d6076/docs/V2_ACCEPTANCE.md)与[原始候选指标](https://github.com/114August514/ustc-know/blob/7f3b1ade7959a666b2a9f60538753b087f8d6076/docs/V2_BLUEPRINT.md)。这些材料记录当时的假设，实际结果以上述专项报告为准。
