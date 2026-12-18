# 科大知道 V2 设计契约

2026-12-18 · 面向中科大学生，也供教师与科研人员使用的校园知识搜索网站。覆盖搜索首页、查找与筛选、阅读、资料管理、问答和引文回查。界面细节见 [DESIGN.md](DESIGN.md)，开发入口见 [交接说明](implementation-handoff.md)。

## 从学生的决定出发

| 任务 | 首轮界面暴露的问题 | 新设计要验证的结果 |
|---|---|---|
| 快速找到最近的截止时间或申请表 | 学生必须先猜专题，再逐篇找日期 | 首页仍以搜索为主，最靠近的明确截止项可直接打开。申请表、制度与更多日期一步进入 |
| 搜“转专业”，辨别现行通知、办法和表格 | 1440×900 下首条标题落在屏幕下半部，原文摘录被叫作“结论”。“报”“表”需要猜 | 首屏直接看到文档、来源与版本线索。摘录在旁边，明确其来源。过期、旧版、未注明年份互不混淆 |
| 查看公共平台近期截止 | “近期截止”重复，三排胶囊同时展示专题、时间条件和已选筛选。390×844 下首个标题完全在首屏之外 | 文字导航只展示一次当前专题，“年份待核对”和范围在筛选中。仅已选条件用带删除操作的标签 |
| 对比两份通知，逐一回看原句 | 选择入口隐蔽，翻页后看不到先前勾过哪些材料。展开文档会压缩两边 | 可直接选择，跨页查看和移除。提问前看见范围，点引用后回答仍可找回 |
| 读修订通知，问先修课能否在读 | 速读默认折叠，展开后提问框排在五段摘录之后。提问与核对需要反复滚动 | 宽屏原文和问答并排，输入区不随摘录滚走。小屏一次看一项，能在回答与原文之间往返 |

## 选择依据与优先级

**学生场景与产品需求 → 各功能成熟产品的有效做法 → Material Design 3 → V1 已验证的优点 → 设计者补足细节。** 与前者冲突时，以更高层的任务结果为准。保留科大蓝、校徽、克制的版面、搜索优先、引用可查与高效阅读。可调整布局、密度、交互和信息结构。复用 [ADR-009](../docs/adr/009-frontend.md) 规定的技术栈，保留其视觉传承与阅读目标，不将旧版尺寸、组件或点击路径当作验收门槛。

下表的 observed 指亲自查看页面或官方展示，provided 是已给定的需求、文档或参考，inferred 是针对本产品的推断。官方演示不等于登录实测。下列取舍均为本项目决策。

| 参考与证据 | 保留 Keep | 调整 Change | 不照搬 Do not copy |
|---|---|---|---|
| [产品范围](../docs/adr/010-product-scope.md)、[课程交付](https://github.com/114August514/ustc-know/issues/7)、[问答授权](../docs/adr/019-demo-reading.md) · provided | 搜索、阅读、原文证据和无模型可用 | 把学生的截止日期、表格与新版关系放在文档附近 | 未交付的账号、订阅或正式语料承诺 |
| [Google Search](https://www.google.com/) 与 [秘塔](https://metaso.cn/) · observed，匿名首页 | 一个明确的输入焦点，常用任务靠近输入 | 科大校徽、中文搜索，紧凑呈现即将截止的通知 | 网页全站入口、工具集合、广告语、品牌图案或上传 |
| [Google 结果图例](https://developers.google.com/search/docs/appearance/visual-elements-gallery) 与 [Bing](https://www.bing.com/) · observed，分别为官方示意和结果页页头 | 顶部可改查询，分类紧随，来源、标题、摘要分层 | 学校部门替代通用分类，补文种、发布日、截止日、附件与修订线索 | 广告、网页快照、不可用的子链接 |
| [Google Scholar](https://scholar.google.com/intl/en/scholar/help.html) · provided，官方检索帮助 | 低频高级筛选收在明确入口，保留日期和排序 | 站点、附件、格式、年份可单独清除 | 论文作者、学术指标与学科筛选 |
| [Google 概览](https://blog.google/products-and-platforms/products/search/new-ways-to-connect-to-the-web-with-ai-overviews/)、[Perplexity](https://www.perplexity.ai/help-center/en/articles/10352903-what-is-pro-search)、[ChatGPT 搜索](https://help.openai.com/en/articles/9237897-searching-the-web-with-chatgpt) · provided，官方说明 | 观点旁边提供可以核对的来源 | 生成回答标明模型，引用在本地定位文档、段落与原句 | 自动请求、无引文生成、把引用存在当成语义证明 |
| [NotebookLM 官方界面](https://blog.google/innovation-and-ai/models-and-research/google-labs/notebooklm-new-features-december-2024/) · observed，及[来源与对话说明](https://support.google.com/gemininotebook/answer/16179559?hl=en) · provided | 勾选来源、可见范围、底部提问、点击引文核对 | 结果本身兼作来源列表，问本文和问多篇共享同一个辅助区 | 三列常驻、上传笔记库、音频创作 |
| [Docs 大纲](https://support.google.com/docs/answer/6367684?hl=zh-Hans)、[Chrome 阅读说明](https://support.google.com/chrome/answer/16215622?hl=en-EN) · provided；[PDF.js](https://mozilla.github.io/pdf.js/web/viewer.html) · observed，实际阅读器 | 正文为主，局部跳转、页码和缩放靠近文档 | 校务原文按段定位，原件和提取文本可切换 | 编辑器、虚构页码或未经允许的下载 |
| [Linear 界面更新](https://linear.app/changelog/2024-03-20-new-linear-ui)、[Notion 布局演示](https://www.notion.com/help/columns-headings-and-dividers) · observed，官方图例 | 常用动作靠近对象，分清标题、辅助信息和阅读行长 | 低频操作收纳，触屏保留可发现的入口 | 多层工作区导航或将每条结果做成卡片 |
| [Material Design 3 搜索](https://m3.material.io/components/search/overview)、[Material UI 标签页](https://mui.com/material-ui/react-tabs/) · observed；[自适应布局](https://developer.android.com/develop/adaptive-apps/guides/canonical-layouts) · provided | 语义色、可见选中态、主内容与辅助面板在小屏重排 | 用科大蓝和统一字阶，中文名称按最长场景验证 | 示例产品的配色与原生平台专属操作 |
| 用户的“近期截止＋公共平台”截图 · provided，首轮同条件复现 · observed | 当前条件与删除入口清晰可见 | 只保留一个主导航，次要条件按需打开，只有多项条件同时存在才提供清空 | 重复标题、同形状多层按钮、把内部状态和实现细节放在正文 |
| [V1 0096e5e](https://github.com/114August514/ustc-know/tree/0096e5e303521430062448a2ab4d095a3e60b3d5/web) 与 [V2 首轮联调](https://github.com/114August514/ustc-know/pull/80) · observed，[V1 设计稿](https://github.com/114August514/ustc-know/blob/0096e5e303521430062448a2ab4d095a3e60b3d5/web/DESIGN.md) · provided | 蓝白品牌、搜索优先、公文阅读、命中切换与引文回查 | 改善视觉层级，重排文档与提问位置 | 52/48 固定比例、折叠提问、硬编码收录数量、旧接口 |

## 本次取舍与未知

- **inferred** 用一个主栏承接结果和正文，一个辅助栏承接摘录、所选材料和问答。读长文可以收起辅助栏。用同一组材料对照首屏标题数、打开输入所需步骤、回查是否丢失上下文。没有学生试用数据，不能据截图宣称学习效率提高。
- V1 使用隔离导出与原版接口，V2 使用同一组 27 份虚构材料及演示 PDF。在 1440×900 与 390×844 对照。两版排序、统计与权限实现不同，视觉参考不证明数据质量。Google、Scholar 结果页遇验证，Bing 只看到页头。秘塔仅观察首页，未登录其他产品或试用其模型。
- 原文摘录、本地查找、生成回答、失败降级必须能分辨。时间按快照说明，未标年份单列。拒绝权限不清或无法定位的内容。保留 [#22](https://github.com/114August514/ustc-know/issues/22)、[#29](https://github.com/114August514/ustc-know/issues/29) 涉及的迟到结果、勾选和排序检查。

## 截图与任务验收

1. 开始前记录本次任务、参考对象与可检查的改进目标。先更新有变化的契约和规范，再写代码。
2. 用真实页面截图核对首页、检索、阅读、回答、引用与附件。桌面、小屏、平板都测，包含长标题、缺证、空结果、受限、断网和键盘。
3. 逐项写明参考做法、实际差异、保留理由或修复。修完用同一查询、视口与快照重拍，确认没有遮挡、横向溢出、焦点丢失、自动外发或引用串文。
4. 记录执行命令、实测结果和未测范围。截图留在本地验收目录，仓库只保留可复现步骤与脱敏结论。若新方案未改善任务，优先简化或撤回。
