# 离线验证与数据重建

本文区分两种验证：不需要数据包的自动回归测试，以及使用现有离线语料的人工验收。两者均不需要启动 HBase；完整大数据流水线的运行边界见文末。

## 1. 克隆后运行自动检查

在仓库根目录执行，使用 Python 3.12 和 Bun 1.4.5（与 CI 一致）：

```bash
git clone https://github.com/114August514/ustc-know.git
cd ustc-know
uv venv --python 3.12
uv pip install -e ".[dev]"
uv run --no-sync python -m pytest -q
```

依赖安装需要访问软件源。测试执行使用临时生成的 SQLite、PDF 和 Office 文件，不需要共享数据包、LLM 密钥或 JVM。在线文档抓取测试使用替代函数；混合后端测试仅探测未使用的本机 `127.0.0.1:59999` 端口，验证连接失败后的 SQLite 回退，不访问校外网站。

前端从锁文件安装依赖，并完成类型检查、界面护栏检查和生产构建：

```bash
cd web
bun install --frozen-lockfile
bun run check
cd ..
```

不要用重新生成锁文件来绕过冻结锁安装失败；应核对 `package.json` 和 `bun.lock` 是否在同一次变更中更新。GitHub Actions 的 Python 和前端检查分别运行，不下载离线数据，也不启动集群。

## 2. 放置现有离线数据包

将共享数据放到以下位置；仓库不会自动下载大文件：

```text
data/
  exports/ustc_full_index.sqlite          # 直接运行搜索所需（8,169 篇全量索引）
  corpus/full_20261207.jsonl              # 重建 SQLite 时所需
  files/<site_id>/<doc_id>.<ext>          # 可选，原件预览与下载
  previews/<site_id>/<doc_id>.pdf         # 可选，Office 预渲染 PDF 预览（免 LibreOffice）
```

附件包 `ustc_files_20261207.tar.gz` 与预览包 `ustc_previews_20261207.tar.gz` 的顶层目录分别是 `files/` 与 `previews/`。在仓库根目录先确保 `data/` 存在，再解压：

```bash
tar -xzf /path/to/ustc_files_20261207.tar.gz -C data
tar -xzf /path/to/ustc_previews_20261207.tar.gz -C data
```

PowerShell 同样可以调用 Windows 自带的 `tar`；将 `/path/to/...` 替换为实际文件路径，并为含空格的路径加引号。只放 SQLite 也能验证检索和文档正文；检查 PDF 预览、原件下载时需要附件缓存。扫描件的正文缺失不应误判为搜索服务故障。

## 3. 重导出 full 与 curated 索引

检索排序的运行时代码更新后，已有索引仍可用于检索。读取旧索引中的“有新版”缓存时会重新核对候选关系；如要让持久化关联、分类和附件缓存状态也按当前代码重新计算，应从 JSONL 重导出。重建 SQLite 不会更新 HBase 中的数据。

先关闭使用目标 SQLite 的本地服务。导出器会替换同名输出文件；需要保留旧快照时，请改用另一输出目录。

以下命令适用于 PowerShell 和 Bash，生成两个索引及 curated 目录摘要：

```bash
uv run --no-sync python -m ustc_search.export_sqlite --input data/corpus/full_20261207.jsonl --sqlite-out data/exports/ustc_curated_index.sqlite --summary-out data/exports/curated_catalog.json --full-sqlite-out data/exports/ustc_full_index.sqlite
```

- `--sqlite-out` 默认保留 `opportunity_relevant=true` 的文档，适合精选来源。
- `--full-sqlite-out` 包含全部来源，适合课程验收和完整站点筛选。
- `--include-all` 会让 `--sqlite-out` 也包含全部来源；它不是生成 full 索引所需的开关。
- `--skip-full-sqlite` 仅生成 `--sqlite-out` 和摘要，不写 full 索引。只重建精选库时可执行：

```bash
uv run --no-sync python -m ustc_search.export_sqlite --input data/corpus/full_20261207.jsonl --sqlite-out data/exports/ustc_curated_index.sqlite --summary-out data/exports/curated_catalog.json --skip-full-sqlite
```

导出日志分别给出 `total_docs`、`full_total_docs` 和输出路径。对照输入快照核对数量；不要把精选库数量与全量库数量混用。

## 4. 复现本次检索与版本关系回归

检索回归使用构造语料覆盖以下情形，不受共享快照内容变化影响：

```bash
uv run --no-sync python -m pytest tests/test_search_regressions.py -q
```

检查点包括：筛选目标位于全局相关性前列之外时仍能召回；院系、格式、年份等组合筛选一致；按最新排序时不会先丢掉低相关分的新文档；SQLite 的标题权重作用于标题列；含 URI 特殊字符的 SQLite 路径仍能读取。HBase 分支使用内存替身验证候选处理，不需要真实服务。

版本关系和旧缓存兼容性可以单独检查：

```bash
uv run --no-sync python -m pytest tests/test_version_regressions.py tests/test_cached_version_hints.py -q
```

人工复核“有新版”时，应同时检查同一主题、适用对象、文件用途及明确年份：相似标题或较晚日期本身不足以证明替代关系。跨年份的同主题通知可提示更新；不同活动、不同角色的表格不应互相替代。旧 SQLite/HBase 缓存中的错误提示也应在读取时被抑制。

使用真实快照时，在仓库根目录启动服务：

```bash
uv run --no-sync uvicorn ustc_search.api:app --host 127.0.0.1 --port 18000
```

构建完成后访问 `http://127.0.0.1:18000/`。以下接口检查显式选择 SQLite，避免本机恰好运行的 HBase 改变测试后端：

```text
/api/stats?backend=sqlite
/api/search?q=超算&site_id=scc&backend=sqlite
/api/search?q=培养方案&doc_kind=curriculum&sort_by=newest&backend=sqlite
```

也可以在另一个终端执行 CLI（仍从仓库根目录运行）：

```bash
uv run --no-sync ustc-reach search "超算" --site scc --backend sqlite
uv run --no-sync ustc-reach search "培养方案" --kind curriculum --sort newest --backend sqlite
```

对每个筛选结果核对站点、类型和年份；对最新排序核对日期顺序；打开文档核对父通知与附件关系、引用定位和新版提示。记录实际返回结果、语料快照和后端。自动回归通过不等同于真实搜索相关性达标；本文不据此声称查询延迟或准确率提升。

## 5. Windows 与 WSL/Linux 边界

| 场景 | Windows 原生 | WSL/Linux |
| --- | --- | --- |
| Python 3.12 单元测试、SQLite 导出、FastAPI、CLI | 可运行 | 可运行 |
| Bun 冻结锁安装与前端构建 | 可运行 | 可运行 |
| `scripts/bootstrap_runtime.sh`、`stack.sh` 和大数据流水线 | 应进入 WSL/Linux 执行 | 使用 Linux JDK 与独立 Python 环境 |

集群脚本使用 Bash、Linux 路径和 `.venv/bin/python`，`config/versions.env` 配置 Java 17/21 路径。WSL 中应重新创建 `.venv`，不要复用 Windows 的 `.venv/Scripts`。完整流水线需要额外的 Apache 运行时；SQLite 检查不会证明 Kafka、HDFS、HBase、Spark 或 Hive 已经重跑成功。

若在 WSL/Linux 使用现有 expanded 快照重跑完整流水线，应明确输入和批次，避免脚本默认的旧文件名：

```bash
./scripts/run_full_pipeline.sh --input data/corpus/expanded_20261124.jsonl --run-id expanded_20261124
```

完整流水线不属于本次 CI。验收时应另外保存运行日志，并核对输入、HDFS、HBase 和导出索引的数量及批次一致性。
