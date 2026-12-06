# Reference Design Contract：中科大校内文库前端重构与打磨合约

Last updated: 2026-12-06

## 1. Goal & Target Artifact

- **目标产品**：`ustc-know`（中科大 26 站校内公开文档发现、专题结论汇总与单文件精读助手 Web 应用，对应 `PRODUCT_PLAN.md` P0 + P1 与 GitHub Issue `#5` / `#6`）。
- **目标交付物**：基于 **Vite + TypeScript + Lit 3 + `@material/web` + USTC 蓝（`#014da1`）M3 Token** 的纯 Google 原生 Web 前端，承接首页 Hero、免搜场景专题流（`/api/feed`）、秘塔式并行搜索（`/api/search` + `/api/synthesize`）、单文件速读卡与局部追问阅读器（`/api/doc/{key}/analyze` + `/api/doc/{key}/ask`），以及收录站点弹框。
- **本文件用途**：记录设计证据、各参考对象的「保留 / 改造 / 禁止照抄」边界、统一定调、已知风险，以及当前 **PR #11** 与本合约之间的具体打磨差距。

---

## 2. Evidence Grounding

| 依据来源 | 可信度标签 | 在本合约中的具体作用 |
| --- | --- | --- |
| 用户指令（2026-12-06 对话） | `provided` | 明确推翻旧 React/shadcn 样式，采用纯 Google 原生栈（Lit + `@material/web`），并保持 USTC 蓝（`#014da1`）品牌主色 |
| [PRODUCT_PLAN.md](../../PRODUCT_PLAN.md) | `provided` | 定义四类校园痛点（散/藏/旧/长）、`报`/`表`/`有新版` 标记、免搜场景流与单文件速读/追问业务闭环 |
| [web/design/CHANGES.md](CHANGES.md) & `web/design/before/` | `observed` | 来自真实中科大语料（`2,638` 篇文档）走查的 P0–P2 真实问题（筛选计数误导、部分词未命中、中文 `<mark>` 切碎、正文换行断裂等） |
| `web/src/theme.css` & `web/src/components/ustc-*.ts` | `observed` | 当前 PR #11 已构建通过的 Lit + `@material/web` 实现及最新 `batch_search` 审计结果 |
| `material-components/material-web`（`tokens/versions/v0_192/_md-sys-shape.scss`、`_md-sys-motion.scss`、`_md-sys-typescale.scss`） | `observed` | 实读上游源码获取官方 M3 网页版圆角（`0/4/8/12/16/28/9999px`）、动效时长/缓动（`100–250ms`、`cubic-bezier(0.2, 0, 0, 1)`）及字号阶梯 |
| `searxng/searxng` `simple` 主题（`client/simple/src/less/definitions.less`、`search.less`、`style.less`） | `observed` | 实读上游源码获取极简搜索头+分类栏（`2px` 底部指示）、`.result` 行间距/左引导条（`transparent` → 激活色）与两行摘要宽度比例 |
| `Cinnamon/kotaemon`（`libs/ktem/ktem/pages/chat/{chat_panel.py,__init__.py}`、`libs/ktem/ktem/assets/css/main.css`、`libs/kotaemon/kotaemon/indices/qa/format_context.py`） | `observed` | 实读上游源码获取可收起右侧证据面板、可折叠 `details.evidence` 卡片、文本 `<mark>` 定位滚动与相关性警示交互模型 |
| Google Search / AI Overview、北大知道、秘塔搜索 | `inferred`（产品级交互模式归纳） | 补充校内高频场景与「先结论后原文」的双区心智定位，不作为具体像素或 Token 真源 |

---

## 3. Reference Decomposition（保留 / 改造 / 禁止照抄）

| 参考对象 | Keep（保留的本质特征） | Change（按本项目改造） | Do not copy（明确禁止照抄） |
| --- | --- | --- | --- |
| **`material-components/material-web`（M3 官方 Token 与组件库）** | 100% 承接颜色角色（seeded from `#014da1`）、Shape 阶梯（`--md-sys-shape-corner-*`）、Motion 时长/缓动（`--md-sys-motion-*`）、Shadow DOM 组件（`<md-tabs>` / `<md-dialog>` / `<md-filter-chip>` 等） | 将组件外层过渡与自定义卡片全部绑定同一套 CSS Token，确保自定义块与官方控件共享圆角与节律 | **禁止**另造私有圆角/缓动系统，或绕过 `--md-sys-*` 变量写死颜色 |
| **`searxng/searxng`（`simple` 主题 SERP 结构）** | 借用两层轻顶栏（搜索胶囊 + `2px` 底部高亮分类条）、`3px` 左侧激活条结果流、来源先行排版与适度行宽 | 用 M3 色调表面与 USTC 蓝重写所有颜色、圆角与控件，保留其干净无卡片边框的列表节奏 | **禁止**照搬 SearXNG 的 `.less` 变量皮肤、浅灰扁平按钮或外部图标样式 |
| **`Cinnamon/kotaemon`（右侧单文件证据面板交互）** | 借用「左主区 + 右侧可收起证据/阅读器」、`details` 可折叠速读卡、点击引用角标自动滚屏居中高亮，以及低相关/不可读警示 | 将 Gradio 布局改为桌面 `52%/48%` CSS Grid 白纸面，将绿色 `<mark>` 改为 USTC 蓝容器高亮，并新增「已定位 + 一键清除定位」状态条与 `n`/`Shift+N` 命中跳转 | **禁止**引入 Kotaemon 的 `#10b981` 翡翠绿 `<mark>`、Gradio UI 框架边框或聊天框式重阴影 |
| **Google Search + AI Overview + 北大知道 + 秘塔 AI 搜索（产品定位参考）** | 居中单输入 Hero、柔和冷蓝无边框结论卡、一眼可辨 `报`/`表`/`有新版` 实用标签、`[1]` 零幻觉精确原文跳转 | 仅服务中科大 26 站校内公文与申请表发现，字体在右栏阅读纸面切换宋体强化公文感 | **禁止**照搬 Google/商业产品 Logo、多色品牌标识、广告卡片、外链 Google Fonts CDN 或无原文依据的自由生成 |
| **本仓库旧版 React/shadcn 原型（`web/design/demo.tsx`、`before/`）** | [reading.ts](reading.ts) 断句与导航折叠算法、[CHANGES.md](CHANGES.md) 18 条真实语料防踩坑结论 | 从 React/Tailwind/Radix/shadcn 全部迁至 **Lit 3 + `@material/web`**；用 CSS 变量与色调阶梯取代圆角细线边框堆砌 | **禁止**把任何 shadcn `border` 药丸群、Radix `Popover` 多层外壳或 Tailwind 类名带回当前代码库 |

---

## 4. Final Design Stance（统一风格整合定调）

本产品采用**正交分层、单一视觉语法**：视觉层 100% 由 **Google Material Design 3（`material-web`）+ USTC 蓝（`#014da1`）** 统御（包括颜色、Surface 色调阶梯、Shape 阶梯与 Motion 节律），绝不混搭 SearXNG 或 Kotaemon 的原始视觉皮肤；结构层采纳 **SearXNG `simple`** 的高信噪比来源先行结果流与 `3px` 左侧选中指示；交互层采纳 **Kotaemon** 的右侧原文证据锚定、折叠速读卡与明确不可读/低相关降级提示。最终呈现出统一、克制、零花哨边框的中科大校内工具体验。

---

## 5. Resolved Contract Gaps（PR #11 统一打磨已闭合项）

对照早期 PR #11 与 [CHANGES.md](CHANGES.md) 识别出的 4 项差距及统一风格一致性细节，已在最新提交中全部闭合：

1. **部分检索词未命中提示（`CHANGES.md` #2）**：[ustc-result-list.ts](../src/components/ustc-result-list.ts) 现已比较 `terms` 与各条 `hit.matched_terms`，无结果命中的词会在列表上方以 `role="note"` 提示「以下结果均未包含：…」，单条缺词时在元信息行标注「缺少：…」。
2. **去除冗余 `·` 字符（`CHANGES.md` #11）**：`ustc-result-list.ts`、`ustc-overview-card.ts`、`ustc-doc-inspector.ts`、`ustc-sources-dialog.ts` 均已将元信息分隔 `·` 替换为弹性间距 `gap`，仅在 `站点 › 栏目` 保留层级箭头，并统一 `<mark>` 样式进 Shadow DOM。
3. **结论卡抽取引用按 `doc_id` 去重（`CHANGES.md` #8）**：[ustc-overview-card.ts](../src/components/ustc-overview-card.ts) 在抽取列表展示与「展开其余 N 条」计数前对 `citations` 按 `doc_id` 保留首次出现，同时完整保留 `byIdx` 给 LLM 内联 `[1][2]` 引用。
4. **阅读器全文命中定位条与 `n` / `Shift+N` + 一键清除定位（`CHANGES.md` #7）**：[ustc-doc-inspector.ts](../src/components/ustc-doc-inspector.ts) 现已在页脚展示 `第 i / n 处命中` 与 `上一处` / `下一处` 按钮及 `n` / `Shift+N` 快捷键，并在引用/条款锚定状态新增顶部 `已定位原文段落` 状态条与 `清除定位` 按钮。
5. **M3 官方 Shape & Motion 全局收敛**：[web/src/theme.css](../src/theme.css) 现已定义 `--md-sys-shape-corner-*` 与 `--md-sys-motion-*` 及 `prefers-reduced-motion`，全部 7 个 Lit 组件对齐同一圆角与过渡节奏。
6. **办公文档离线预转 PDF 秒开与表格排版（2026-12-06 体验增强）**：
   - [src/ustc_search/previews.py](../../src/ustc_search/previews.py) 与 `/api/files/{doc_id}?preview=pdf` 为 `.doc/.docx/.xls/.xlsx/.ppt/.pptx` 提供离线 LibreOffice 预渲染与毫秒级缓存命中；[ustc-doc-inspector.ts](../src/components/ustc-doc-inspector.ts) 默认直接展示「原件预览 / PDF 原件」，同时保留可折叠速读卡联动跳段与 [reading.ts](../src/lib/reading.ts) 提取文本 `<table>` 表格渲染。
   - [ustc-overview-card.ts](../src/components/ustc-overview-card.ts) 移除联系方式与新版提醒中的标题硬切片（`.slice(...)`），改为 CSS 省略号截断 + 可点击出处链接，避免标题自带括号被截断成半个括号。

---

## 6. Risks & Explicit Unknowns

- **Web 表格结构局限（`known backend limitation`）**：后端抓取消除了原始 `<table>` 行列结构，仅保留断行文本；前端 `normalizeReading()` 仅用 `reading-cells` 紧凑排版保可读性，根本修复属于后端解析器范畴（`CHANGES.md` #17），**不在此前端合约范围**。
- **真实学生可用性未量化（`unknown`）**：目前界面已通过程序化 1440×900 与 390×844 浏览器验收，但尚未组织校内真实学生盲测不同专业/年级的找表效率，后续需结合 M5 试验反馈微调场景 Tab 默认顺序。
- **`impeccable` 运行期对比未执行**：目前 `check-ui-guardrails` 与 `legacy-scan` 均为 0 报错，但尚未对 PR #11 跑一轮完整的 `impeccable critique` 视觉启发式打分，需在下一步交付中执行。

---

## 7. P0 Quality Gate Checklist

- [x] `web/DESIGN.md` 已更新且严格使用 OpenDesign 要求的 9 个标准标题
- [x] `design-contract.md` 已明确目标产物、用户群体、可信度证据表
- [x] 每个参考对象均已明确拆分为 `Keep` / `Change` / `Do not copy`
- [x] 所有推断已标注 `inferred` / `unknown`，未把未经证实的事实写成已验证结论
- [x] 已锁定唯一连贯的视觉与工程立场，未给出多套摇摆方案
- [x] `implementation-handoff.md` 足够精炼，可直接交给下一步打磨/审查执行
- [x] `Anti-patterns` 已落到具体可执行禁令与自动护栏校验
- [x] 已在最终回复中列明产出文件路径与下一步执行指令
