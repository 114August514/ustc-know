# 2026 期末综合大作业推进计划

截止日期：**2026-12-20**（提交 `学号_姓名_exp.zip`，含实验报告 PDF + 源码 + 可选 PPT/视频）。
产品与交互升级规格见 [PRODUCT_PLAN.md](PRODUCT_PLAN.md)，视觉规范见 [web/DESIGN.md](web/DESIGN.md)。

## 里程碑清单

- [x] **M0 环境摸底与方案冻结**：确认本机资源、科大 Apache 镜像版本与工作区结构。
- [x] **M1 骨架搭建与端到端冒烟闭环**（2026-11-24 完成）
  - 完成 23 个参考站点 + 3 个扩展站点配置与通用文档契约（`DocumentRecord`）
  - 完成 HTML/PDF/DOCX/XLSX/PPTX 礼貌爬虫与解析器及 7 项单元测试
  - 完成本地无 root 运行时（ZK + HDFS + HBase + Kafka + Spark + Hive）安装与低内存配置
  - 对 4 个典型站点（`teach,cs,saids,stuhome`）跑通端到端冒烟闭环：抓取 56 篇真实页面与附件（HTML 32 / PDF 10 / DOCX 7 / XLSX 3 / DOC 2 / XLS 1 / OTHER 1）→ Kafka → HDFS → MapReduce 统计 → PySpark 写入 HBase（56 篇文档、3270 倒排词项）与 Parquet → Hive 4.2.0 四组分析查询 → FastAPI BM25 检索与离线 SQLite FTS5 导出
- [x] **M2 全量 26 站点爬取与附件抽取调优**（2026-11-24 完成）
  - 覆盖全部 23 个参考站点与 3 个扩展站点，26/26 站点全部取得有效文档（`workers=4`，耗时 556.35 s）
  - 针对 `ispc`、`oic`/`vista`、`young`、`ustcnet` 补充种子入口；过滤 `/feed`/`.xml`；增加 `xlrd` 解析 `.xls`、HTML-table `.xls` 回退及 `soffice` 无头抽取 `.doc`/`.ppt`
  - 全量采集 **842** 篇（去重后 **841** 篇：HTML 510 + 附件 331，含 PDF 107 / DOCX 102 / DOC 91 / XLSX 14 / PPTX 8 / XLS 6 / ZIP 2 / PPT 1），`complete` 820 篇、扫描件 PDF 4 篇、JS 壳页 1 篇；报告见 `report/artifacts/crawl_report_full.json`
- [x] **M3 大数据分布式计算与 Hive 数仓分析**（2026-11-24 完成）
  - 全量 841 篇经 Kafka (`ustc.docs.full_20261124`) 写入 HDFS (`/ustc/raw/full_20261124/docs.jsonl`, 5.6 MB)，MapReduce 输出全维度统计 (`report/artifacts/mr_stats_full.txt`)
  - PySpark 导出 HDFS Parquet 并构建 **40,508** 个倒排词项（`avgdl=775.98`），写入按 `SPLITS => ['40', '80', 'c0']` 预分区的 HBase 表；加盐分布 `00-3f: 209, 40-7f: 244, 80-bf: 185, c0-ff: 203` (`report/artifacts/hbase_verify_full.txt`)
  - 执行 Hive 4.2.0 五组数仓分析 SQL (`report/artifacts/hive_analytics_full.txt`) 并生成 3 张 300 DPI 可视化图 (`report/figures/fig1_site_coverage.png`, `fig2_format_and_parse_status.png`, `fig3_year_trend_and_hbase_salting.png`)
- [x] **M4 检索质量评估与离线 SQLite 索引导出**（2026-11-24 完成）
  - 增强 `score_candidates`（返回 `score_detail` 分项明细 + 标题短语/附件加权），完成 18 条真实校内 Query 评测（平均 245.6 ms、Top-5 附件占比 21/90 = 23.3%、`opportunity_only=true` 对 3 条去噪有效，`report/artifacts/search_eval.md`）
  - 导出零 HBase 依赖的离线 SQLite FTS5 索引：`ustc_curated_index.sqlite`（21 个核心站点、675 篇文档，SQLite FTS5 多组中文查询验证通过）与 `catalog_summary.json`
- [x] **M4.5 产品形态升级：筛选结论、秘塔式搜索、单文件辅助解读与 74 源数据扩充**（2026-12-06 ~ 2026-12-07 完成，详见 [PRODUCT_PLAN.md](PRODUCT_PLAN.md)）
  - P0：新增 `/api/feed` 与搜索结构化标记（`报`/`表`/`有新版`），支持免关键词筛选直出结论及搜索默认并行出结论与信源（#3 / PR #8）
  - P1：新增 `/api/doc/{key}/analyze` 与 `/api/doc/{key}/ask`，在 Google M3（Lit + `@material/web`）阅读器落地「本文速读卡」、条款跳转与单文档局部追问（#4 / #5 / #6 / PR #9 / PR #11）
  - 数据扩充与清洗：扩充至 74 个来源、8,169 篇去重文档（精选 6,754 篇），接入 `catalog` / `rstar`、`render_js` 无头 SPA 渲染与标题/Feed 去噪排序修复（#13 / PR #12）
- [ ] **M5 实验报告、集群复跑、汇报材料与交付打包**（Issue #7，截止 2026-12-20）
  - 基于 `full_20261207.jsonl`（74 来源 / 8,169 篇）重跑 Kafka / HDFS / MapReduce / PySpark / HBase / Hive 流水线，刷新 `report/artifacts/` 与 `report/figures/` 图表及三步演示截图
  - 撰写实验报告（成员分工、技术路线、HBase 表设计、功能截图、核心代码、总结心得）
  - 制作课程设计汇报 PPT / 演示录屏
  - 按 `学号_姓名_exp.zip` 规范清理运行时缓存与临时日志后打包验收
