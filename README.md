# USTC Know · 中科大校内信息检索与文档解读

大数据期末综合大作业：面向中科大 74 个校内信息源（70 个公开官网 + 2 个公开业务接口 + 2 个脱敏校内精选公告源）的分布式多格式抓取、离线索引、秘塔式信息结论与单文件辅助解读系统。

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

日常联调无需安装 JVM 或启动集群；离线数据包放置、索引重导出、回归测试与 Windows/WSL 边界详见 **[docs/VALIDATION.md](docs/VALIDATION.md)**。

```bash
# 1. 初始化 Python 3.12 环境与前端依赖（将共享 SQLite 放入 data/exports/ustc_full_index.sqlite；
#    如需附件原件下载与免 LibreOffice 的 Office 在线预览，再解压数据盘的 files/previews 包到 data/）
uv venv --python 3.12
uv pip install --default-index https://mirrors.ustc.edu.cn/pypi/simple -e ".[dev]"
cd web && bun install --frozen-lockfile && bun run check && cd ..

# 2. 运行离线回归测试并启动本地 Web 服务（http://127.0.0.1:18000/）
uv run --no-sync python -m pytest -q
# 如需启用词元计划 AI 梳理，启动前设置：export USTC_LLM_API_KEY="..."
uv run --no-sync uvicorn ustc_search.api:app --host 127.0.0.1 --port 18000
```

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
