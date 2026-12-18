# USTC-Know V2 优化共识蓝图

**状态：Accepted · 2026-12-17**。产品优先、成熟组件优先、自动化优先、Benchmark 决定选型。根据用户确认的16轮 Grill Me 收口；[ADR 索引](adr/README.md) 为决策细节。本文覆盖此前架构/计划中冲突的目标，不改写历史实测证据。尚未实现的目标不得宣称已完成。

**2026-12-18 主线变更**　[ADR-020](adr/020-v2-main.md) 更新了合并目标与 V1 保留方式。课程验收优先，AI Judgment、模型对照与 Benchmark 工作暂停，保留既有证据。

## 1. 决策总览

| ADR | 决策 | 关联 |
| --- | --- | --- |
| [001](adr/001-product-priority.md) | 产品优先，兼顾课程 | #7 |
| [002](adr/002-retrieval-backends.md) | 独立双后端，共享契约 | #17 #20 #23 #24 #28 |
| [003](adr/003-retrieval-selection.md) | 成熟检索基线，实验驱动选型 | #17 #20 #28 |
| [004](adr/004-evaluation.md) | 自动化优先的标准 IR 评测 | #18 #19 #28 |
| [005](adr/005-ingestion-parsing.md) | 成熟采集与解析框架 | #25 #26 #27 |
| [006](adr/006-integrity.md) | 边界校验与轻量运行时 | #19 #21 #24 #28 |
| [007](adr/007-knowledge-ai.md) | 离线 AI、成熟 NLP、可插拔模型 | #18 #19 #29 |
| [008](adr/008-incremental.md) | 增量处理与不可变发布 | #21 #24 #25 #27 |
| [009](adr/009-frontend.md) | React 与成熟前端生态 | #19 #22 #23 #29 |
| [010](adr/010-product-scope.md) | 搜索驱动的一站式校园信息平台 | #18 #19 #22 #23 #29 |
| [011](adr/011-deployment.md) | 模块化部署与统一契约 | #7 #24 #28 #33 |
| [012](adr/012-quality-gates.md) | 小步交付与自动化门禁 | #7 #17–#29 #33 |
| [013](adr/013-privacy.md) | 分级开放，不代理校内认证 | #19 #23 #25 #27 |
| [014](adr/014-performance.md) | 自适应优化与资源预算 | #17 #19 #20 #28 |
| [015](adr/015-course-delivery.md) | 原双轨交付，已由 ADR-020 取代 | #7 #33 |
| [016](adr/016-roadmap.md) | 契约先行，多工作线并行 | #7 #17–#29 #33 |
| [020](adr/020-v2-main.md) | V2 在 `main` 单主线开发，`v1-final` 保留 V1 | #7 #36 |

## 2. 目标架构

```mermaid
flowchart TD
  I["Scrapy / optional Playwright"] --> P["Tika / native parsers / optional Docling OCR"]
  P --> S["Canonical data + ACL classification + diff"]
  S --> K["Kafka → HDFS"]
  K --> MR["MapReduce statistics"]
  K --> SP["Spark index / Parquet"]
  SP --> HV["Hive analytics"]
  SP --> HB["HBase independent search"]
  S --> SQ["SQLite FTS5 product search"]
  S --> N["Offline NLP / Model Provider / verified evidence"]
  SQ --> R["Snapshot-bound API / MCP"]
  HB --> R
  N --> R
  R --> W["React + Vite + TanStack + PDF.js"]
  R --> A["Optional controlled AI"]
```

SQLite 默认服务产品，HBase 独立真实检索，不用 SQLite 伪造集群结果；两者语料/精确语义/权限一致，相关性排序独立评估。模型调用 CPU/GPU/API 可选，基础功能无外部依赖。提供一键课程验收，保持 Kafka/HDFS/MR/Spark/Hive/HBase 实际运行。课程任务书和验收依据见[交付说明](COURSE_DELIVERY.md)。

## 3. 接口冻结与安全边界

- Snapshot：文档 ID 稳定，正文指纹、来源、时间、权限、解析状态、附件关系明确。变更只产生新候选；激活时以一个完整 Release 指针固定索引/知识/文件/模型配置，失败回滚，进行中请求固定旧版本。数据与索引发布后只读。不得覆盖旧版本。
- REST：FastAPI/Pydantic，统一 /api/...；与快照绑定的响应携带 snapshot_id/backend，分页响应 next_offset；分页排序需固定快照、配置、稳定 tie-break；冲突快照明确错误，禁止静默切换后端。精确筛选/匹配集合独立于语义增强候选；选中文档按精确 ID 有序处理（1–12），不重搜。
- Knowledge：证据引用为原正文 Unicode 半开区间、正文指纹、段号；原件页码仅在有真实映射时提供。AI 输出需验证结构及证据，不支持的事实拒答或标记未知。模型失效回落本地结果。supersedes 与 annual_series 区分。
- Access：逐文档/字段权限而不是仅 source_id；未知默认 deny；公开元数据可以发现、原件认证跳官方；禁止代理登录、秘密写入浏览器/Git/日志。现有私有 corpus 不能直接作为公开 API 数据。受限与未授权个人信息不得外发；API provider 需显式配置、预算与权限检查。
- Preview/crawl：Office 沙箱默认无网、限时限资源、只读输入、独立临时目录，无沙箱则下载。PDF.js TextLayer、混页尺寸、可复制；来源站点约束、robots、SSRF（DNS/重定向/实际连接地址）、TLS、限流、回压；不将网络失败误判删除。
- Web：TanStack Router/Query 管理全筛选 URL、offset、query key（含 backend/snapshot）、AbortSignal、A→B→A，MUI + PDF.js；本地收藏、任意双文档并排、版本对照、信源鲜活度；仅元数据诚实标注。MCP 遵循同权限/上下文。

## 4. Benchmark 与质量门禁

先用成熟实现建立基线，现有 ngram-1 仅作为历史对照。比较原生 FTS5 BM25、中文分词/词典、BM25F、成熟 embedding/RRF/ONNX reranker，按单项贡献选型，不强制引入。固定快照和配置；不同排序后端独立报告。建议协议：60 条分6类（精确、政策、同义、时效、条件、无答案），36 Dev/24 Held-Out（按意图家族分组）；多系统 Top-50 pooling，候选盲标 0–3，独立 LLM 交叉评分、记录来源、模型版本、分歧与覆盖。Gold 仅人工确认，Silver 为自动代理评估；零人工可启动开发，不做固定468行人工门禁。Held-Out 不用于调参，阈值基线后、看留出结果前冻结。

标准库 ir_measures / pytrec_eval 计算 NDCG@10、MRR@10（明确相关阈值）、Recall@50（基于已标注相关集合，报告 Judged@50）、旧版过时率、无答案误置信率；知识 Precision/Recall/F1、引用正确与证据支持、分层误报率及区间；系统 p50/p95/p99、吞吐、内存/索引、冷暖缓存、硬件/并发/重复次数。无答案集独立，不混入常规排名指标。隐私审核过的 query/qrels 才可进 Git。

初始**建议**目标：NDCG@10 相对成熟基线 +10%、MRR@10 ≥0.85、Recall@50 ≥0.95；精确标题/编号零回归、双后端精确契约100%、证据偏移100%；知识分层误报<5% 需足够独立标注支持，不能由 Silver 直接宣称真实准确率。SQLite P95≤50ms、HBase≤200ms、GPU/CPU 重排≤200/500ms、知识≤50ms、详情≤100ms、本地首屏≤1s、Lite 常驻≤512MiB。若基线已接近上限，采用有依据的非劣效/改进阈值；正式阈值在留出评测前冻结。以上均非已实测结果。

PR Gate：变更范围清晰，相关自动化测试、lint/type（已配置项）、CI、diff 检查通过，无已知严重回归/私有数据/密钥；不以无关长期优化阻塞合并。Release Gate：真实完整候选、SQLite/HBase 精确语义一致与独立相关性评估、API/浏览器 E2E、负样本/引用、资源和失败恢复、权限/分发审核及课程证据。自动评测可形成工程代理证据，未人工确认的精度明确标注，不冒充 Gold。

## 5. 实施工作线

以下新编号为优化路线，与历史 V2 Phase01–04 区分（历史已验收证据保留）。

| 优化阶段 | 工作线 | 入口/依赖 | 验收与关联 |
| --- | --- | --- | --- |
| 0 | Core | 16 ADR、PR34 合并 | 蓝图、任务映射、候选未激活 |
| 1 | Core | 冻结数据/访问/接口契约 | 运行时校验瘦身、默认安全预览、权限与依赖管理；#19 #21 #23 #24 #28 |
| 2A | Retrieval | 共享查询/快照契约 | 成熟基线、标准评测、独立排序，#17 #20 #28 |
| 2B | Ingestion | canonical/ACL 契约 | Scrapy/Tika/Docling 迁移、真实站点、#25 #26 #27 |
| 2C | API/Web | 现有检索即可启动 | FastAPI/React 核心闭环，#19 #22 #23 #29 |
| 2D | Intelligence | 证据与权限契约 | NLP/Provider/语义提取、版本关系，#18 #19 |
| 3 | Integration/QA | 各线合格候选 | 增量差异、真实 HBase、浏览器、安全、评测和回滚，#21 #24 #25 #27 #28 |
| 4 | 对外发布 | 真实数据、服务、权限和回滚验收 | 按证据逐项核销 #17–#29，独立于课程提交和开发主线迁移 |

切换合并后，日常 PR 统一以 `main` 为目标，不强推。`rewrite/v2` 留作历史参照。协作者 #33 原任务保留，基于契约分工。达到质量与预算目标后停止替换。课程交付见 #7，截止 2026-12-20。

## 6. 已有证据与未完成边界

PR #34 已 squash 合并至 rewrite/v2（1557ac9），CI 50026161419 success，71 本地测试通过。历史真实单机 Phase03 流水线与 HBase 11组查询集合一致；新本地 recovery candidate d053d76c：8169 文档、74源、2089/2098附件有正文 (99.57%)、944 重点复解析、562 不兼容新正文保留旧版、9无正文。SQLite 构建/校验12.581s，40组固定查询对照24增加16不变；4096证据偏移校验。覆盖率非 OCR 正确率；命中数非相关性；候选真实 HBase 尚未构建，无人工 Gold、公开分发未批准，未切换发布指针。保留原快照/旧索引和 V1，私有数据不进 Git。参见 [历史验收矩阵](V2_ACCEPTANCE.md)、[知识层证据](V2_KNOWLEDGE.md)、[流水线实测](V2_PIPELINE_INTEGRATION.md)。

## 7. 首个实施切片

历史 Phase05 起始分支 v2/phase-05-contracts（优化 Phase0/1）：文档固化 + CLI runtime/release 校验分离，先保留 HBase 行级验证直至只读发布/损坏检测契约明确；后续独立 PR 安全预览、访问分类、API/Web。不要将计划写作已实现。

### Phase 1 first measured change

Knowledge CLI defaults to manifest identity plus complete index metadata comparison,
instead of scanning the entire canonical corpus and index. Existing snapshot-verify,
verify_index, build/release validators remain strict. Knowledge commands support
--verify-deep for the prior full checks. Runtime assumes previously verified immutable
local artifacts; it does not detect arbitrary post-verification mutations or authorize
public serving. The knowledge artifact wrapper digest is still checked; document
evidence and inventory checks unchanged. HBase and release pipeline checks unchanged.

Measured on the same local recovery snapshot d053d76c, knowledge-feed --kind form,
six alternating runs per mode (first pair discarded), subprocess startup/JSON included,
warm cache, five measured repetitions per mode. Identical JSON all runs.
Median runtime 113.70 ms versus deep 1214.13 ms (10.68x speedup for this command).
This is not HTTP P95 nor an end-to-end HBase benchmark. Five new synthetic regression
tests cover identity mismatch, tamper detection in deep mode, and equal runtime/deep
outputs; 76 total local tests pass.

### Phase 1 follow-up: access boundary

See [V2_PUBLICATION.md](V2_PUBLICATION.md). Index-time approved projection is
the implementation approach for ADR-013: default-deny private corpus, explicit
metadata/body approval scoped to an immutable snapshot, separate candidate and
private policy receipt. No automatic public serving or model/file authorization.
This avoids leaking private terms via match counts and ranking. Real approvals,
release authorization and API enforcement remain mandatory follow-up gates.


### Phase 1 follow-up: API and reproducible dependencies

The loopback-only FastAPI/Pydantic operator adapter is implemented in
`src/ustc_know/api/app.py`; it requires explicit backend and snapshot identity on
every data request, returns stable pagination/evidence contracts; the CLI binds loopback only. It
does not implement file serving or public authentication.
See [V2_API.md](V2_API.md). API and parser extras are resolved by committed
`uv.lock`; CI uses `uv sync --locked`. This is a local operator integration
gate, not a public deployment release.


### Phase 1 follow-up: HBase warm-read cache

ADR-014 now has a measured, bounded implementation: per-engine LRU for
digest-verified posting chunks and compressed document rows, separate from
the 512-bucket catalog cache. It does not cache query results or change ranking.
The same 8,169-document HBase 2.6.7 workload showed zero warm REST GETs across
eight representative queries and exact paginated ID-set parity with SQLite.
See V2_HBASE_PERFORMANCE.md for per-query latencies, the one small regression,
cache bounds and write-once assumptions.

### Phase 2A kickoff: standard IR benchmark

ADR-004 now has a reproducible TREC/ir_measures harness and private Silver v13
baseline: 60 queries (36 Dev / 24 Held-Out; six families), 271 qrel entries
(grades 1/2/3: 10/84/177), and ten separate no-answer negatives. Labels use
title aliases, curated body-policy evidence, valid publication dates and the
retrieval dedupe key; generic body substring labels were removed. SQLite and
live standalone HBase 2.6.7 were evaluated on the same snapshot. Complete
paginated candidate-ID sets matched for all 60 queries (2,990 document
appearances); the Top-20 multi-system blind pool contains 602 candidates.
SQLite/HBase Dev/Held-Out nDCG@10 is 0.926/0.923 vs 0.919/0.942; no-answer
nonempty is 0/10 for both. Judged@50 is 49.2% / 47.1%, so these remain
diagnostic Silver metrics, not Gold or release gates. Oral-synonym Held-Out
is the weakest ranking slice. Gold annotation remains outstanding; see
V2_IR_EVALUATION.md.
