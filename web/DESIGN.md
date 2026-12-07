# DESIGN.md：科大知道（Google Material Design 3 原生设计系统）

Last updated: 2026-12-07

## 1. Visual Theme & Atmosphere

面向中国科学技术大学学生与科研人员的 **74 个校内信息源聚合发现与精读工具**。整体气质克制、明快、像日常随时打开的校内工具，而不是营销落地页或花哨仪表盘。

- **技术基座**：纯 Google 原生 Web 栈（**Vite + TypeScript + Lit 3 + `@material/web`**），全组件基于 Shadow DOM（影子文档对象模型）与全局 Material Design 3（简称 M3）CSS 变量。
- **空间与层次**：以 Google Search 极简搜索首页、Google AI Overview 柔和色调结论区、Google Search SERP（搜索引擎结果页）结果流，以及 Chrome Side Panel / Google Docs 阅读纸面为结构骨架，使用**表面色调阶梯（Tonal Surface Hierarchy）**而非重阴影或满屏描边区分层级。
- **信息伦理**：先看来源再看内容；数字如实标注（区分候选估算数与筛选实际条数）；未抽取正文/扫描版文件诚实降级；非必要不加装饰。

## 2. Color

唯一真源在 [web/src/theme.css](src/theme.css) 的 `:root`。**严禁在任何 `src/**/*.ts` 中书写 `#hex`、`rgb()`、`rgba()`、`hsl()`、`hsla()` 字面量**（由 `web/scripts/check-ui-guardrails.mjs` 强制校验）。

| M3 Role | Token | 值 | 适用场景 |
| --- | --- | --- | --- |
| Primary | `--md-sys-color-primary` | `#014da1` | USTC 主题蓝：主按钮、搜索结果标题、Tab 底部指示条、高亮描边、引用序号悬停/激活态 |
| On Primary | `--md-sys-color-on-primary` | `#ffffff` | 主按钮文字、当前激活引文标签 |
| Primary Container | `--md-sys-color-primary-container` | `#d8e2ff` | `报` 语义徽章、选中态芯片、`mark` 命中高光底色、新版提示横幅 |
| On Primary Container | `--md-sys-color-on-primary-container` | `#001a41` | `Primary Container` 上的高对比深蓝文字 |
| Secondary Container | `--md-sys-color-secondary-container` | `#dae2f9` | `表`（可下载申请表）语义徽章底色 |
| On Secondary Container | `--md-sys-color-on-secondary-container` | `#131c2b` | `Secondary Container` 上文字 |
| Surface | `--md-sys-color-surface` | `#ffffff` | 页面画布、Hero 胶囊搜索框、右侧阅读纸面 |
| Surface Container Low | `--md-sys-color-surface-container-low` | `#f8f9fa` | Topbar 搜索框静息底色、结果行 hover 底色、速读卡/追问区底色 |
| Surface Container | `--md-sys-color-surface-container` | `#f0f4f9` | AI Overview 专题/检索结论卡、阅读器外框底板、附件胶囊 |
| Surface Container High | `--md-sys-color-surface-container-high` | `#e9eef6` | 站点头像底色、条款按钮 hover 底色 |
| On Surface / Variant | `--md-sys-color-on-surface` / `-variant` | `#1f1f1f` / `#444746` | 主文本 / 来源路径、两行摘要、元信息 |
| Outline Variant | `--md-sys-color-outline-variant` | `#dadce0` | 顶栏底部分隔线、Hero 搜索框细框、输入控件边框 |
| Error / Container | `--md-sys-color-error` / `-container` | `#b3261e` / `#f9dedc` | 请求失败或低相关警告 |

阴影仅限搜索框浮层（`--ustc-shadow-search` / `--ustc-shadow-search-hover`）与桌面端阅读纸面（`--ustc-shadow-sheet`）。

## 3. Typography

全部字体栈收敛在 `src/theme.css`：

- **界面字体（Sans）**：`--ustc-font-sans`（`Arial, "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", "Sarasa Gothic SC", sans-serif`），绑定到 `--md-ref-typeface-plain` / `--md-ref-typeface-brand`。
- **公文阅读字体（Serif）**：`--ustc-font-serif`（`"Times New Roman", "Songti SC", SimSun, "Noto Serif CJK SC", serif`），仅用于右侧阅读器标题、整理正文、原始文本及结论卡引用正文，凸显公文原件感。
- **等宽字体（Mono）**：`--ustc-font-mono`，仅用于邮箱/电话/批次 ID 等工程与联系信息。
- **字号阶梯（M3 Type Scale，中文场景以 12px 为底线）**：全部组件禁止手写字号数字，统一引用 [src/theme.css](src/theme.css) 的 `--md-sys-typescale-*`（由 `check-ui-guardrails.mjs` 校验）与无单位 `line-height`：
  - `--md-sys-typescale-headline-small-size` (`1.5rem` / `24px`)：Hero 品牌标题（`font-weight: 600`）
  - `--md-sys-typescale-title-large-size` (`1.125rem` / `18px`)：阅读器文档标题（`font-serif`, `font-weight: 700`）、弹框标题
  - `--md-sys-typescale-title-medium-size` (`1rem` / `16px`)：搜索结果主标题、主分区小标题
  - `--md-sys-typescale-title-small-size` (`0.875rem` / `14px`)：次级标题、系统分组名
  - `--md-sys-typescale-body-large-size` (`1rem` / `16px`)：阅读器公文正文（`font-serif`, `line-height: 1.9`, `max-width: 38em`）、搜索输入框
  - `--md-sys-typescale-body-medium-size` (`0.875rem` / `14px`)：结果摘要、概览引文与追问答案（`line-height: 1.6`–`1.75`）
  - `--md-sys-typescale-label-large-size` (`0.875rem` / `14px`)：主按钮、Tab 标签
  - `--md-sys-typescale-body-small-size` / `--md-sys-typescale-label-medium-size` (`0.75rem` / `12px`)：来源路径、日期、徽章与紧凑按钮（全站最小字号底线，禁止 `11px`）
  - 所有数量、年份、日期、百分比统一启用 `font-variant-numeric: tabular-nums`。
- **状态层令牌**：悬停 `--md-sys-state-hover-opacity` (`0.08`)、聚焦 `--md-sys-state-focus-opacity` (`0.12`)、按下 `--md-sys-state-pressed-opacity` (`0.12`)。

## 4. Spacing & Grid

- **容器宽度**：
  - Hero 居中文库列：`max-width: 680px`，充足上下留白。
  - 工作区顶栏与专题 Tab 内框：`max-width: 1280px`。
  - 结果单列主内容：`max-width: 760px`（`margin: 0 auto`）。
- **分栏网格（`>= 1024px` 桌面端）**：打开文档时，`main.workspace-body.split` 使用纯 CSS Grid `grid-template-columns: minmax(0, 52%) minmax(0, 48%)`；`focusMode` 全宽下隐藏左列，阅读器独占 `100%`。
- **圆角与标尺（源自 `material-components/material-web` `v0_192/_md-sys-shape.scss`）**：
  - `--md-sys-shape-corner-none` (`0px`)：移动端全屏阅读器纸面
  - `--md-sys-shape-corner-extra-small` (`4px`)：`<mark>` 命中高光、加载骨架条、标题聚焦环
  - `--md-sys-shape-corner-small` (`8px`)：筛选选择器、`报`/`表` 语义徽章、附件胶囊、条款类别标签、`logo-home`
  - `--md-sys-shape-corner-medium` (`12px`)：未命中提示条、部分命中提示条、条款跳转按钮、追问答案卡、关联文档卡、站点列表行
  - `--md-sys-shape-corner-large` (`16px`)：搜索/专题结果行（纯色调表面阶梯与 `inset` 细环标识选中，不使用圆角单边线）、速读卡、局部追问区、状态空框
  - `--md-sys-shape-corner-extra-large` (`28px`)：AI 概览结论卡、桌面端阅读器白纸面（外裹 `12px` 色调底板）
  - `--md-sys-shape-corner-full` (`9999px`)：Hero 与顶栏搜索胶囊、引文编号徽章、时间节点胶囊、站点头像
- **结构融合原则（正交分层，不混搭视觉皮肤）**：
  - 视觉皮肤 **100% 遵循 Material Design 3**（上述形状/色调表面与 `--md-sys-motion-*`）；
  - 从 `searxng/searxng` `simple` 主题只借用 SERP（搜索引擎结果页）的信息密度与左边界选中节奏；
  - 从 `Cinnamon/kotaemon` 只借用「右栏可收起阅读纸面 + 可折叠 `<details>` 证据卡 + 原文精确偏移锚点与定位重置」的交互模型。
- **响应式断点**：`1024px` 切换桌面左右双栏 vs 移动端单屏阅读器；`720px` 隐藏顶栏站点全名仅留校徽与搜索条。移动端（`390×844`）强制 `box-sizing: border-box`、横向 Tab 与筛选抽屉仅在各自滚动容器内水平滚动，保证整页零横向溢出。

## 5. Layout & Composition

- **首页（Hero）**：右上角仅留 Google 九宫格风格的「校内系统」入口（默认直开常用校内系统，不暴露数据库图标与底层引擎开关）；中部垂直居中展示水平锁排的 `/ustc-emblem.png` 校徽 + `科大知道`、48px 高度 `<ustc-search-box variant="hero">`、1 行高频直达 4 场景 `<md-assist-chip>`（`近期截止` / `申请表` / `制度办法` / `全部动态`）及紧凑型最近搜索胶囊（带 `清空`）；底部一行紧凑文字标注信息源数与快照日期（开发者/演示时点击该页脚或访问 `?debug=1` 可按需打开引擎状态面板）。搜索框聚焦时使用浅层 `--ustc-shadow-search` 与主色描边，不再叠加重阴影。
- **工作区顶栏 + 场景 Tab（`<ustc-topic-bar>`）**：
  - 第一层：固定 `topbar`（校徽返回首页 + 44px 胶囊搜索框 + 九宫格「校内系统」入口；不再常驻数据快照文字；搜索框仅在右侧保留单个搜索按钮，去掉重复左侧放大镜）。移动端打开文档阅读器时收起顶栏与 Tab，为原件释放完整视口。
  - 第二层：紧贴顶栏的 `<md-tabs>`（关闭内部分隔线，由外层提供唯一全宽细线；搜索态第 0 项为 `搜索结果`，紧随全部 7 个校内场景 Tab，USTC 蓝滑块指示）；右侧「筛选工具」按需展开二级抽屉（院系、文档类别、文件格式、年份、快捷 `<md-filter-chip>`，`查找站点` 直开收录官网目录）。
- **结论 + 信源流（秘塔式并行双区）**：
  - 搜索词命中校内高频系统别名（如 `Vlab`、`网盘`、`选课`、`Blackboard`）时，顶部先呈现单行紧凑的「校内系统直达」卡（Google OneBox 形态）。
  - 结果区上方先放置无边框柔和蓝底 `<ustc-overview-card>`（Google AI Overview 形态），默认展示最多 2 条**按 `doc_id` 去重并顺编序号**的原文引证，底部提供 `展开其余 N 条` 按钮；时间节点、联系方式、可下载申请表与新版提醒收敛进默认折叠的 `<details>`，保证桌面与移动端首屏能直达下方搜索结果。
  - 下方 `<ustc-result-list>` 依次呈现：工具栏计数（区分「符合筛选的 N 份」与「找到约 M 份结果」）→ **已激活筛选条件的显式可清除 Chip 行**（防止收起抽屉后遗忘筛选）→ 部分检索词未命中提示条（`以下结果均未包含：…`）→ 极简结果流（`站点头像 + 可点击筛选的站点名 › 栏目 + 类型 + 日期` → 蓝色大标题 + `报`/`表`/`有新版` → 首条截止日期提示 → 2 行摘要 → 浅灰附件胶囊）。
- **右侧阅读器（`<ustc-doc-inspector>`）**：
  - 顶部标题、元信息（含 `access_note` 登录或来源限制）、`<md-tabs>`（关闭内部分隔线并与容器底框平齐；有原件或预转 PDF 预览时：`PDF 原件`/`原件预览` + `提取文本`；无本地二进制原件时：`正文`；另含去重后的 `附件与相关 (N)`）、`下载原件` 与 `查看官网`。
  - PDF 与 Office 预转 PDF 使用随前端打包的 PDF.js 在本地画布中连续滚动，不依赖浏览器 PDF 插件；cmap 与标准字体从本站 `/assets/pdfjs/` 加载。
  - 无论是「原件预览」还是「提取文本」，顶部统一保留默认折叠的「本文速读卡与局部追问」助手条，让第一眼聚焦于原件或整理后的正文纸面；点击速读条款或追问出处时自动切换至「提取文本」并滚屏居中高亮，定位横条同时提供 `回原件`（有 PDF 时）与 `清除定位`；浏览普通搜索结果全文时，页脚显示 `第 i / n 处命中` 与 `上一处` / `下一处` 按钮。

## 6. Components

只基于 **Lit 3**、**`@material/web`** 官方组件和原生 HTML 语义标签组合，禁止引入 React / Tailwind / Radix：

| 业务组件 | 职责 | 内部关键原语与状态 |
| --- | --- | --- |
| `<ustc-search-box>` | 首页与顶栏胶囊搜索框 | 隐藏浏览器原生 `-webkit-search-cancel-button`，提供单一自定义清空按钮、`/` 快捷键 `focusInput()` |
| `<ustc-topic-bar>` | Google 风格专题 Tab 与工具筛选条 | `<md-tabs>` + `<md-primary-tab>`、`<md-filter-chip>`、原生 `<select>` 与年份输入 |
| `<ustc-overview-card>` | AI 概览与专题结论卡 | `<md-linear-progress>`、默认 3 条去重引证 + `<md-outlined-button>` 展开、`AI 深度梳理` 按钮 |
| `<ustc-result-list>` | 极简搜索/专题结果流 | `<md-checkbox>` 多选汇总、来源路径、高亮合并 `<mark>`、`报`/`表`/`有新版` 标记 |
| `<ustc-doc-inspector>` | 文档阅读器 + 速读卡 + 局部追问 | `normalizeReading()` 表格与公文宋体排版、PDF.js 本地预览、精确偏移高亮锚点 `scrollIntoView({ block: "center" })` |
| `<ustc-pdf-viewer>` | 原件与 Office 预转 PDF 预览 | 离线 worker、按页画布、适合宽度与缩放、失败时提示下载原件或查看官网 |
| `<ustc-sources-dialog>` | 校内系统入口、收录官网与调试状态 | `<md-dialog>`、默认 `常用系统` + `收录官网` 双页签、按 `dept_type` 筛选与站内筛选 / 官网直达；`引擎状态` 调试页签仅经页脚或 `?debug=1` 激活 |

## 7. Motion & Interaction

- **M3 动效标尺（源自 `material-components/material-web` `v0_192/_md-sys-motion.scss`）**：
  - 全部组件交互过渡收敛至 `theme.css`：短时长 `--md-sys-motion-duration-short2` (`100ms`) / `short3` (`150ms`) / `short4` (`200ms`)，缓动 `--md-sys-motion-easing-standard` (`cubic-bezier(0.2, 0, 0, 1)`)，并在 `@media (prefers-reduced-motion: reduce)` 下自动归零为 `0ms`。
- **反馈优先**：所有按钮、Tab、Chip 均直接使用 `@material/web` 原生水波纹（Ripple）与焦点环；搜索/专题/速读分析加载时展示确定语义的 `<md-linear-progress indeterminate>`，不堆砌花哨入场动画。
- **高效键盘流**：
  - `/`：随时聚焦当前搜索框；
  - `j` / `k`：在结果列表中切换上一条 / 下一条文档；
  - `n` / `Shift+N`：在右侧阅读器非锚点正文的全部 `<mark>` 检索命中点之间循环跳转（焦点位于输入控件或弹框打开时不触发）；
  - `Esc`：逐级退出全宽模式或关闭阅读器（弹框未打开时）。
- **静默切换**：状态反馈写入 `role="status" aria-live="polite"` 区域；无任何后台弹窗、引导蒙层或抢焦点行为。

## 8. Voice & Brand

- **站名统一**：首页、顶栏、页面 `<title>` 统一由 [src/api.ts](src/api.ts) 中的 `APP_NAME` 常量导出（当前为 **科大知道**，英文环境/代号保留 USTC Know）。
- **诚实透明的数字与文案**：
  - 未加筛选：`找到约 {total} 份结果 · 显示前 {n} 份`（专题流：`{topic_label} · 共约 {total} 份结果`）；
  - 启用筛选：`符合筛选的 {hits.length} 份` + 补充 `共约 {total} 份候选`；
  - 无日期：统一写 **日期未注明**（发布日期写 **发布于 YYYY-MM-DD**）；
  - 类型名称全中文：**网页、PDF、Word、Excel、PPT、压缩包**；
- **Google Search 极简文案与去小字原则**：
  - 主画布只保留直接辅助学生下一步决策的信号：来源站点、发布日期、截止状态、`access_note` 访问限制、原件/下载链接。
  - 系统自证型信息（数据快照日期、接口单次返回上限、相似度算法小数、键盘教学如“按 Enter 搜索”）不放在主画布或输入框占位语中，统一删减或收进 `<ustc-sources-dialog>`。
  - 搜索框占位语保持短句（`搜索通知、制度或申请表`），保证 390px 移动端不截断；
  - 报错文案三要素：发生了什么（中文可读）+ 不透传底层英文堆栈 + 下一步操作（主 `重试` 统一用 `<md-filled-tonal-button>` / 切换官网），主检索失败时不叠放重复错误卡。

## 9. Anti-patterns

以下做法明确禁止，其中 1–5 由 `web/scripts/check-ui-guardrails.mjs` 自动拦截：

1. **禁止第二个 CSS 文件**：`web/src/` 下只允许存在 `src/theme.css`。
2. **禁止在 `.ts` 里写死色值**：不得出现 `#hex`、`rgb()`、`rgba()`、`hsl()`、`hsla()`。
3. **禁止回流旧框架**：禁止导入 `react`、`react-dom`、`lucide-react`、`cmdk`、`radix-ui`、`tailwindcss` 等遗留包或新增 `.tsx` 文件。
4. **禁止内联 HTML `style="..."`**：全部样式必须在 Lit `static styles` 中通过 `--md-sys-color-*` 与 `--ustc-*` 变量表达。
5. **禁止手写字号数字**：`src/**/*.ts` 中 `font-size` 必须引用 `--md-sys-typescale-*` 或 `inherit`，禁止任何 `<12px` 字号。
6. **禁止外部字体/图标 CDN**：不依赖 `fonts.googleapis.com` 拉取 Material Symbols 字体，所有图标内联于 [src/lib/icons.ts](src/lib/icons.ts) 以保证校内网与离线测试可用。
7. **禁止模板化装饰与虚假信号**：不使用渐变背景卡片、彩色多色标签边框、emoji 图标、标题上方 ALL-CAPS eyebrow 标签、对扫描件编造正文结论、或在阅读器打开时隐藏左侧来源上下文的强阻断视觉（桌面端保持双栏共存）。
