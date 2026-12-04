# USTC Know · 中科大校内信息检索与文档解读

大数据期末综合大作业：面向中科大 26 个校内官网的分布式多格式抓取、离线索引、秘塔式信息结论与单文件辅助解读系统。

- 产品与交互升级规划：[PRODUCT_PLAN.md](PRODUCT_PLAN.md)
- 里程碑与推进计划：[PLAN.md](PLAN.md)
- 前端设计规范：[web/DESIGN.md](web/DESIGN.md)
- 离线验证、索引重建及 Windows/WSL 说明：[docs/VALIDATION.md](docs/VALIDATION.md)

## 端到端架构

```mermaid
flowchart LR
    C[Python 爬虫 + 多格式解析器<br/>HTML / PDF / DOCX / XLSX / PPTX] -->|标准化 JSONL| K[Kafka 4.2.2 KRaft<br/>topic: ustc.docs.raw]
    C -->|离线导出| E[离线 SQLite FTS5 索引导出器<br/>ustc_full_index.sqlite + 摘要 JSON]
    K -->|消费者落盘| H[(HDFS 3.4.3<br/>/ustc/raw)]
    H -->|Hadoop Streaming| MR[MapReduce 语料统计与去重校验]
    H -->|PySpark 3.5.10| SP[Spark 分词 & BM25 倒排构建]
    SP -->|Parquet 数仓| DW[(HDFS /ustc/warehouse/ustc_docs)]
    DW --> HV[Hive 4.2.0 多维分析 SQL]
    SP -->|REST 批量写入| HB[(HBase 2.6.7 + ZK 3.9.7<br/>ustc_docs / ustc_inverted_index / ustc_meta)]
    HB --> API[FastAPI 搜索引擎 + Web UI :18000]
```

## 队友快速启动（免 HBase 离线联调）

前后端日常联调无需安装 JVM 或启动 Hadoop/HBase 集群，直接基于离线 SQLite FTS5 索引即可启动完整 Web 与 CLI 功能：

1. **放置离线数据包**（从项目共享云盘下载后放入对应路径）：
   - 必需：`data/exports/ustc_full_index.sqlite`（全文与元信息索引）
   - 可选：`data/corpus/expanded_20261124.jsonl`（全量语料原始记录，用于重新导出或分析）
   - 可选：`data/files/`（本地缓存的 PDF / Word / Excel 原件，用于阅读器直接预览与下载）

2. **初始化 Python 环境与后端测试**（要求 Python 3.11 / 3.12 兼容 PySpark 3.5）：

```bash
uv venv --python 3.12
uv pip install --default-index https://mirrors.ustc.edu.cn/pypi/simple -e ".[dev]"
uv run --no-sync pytest -v
```

3. **构建前端并发起本地服务（端口 `18000`）**：

```bash
cd web && bun install && bun run check && cd ..
# 如需启用词元计划 AI 梳理，启动前设置：export USTC_LLM_API_KEY="..."
uv run --no-sync uvicorn ustc_search.api:app --host 127.0.0.1 --port 18000
```

打开浏览器访问 `http://127.0.0.1:18000/` 即可；开发前端时可在 `web/` 下运行 `bun run dev` 并代理至 `18000`。

## 完整大数据集群流水线

1. 下载并配置自包含本地大数据运行时（从科大 Apache 镜像源拉取；ZooKeeper / Hadoop / HBase / Spark / Kafka 使用 Java 17，Hive 4.2.0 使用 Java 21 与 Derby `AutoloadedDriver`）：

```bash
./scripts/bootstrap_runtime.sh
```

2. 运行端到端冒烟流水线（单脚本内按序启停服务，完成后自动停服释放内存；设 `KEEP_STACK_UP=1` 可保留服务运行）：

```bash
./scripts/smoke_pipeline.sh
```

3. 仅启动核心服务并启动检索引擎：

```bash
./scripts/stack.sh start core
uv run --no-sync uvicorn ustc_search.api:app --host 127.0.0.1 --port 18000
```

4. 停止全部后台进程释放内存：

```bash
./scripts/stack.sh stop all
```

## 固定端口规划

| 服务 | 端口 | 说明 |
| --- | --- | --- |
| ZooKeeper | `2181` | HBase 协调服务（禁用 AdminServer） |
| HDFS NameNode | `9000` (RPC), `9870` (UI) | 分布式文件系统 |
| HDFS DataNode | `9864`, `9866`, `9867` | 数据节点 |
| HBase Master | `16000` (RPC), `16010` (UI) | HBase 主节点 |
| HBase RegionServer | `16020` (RPC), `16030` (UI) | HBase 分区节点 |
| HBase REST (Stargate) | `18085` (API), `18086` (UI) | Python / Spark 访问 HBase 的 REST 网关 |
| Kafka (KRaft) | `9092` (Broker), `9093` (Controller) | 采集流式消息队列 |
| HiveServer2 | `10000` (Thrift), `10002` (UI) | 数据仓库 SQL 服务（或 `beeline` 嵌入式） |
| Search API & Web UI | `18000` | 校内信息搜索引擎接口与前端页面 |

## 标准化文档数据契约

爬虫产出的每行 JSONL 记录均包含以下核心字段，统一供 HBase / Spark / Hive 与离线 SQLite 消费：

- `doc_id` / `row_key`：确定性主键与加盐防热点 HBase RowKey（`<2位hex>_<site_id>_<doc_id>`）
- `url` / `canonical_url`：规范化链接（去除 fragment 与凭据参数）
- `parent_page_url`：附件所属通知/列表页，解决附件脱离上下文的问题
- `site_id` / `site_name` / `dept_type` / `section`：所属学院/部门与栏目
- `doc_type` / `parse_status` / `parse_note`：区分全文解析（`complete`）、扫描件无法抽文本（`unreadable_scan`）、仅元数据（`metadata_only`）、JS 壳页（`js_only`）等，不静默丢弃或臆造
- `published_at` / `collected_at`：网页原始发布日期与采集 UTC 时间
- `opportunity_relevant` / `access_note`：区分高价值科研/学习/通知站点与常规行政站点，供 `export_sqlite.py` 导出零 HBase 依赖的 SQLite FTS5 单文件索引
