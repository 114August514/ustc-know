# 界面问题与改动清单

Last updated: 2026-11-27

走查对象：`web/dist`（构建于 2026-11-25 21:34），API 使用 SQLite 后端（HBase 未启动），视口 1440×900 和 390×844。
“现状”截图在 `design/before/`，“目标”截图在 `design/after/`，可照抄的目标写法在 `design/demo.tsx`（构建产物是 `design/demo.html`）。

本清单只描述设计和验收标准，不包含实现。每一项都写明改哪个文件；数据侧的项目标注“后端”。

## P0 结果会误导人

### 1. 加了筛选后结果数不对

- 现状（`before/07-filtered-count.png`）：选了“PDF 文件”后仍然显示“找到约 1,083 份相关文档 · 显示前 14 份”。1,083 是筛选前的候选数，用户会以为还有 1,069 份 PDF 没显示出来。
- 目标：有筛选时写“符合筛选的 14 份”，后面用更浅的颜色补充“关键词共命中约 1,083 份”；没有筛选时保持“找到约 1,301 份 · 显示前 25 份”。
- 文件：`src/components/ResultList.tsx` 的结果工具栏（`hasActiveFilters` 已经传进来了）。
- 验收：选中任意筛选后，第一个数字等于列表实际条数。

### 2. 关键词只命中一部分时没有提示

- 现状（`before/06-partial-match.png`）：搜索 `qwxzv 不存在的东西 zzkq`，结果显示“找到约 177 份”，靠的是“东西”“不”这类零散词命中，页面没有任何说明。
- 目标：如果某个检索词在当前结果的 `matched_terms` 里一次都没出现，就在列表上方加一行提示：“以下结果都不包含：qwxzv、zzkq”。另外，每条结果的元信息行里写出它缺少的词：“缺少：东西”。
- 文件：`ResultList.tsx`。数据已经有了：响应里的 `terms` 和每条结果的 `matched_terms`。
- 验收：上面那个查询能看到提示；“奖学金 评选”这样全部命中的查询不显示提示。

### 3. 网页结果的摘要几乎都是导航栏（后端）

- 现状（`before/08-mobile-results.png`）：网页摘要是从正文开头截取的，于是显示成“首页 院务公开 学院概况 学院简介…”。在“奖学金 评选”的前 6 条里，有 5 条摘要是导航文字。
- 目标：摘要取正文中第一处命中所在的句子，前后各留大约 40 字。跳过与标题完全相同的行，也跳过连续 4 行以上、每行不超过 8 个字的导航块（规则与阅读器的“正文整理”第 2 条相同，见 `DESIGN.md` 第 6 节）。
- 文件：后端生成 `snippet` 的位置（`src/ustc_search/` 下的 snippet 逻辑）。
- 验收：“奖学金 评选”前 6 条的摘要都以正文句子开头，例如“…择优为2023-2025年入学的残疾大学生发放2026年度“交通银行残疾大学生励志奖奖学金”。现将我校评选工作有关事项通知如下。”

## P1 读不清、找不到

### 4. 中文高亮时一个词被拆成几块

- 现状（`before/02-results-reader.png`）：“转专业申请”显示成“转 专业 申请”。原因是每个检索词分别包一层 `<mark>`，而 `theme.css` 里的 `mark` 带 `px-0.5` 内边距。
- 目标：把相邻的命中合并成一个 `<mark>`，并去掉内边距。参考实现是 `design/demo.tsx` 里的 `highlight()`。
- 文件：`src/theme.css`（`mark` 规则），以及 `ResultList.tsx`、`DocInspector.tsx`、`SynthesisPanel.tsx` 里各自的 `highlightTerms`，三处统一成一个函数。

### 5. 标题相同的结果无法区分

- 现状：搜索“培养方案”时，前三条标题都是“培养方案”，分别来自三个学院的栏目页。
- 目标：每条结果在标题上方加一行来源路径：`站点名 › 栏目`。栏目依次取 `section`，没有就取 `parent_doc.title`；附件写成 `站点名 › 附于《父页面标题》`。
- 文件：`ResultList.tsx`。
- 验收：“培养方案”前三条一眼能看出分别属于哪个学院。

### 6. 阅读器正文是逐行堆出来的原始抽取文本

- 现状（`before/09-mobile-reader.png`、`before/02-results-reader.png`）：正文前 20 多行是导航，句子在行内元素处断开（例如“择优为 / 2023-2025年入学 / 的残疾大学生”），表格变成一串 `|`。
- 目标：按 `DESIGN.md` 第 6 节的“正文整理”规则显示：导航块折叠成一行“网页导航（23 项）”，断开的句子合并，“一、二、”这类行显示成小标题，“附件1：”所在行显示成可点击的附件。正文改用宋体（`font-serif`），16px，行高 1.9，每行不超过 38 个字宽。参考实现是 `design/reading.ts`。
- 文件：`DocInspector.tsx` 正文区。整理只改变显示方式，不修改数据；“查看原始文本”开关可以随时显示未整理的原文。

### 7. 阅读器里找不到命中位置

- 目标：在标签栏右侧加命中导航，显示“3 处命中”和上一处、下一处按钮。当前定位到的命中用 `ring-1 ring-primary/40` 标出，并滚动到可见区域。
- 文件：`DocInspector.tsx`。

### 8. 要点整理把结果挤到屏幕外

- 现状（`before/03-synthesis.png`）：要点面板展开 6 条，结果列表被推到首屏以下；第 3、4 条引用的是同一份文档。
- 目标：引用按 `doc_id` 去重；默认只显示前 3 条，下面是“展开其余 3 条”；结果数和操作按钮固定在面板上方。
- 文件：`SynthesisPanel.tsx`、`App.tsx`（调整 `resultsPane` 里两者的顺序）。

### 9. 结果标题获得焦点时几乎看不出来

- 现状：标题按钮写的是 `outline-none focus-visible:underline`，用 Tab 键移动焦点时只出现一条下划线。
- 目标：`rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background`。
- 文件：`ResultList.tsx`、`DocInspector.tsx`（关系列表里的链接按钮）。

## P2 一致性

### 10. 文件类型标签中英混排，而且把标题挤歪

- 现状：“网页 / Word / PDF”是灰色小块，宽度各不相同，标题的起始位置跟着变。
- 目标：类型用左侧固定 16px 宽的图标表示（网页用 `Globe`、PDF 用 `FileText`、Word 用 `FileType`、Excel 用 `FileSpreadsheet`、PPT 用 `Presentation`、压缩包用 `FileArchive`）。文字名称放到元信息行，统一用中文：网页、PDF、Word、Excel、PPT、压缩包。
- 文件：`ResultList.tsx`（`formatTypeTag`）、`SynthesisPanel.tsx`、`DocInspector.tsx` 中的 `uppercase` 类型 Badge。

### 11. 元信息行的分隔方式

- 目标：元信息各项之间用 `gap-x-3` 留出间距，不再插入 `·` 字符；只有来源路径用 `›`，因为它表示上下级关系。

### 12. 结果页顶栏的站名不一致

- 现状：首页叫“中科大校内文库”，结果页叫“校内文库”。
- 目标：两处都叫“中科大校内文库”（`md` 以上显示文字）。
- 文件：`Header.tsx`。

### 13. 手机上的筛选栏折成两行

- 目标：手机上筛选栏改成单行横向滚动：`-mx-4 flex flex-nowrap gap-1.5 overflow-x-auto px-4 md:mx-0 md:flex-wrap md:px-0`，滚动条隐藏。
- 文件：`FilterBar.tsx`。

### 14. “有新版”指向了栏目页（后端）

- 现状：“攀登之星奖学金评选结果公示”的“新版”是“通知公告”栏目页。
- 目标：`newer_version` 只在两份文档的 `doc_kind` 相同并且都不是栏目页（URL 不以 `list.htm`、`list.psp`、`main.htm` 结尾）时才给出。
- 文件：后端的版本关联逻辑。

### 15. 旧的 DESIGN.md 与实际实现不一致

- 已处理：本次重写了 `web/DESIGN.md`，删掉了旧文档里“Morphic 1:1”“检索/要点问答模式切换”“语料计数胶囊”这些实际并不存在的描述。

### 16. 有些标题还是 URL 编码（后端）

- 现状：SQLite 里有一些附件标题是 `%E5%85%B3%E4%BA%8E…pdf` 这种形式（例如信息学院的 3 份扫描件 PDF），在界面上会原样显示。
- 目标：入库时对标题执行一次 `urllib.parse.unquote`；前端不负责解码。
- 文件：后端的爬虫或导出代码。

### 17. 抽取正文时丢掉了段落和表格结构（后端）

- 现状：`content_text` 按文本节点逐行切开，所以句子在 `<span>`、`<a>` 处断开，表格只剩一串单元格。阅读器的正文整理（`DESIGN.md` 第 6 节）只能保证可读，还原不了表格。
- 目标：抽取时按块级元素（`p`、`div`、`li`、`h1-h6`、`tr`）分段；表格每行输出为一行，单元格之间用制表符分隔。做到之后，正文整理里的第 2 条和第 8 条大多不会再被触发。
- 文件：后端的 HTML 解析器。

### 18. 骨架屏几乎看不见

- 现状：`Skeleton` 默认是 `bg-accent`（`#eef4fb`），在 `#fcfcfc` 底色上看不出来。
- 目标：骨架屏一律加 `bg-secondary`，布局和结果条目保持一致（`DESIGN.md` 第 7 节）。
- 文件：`ResultList.tsx`、`SynthesisPanel.tsx`、`DocInspector.tsx`。

## 分派给实现模型

按下表分成 4 组。A 先做，因为 B 和 C 要用到 A 新建的两个共享文件；A 完成后 B、C 可以同时进行；D 是后端，和前端互不依赖。每组只改自己列出的文件。

| 组 | 条目 | 只改这些文件 |
| --- | --- | --- |
| A | 1、2、4、5、9、10、11、12、13、18 | 新建 `src/lib/highlight.tsx`（`highlight`）和 `src/lib/docTypes.ts`（`DOC_TYPES`）；修改 `src/theme.css`（只改 `mark`）、`ResultList.tsx`、`FilterBar.tsx`、`Header.tsx` |
| B | 8 | `SynthesisPanel.tsx`、`App.tsx`（把 `SynthesisPanel` 通过 `synthesisSlot` 传给 `ResultList`） |
| C | 6、7 | 新建 `src/lib/reading.ts`（从 `design/reading.ts` 复制）；修改 `DocInspector.tsx` |
| D | 3、14、16、17 | `../src/ustc_search/` 下的 snippet、版本关联、标题解码和 HTML 解析逻辑 |

前端各组的提示词模板（把 `<组>`、`<条目>`、`<文件>` 换成表中对应的内容）：

```bash
omp --model=<弱模型> -p --no-session --no-lsp --cwd="$PWD" \
  "先读 DESIGN.md、design/CHANGES.md 里的第 <条目> 条、design/demo.tsx、src/theme.css、src/types.ts、src/components/ui/*。
   只修改这些文件：<文件>。className 照抄 design/demo.tsx 中同名函数的写法，props 接口除 DESIGN.md 第 7 节写明的以外不要改。
   完成后运行 bun run check，直到通过为止。"
```

每组完成后要由人检查：按 `DESIGN.md` 第 11 节的验收步骤，逐屏对照 `design/after/`。
