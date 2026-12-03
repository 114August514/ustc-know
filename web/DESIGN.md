# DESIGN.md：中科大校内文库

Last updated: 2026-11-27

本文件描述目标设计，具体写法以 `design/demo.tsx` 为准。从现状到目标要做哪些改动、按什么顺序，见 `design/CHANGES.md`。

## 1. 产品与原则

学生在这里查找中科大各官网上的通知、制度、申请表和培养方案，读懂原文，再下载附件或打开官网。这是一个工具界面：判断标准是能不能快速找到并读懂，而不是看起来有没有新意。

- **先看来源，再看内容。** 每条结果先写它属于哪个站点、哪个栏目，再写标题。同名的“培养方案”要能一眼分清是哪个学院的。
- **正文要像原件。** 阅读器用宋体排版，页面导航折叠起来，被拆断的句子接回去。这是整个界面里唯一一处有意做出的风格特点，其他地方都保持安静。
- **让命中位置看得见。** 标题、摘要、正文里的命中统一用一种高亮，相邻的命中合并成一段；阅读器可以在命中之间跳转。
- **数字要如实。** 结果数要和列表实际条数对得上，检索词没命中时直接说出来，扫描件没有文字也直接说出来。
- **只有一种强调色。** USTC 蓝 `--primary` 只用于主操作、选中状态、链接和命中，不新增颜色。

## 2. 文件

| 路径 | 作用 |
| --- | --- |
| `src/theme.css` | 唯一的 CSS 文件，存放全部 token |
| `src/components/ui/*` | shadcn 基础组件，业务代码只用这些组件来组合 |
| `design/demo.tsx` | 目标设计的静态 JSX，可以直接照抄；黑色条带是演示外壳，不要照抄 |
| `design/reading.ts` | 正文整理的参考实现（第 6 节） |
| `design/demo.html`、`design/demo.css` | 演示页的构建产物，可以直接用浏览器打开 |
| `design/before/`、`design/after/` | 现状截图和目标截图 |
| `design/CHANGES.md` | 问题与改动清单（P0 到 P2） |

修改 `demo.tsx` 之后，在 `web/` 下运行：

```bash
./node_modules/.bin/tsc --noEmit -p design/tsconfig.json   # 类型检查
bun design/build-demo.tsx                                   # 生成 demo.html 和 demo.css（tailwind CLI 由 bunx 临时拉取）
```

## 3. Token（`src/theme.css`）

颜色只能通过语义类名使用，TSX 文件里不能出现 `#hex`、`rgb()` 或 `hsl()`。

| Token | 值 | 用途 |
| --- | --- | --- |
| `background` | `#fcfcfc` | 页面底色 |
| `card` | `#ffffff` | 输入框、阅读器纸面 |
| `foreground` | `#141414` | 正文、标题 |
| `muted` / `muted-foreground` | `#f5f5f5` / `#6b6b6b` | 次要底色和次要文字：来源路径、元信息、摘要 |
| `secondary` | `#f0f0f0` | 骨架屏、分组底色 |
| `primary` | `#014da1` | 搜索按钮、链接、命中文字、焦点环 |
| `accent` / `accent-foreground` | `#eef4fb` / `#014da1` | 命中底色、选中的结果、激活的筛选 |
| `border` / `input` | `#e8e8e8` / `#e5e5e5` | 分隔线、输入框描边 |
| `destructive` | `#d4484f` | 只用于请求失败 |

需要修改的一条规则（CHANGES 第 4 条）：

```css
mark { @apply bg-accent text-accent-foreground; }   /* 去掉 rounded-xs px-0.5 */
```

## 4. 字体与字号

- 界面文字用 `font-sans`（Arial 加系统中文黑体）。阅读器的标题、正文和要点整理里的引文用 `font-serif`（宋体：Songti SC 或 Noto Serif CJK SC）。中文公文本来就是宋体，所以只在阅读区换字体。
- 文件 ID、命令行片段之外不用 `font-mono`；数字一律加 `tabular-nums`。
- 不用全大写，不加字距，不在标题上面再加一行小标签。

| 角色 | 类名 |
| --- | --- |
| 首页标题 | `text-2xl md:text-3xl font-bold` |
| 阅读器标题 | `font-serif text-lg font-bold leading-snug` |
| 结果标题 | `text-[15px] font-medium leading-snug` |
| 阅读正文 | `font-serif text-base leading-[1.9]`，最大宽度 `max-w-[38em]` |
| 正文小标题（“一、”） | `font-sans text-[15px] font-semibold` |
| 摘要 | `text-[13.5px] leading-relaxed text-muted-foreground` |
| 要点引文 | `font-serif text-[14.5px] leading-[1.8]` |
| 来源路径、元信息、按钮 | `text-xs` |
| 页脚版权 | `text-[11px]` |

## 5. 布局

- **首页**：保持现状，只把站名统一成“中科大校内文库”。
- **结果页顶栏**：`min-h-14`，左边是校徽和“中科大校内文库”（`md` 以上显示文字），中间是搜索框（`max-w-2xl`），右边是“收录站点 26”（`sm` 以上显示文字）。
- **结果列**：内容区 `mx-auto max-w-[760px]`，从上到下依次是筛选栏、结果工具栏、提示、要点整理、结果列表。
- **分栏**：`lg` 以上打开一份文档时，用 `ResizablePanelGroup` 左右分栏，比例 54% / 46%，最小 34% / 30%。阅读器放在 `bg-muted p-3` 的底板上，纸面是 `rounded-xl border bg-background`。
- **手机**：打开文档后阅读器占满全屏，关闭按钮写“返回列表”；筛选栏改为单行横向滚动。
- **全宽**：阅读器独占主区，按钮从“全宽”变成“还原”。

## 6. 阅读器正文整理

抓取到的网页正文是一行一个文本节点，所以导航、面包屑和被行内标签拆开的半句话都混在里面。阅读器显示前先按下面的规则整理（`design/reading.ts`）。整理只改变显示方式，不修改 `content_text`；阅读器底栏的“查看原始文本”可以切换回原文。

1. 去掉和标题完全相同的行；删掉私用区字符（图标字体留下的方块）。
2. **短行**指不超过 8 个字、不含句中标点、不是落款日期、也不是裸数字的行。连续 4 行以上的短行：
   - 出现在正文开始之前（第一段 20 字以上的段落之前），或者在页脚之后，算作导航，折叠成 `<details>`，标题写“网页导航（N 项）”；
   - 出现在正文中间，一般是表格单元格或名单，用 `flex flex-wrap gap-x-4` 紧凑排列，仍然可见。
3. 以“发布时间：”“来源：”等开头的行显示成小号元信息；冒号后面是空的就删掉整行。
4. “一、”“第二条”这类行显示成小标题。
5. “附件1：”和下一行合起来显示成一个附件链接。
6. 单独一行的日期（如“2026年10月12日”）和它前面不超过 12 字的一行，合起来作为落款，右对齐。
7. 含 Copyright、©、“版权所有”或“邮编”的行算页脚，用 11px 灰字。
8. 其余各行：如果上一段没有以句末标点（。；！？：…”」）结尾，并且本行不是“1.”“（2）”这类列表项，就接到上一段后面；以逗号、句号开头的行一律接上。

已知限制：网页里的表格经过抽取后已经丢掉了行列结构，第 2 条只能保证内容可读，无法还原成表格。根本的解决办法在后端（CHANGES 第 17 条）。

## 7. 组件规范

各组件的 props 接口保持不变，只有 `ResultList` 新增一个可选 prop（见下文）。以下各条只写和现状不同的部分，完整写法见 `design/demo.tsx` 中同名的函数。

### Header.tsx

- 结果页的站名改为“中科大校内文库”；“收录站点”后面加上站点数，写成“收录站点 26”。

### FilterBar.tsx

- 外层容器写成 `-mx-4 flex flex-nowrap items-center gap-1.5 overflow-x-auto px-4 [scrollbar-width:none] md:mx-0 md:flex-wrap md:px-0 [&::-webkit-scrollbar]:hidden`。
- 每个筛选按钮加 `shrink-0 shadow-none`。生效中的筛选用 `border-primary/40 bg-accent text-accent-foreground`，按钮文字换成当前选中的值，例如“PDF 文件”。

### ResultList.tsx

新增 prop：

```ts
synthesisSlot?: ReactNode; // 放在结果工具栏和结果列表之间；App 把 <SynthesisPanel/> 传进来，不再放在 ResultList 外面
```

**工具栏**（`ResultsToolbar`）

- 没有筛选：`找到约 {total} 份`，后面接 `<span className="ml-2">显示前 {n} 份</span>`。
- 有筛选（`hasActiveFilters`）：`<span className="font-medium text-foreground">符合筛选的 {hits.length} 份</span>`，后面接 `<span className="ml-2">关键词共命中约 {total} 份</span>`。

**部分命中提示**（`PartialMatchNote`）

- 计算 `missing = terms.filter(t => !hits.some(h => h.matched_terms?.includes(t)))`。`missing` 不为空时，在列表上方显示 `role="note"`、`rounded-lg bg-muted px-3 py-2 text-xs`：“以下结果都不包含：{missing}。可以检查拼写，或换一个说法再搜。”

**结果条目**（`ResultItem`），从上到下：

1. 左侧放一个 16px 的类型图标（多选模式下换成复选框），后面的内容整体缩进。
2. 来源路径：`站点名 › 栏目`（`text-xs text-muted-foreground truncate`，站点名用 `font-medium text-foreground/80`）。栏目取 `section`，没有就取 `parent_doc.title`；栏目名和站点名相同时省略。
3. 标题：`line-clamp-2`；焦点样式写成 `rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background`。
4. 摘要：`line-clamp-2`。扫描件没有摘要。
5. 元信息行：`flex flex-wrap gap-x-3`，各项之间不插入 `·`。依次是类型中文名、文档类别、`发布于 YYYY-MM-DD` 或“日期未注明”、“有 2026 年新版”（链接）、解析说明（前面放 `ScanText` 图标）、“缺少：~~词~~”。
6. 附件：`rounded-md bg-muted/70 px-2 py-1` 的小块，不加描边；最多显示 4 个，多出的显示“+N 份文件”。
7. 有本地文件的结果，右侧显示“下载”按钮，保持现状。

类型的图标和名称（替换 `formatTypeTag`；`SynthesisPanel` 和 `DocInspector` 也用同一张表）：

| doc_type | 图标 | 名称 |
| --- | --- | --- |
| html | `Globe` | 网页 |
| pdf | `FileText` | PDF |
| doc, docx | `FileType` | Word |
| xls, xlsx | `FileSpreadsheet` | Excel |
| ppt, pptx | `Presentation` | PPT |
| zip | `FileArchive` | 压缩包 |

**高亮**：三个组件统一使用 `demo.tsx` 中的 `highlight(text, terms)`。它把检索词按长度从长到短排序，用正则 `((?:a|b|c)+)` 匹配，这样相邻的命中会合并成同一个 `<mark>`。

**骨架屏**：`Skeleton` 加上 `bg-secondary`（默认颜色在 `#fcfcfc` 底色上几乎看不见），布局和结果条目一致：图标、来源路径、标题、摘要。

### SynthesisPanel.tsx

- 引用先按 `doc_id` 去重，默认显示前 3 条，后面接 `aria-expanded` 按钮“展开其余 N 条”。
- 每条的写法：序号圆点（`size-5 rounded-full bg-background ring-1 ring-border`），标题一行截断，下面是“站点　日期”，再下面是引文（`border-l-2 border-primary/25 pl-3 font-serif`）。
- 外框保持 `rounded-2xl border border-primary/15 bg-accent/25`。

### DocInspector.tsx

- 标题用 `font-serif text-lg font-bold`；下面一行写“站点 › 栏目　发布于 …　大小”。
- 标签栏右侧依次是命中导航和“查看官网”“下载原件”按钮。命中导航写成 `role="group" aria-label="命中位置"`，内容是“第 i / n 处命中”加上一处、下一处两个 `icon-xs` 按钮。当前命中加 `ring-1 ring-primary/40`，并调用 `scrollIntoView({ block: "center" })`。快捷键是 `n` 和 `Shift+N`，焦点在输入框里时不响应。
- 正文按第 6 节整理，样式见 `ReadingBody`。
- 底栏：左边是“来源：站点　收录于 日期”，右边是“查看原始文本”开关。
- 打开 PDF 时，“PDF 原件”标签保持现状。

### 不需要改的组件

`SearchComposer`、`ActionChips`、`CommandPalette`、`SourcesDialog` 按现状保留。

## 8. 文案

- 用户看到的类型名称一律用中文，见第 7 节的表格。
- 日期写成“发布于 2026-10-12”；没有日期写“日期未注明”，不要写“未注明”或“—”。
- 结果数写成“找到约 1,301 份”，有筛选时写“符合筛选的 14 份”。“约”字只用于后端的候选数。
- 出错时，第一行说明发生了什么（“搜索服务没有响应”），第二行原样显示错误信息，第三行告诉用户怎么处理。不写“抱歉”，也不写“出了点问题”。
- 空结果要写明当前生效的筛选条件，并提供“清除筛选”按钮。
- 链接和按钮的文字末尾不加 `→`。

## 9. 组件白名单与库的坑

只用 `lucide-react` 和 `@/components/ui/*` 组合界面。目前已安装：badge、button、checkbox、collapsible、command、dialog、hover-card、input、popover、resizable、scroll-area、select、separator、sheet、skeleton、tabs、tooltip。

- `SelectItem` 不能写 `value=""`。
- `Checkbox` 的 `onCheckedChange` 收到的值是 `boolean | "indeterminate"`，要传 `v === true`。
- `DialogContent` 要给固定高度（`h-[min(82vh,44rem)] flex flex-col`），里面的 `ScrollArea` 写 `min-h-0 flex-1 overflow-hidden`。
- `react-resizable-panels` v4 的尺寸要写成百分比字符串，例如 `"54%"`；直接写数字会被当成像素。
- 打开 `Dialog` 或 `CommandDialog` 时，要暂停或隐藏 PDF `<iframe>`（参照 `modalOverlayOpen`）。
- 原生 `<details>` 可以使用（阅读器的导航折叠就用它）。

## 10. 禁止

由 `bun run lint:ui` 检查：

1. `src/` 下只能有 `theme.css` 一个 CSS 文件。
2. TSX 里不能有颜色字面量。
3. 不能写 `style={{…}}`；运行时计算的尺寸除外，需要在同一行标注 `/* dynamic-style */`。
4. 业务代码里不能直接写 `<dialog>`、`<select>` 或 `type="checkbox"`。

需要人工检查：

5. 元信息之间不插入 `·`；类型名称不用 `uppercase`。
6. 不新增颜色 token，不加渐变、阴影卡片或 emoji。
7. 不新增第二种高亮写法。

## 11. 验收

1. `bun run check`（依次运行 typecheck、lint:ui、build）。
2. 启动 API（`uv run --no-sync uvicorn ustc_search.api:app --port 18000`），在浏览器里按 1440×900 和 390×844 两种尺寸逐屏对照 `design/after/`，用到的查询有：“奖学金 评选”、“转专业 申请表”、“培养方案”加 PDF 筛选、`qwxzv 不存在的东西 zzkq`。
3. 在 390 宽度下确认 `document.documentElement.scrollWidth === innerWidth`。
4. 只用键盘操作：按 Tab 能依次走到每条结果的标题，焦点环清晰可见；在阅读器里按 `n` 能跳到下一处命中。
