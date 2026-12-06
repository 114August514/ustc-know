# Implementation Handoff：PR #11 合同对齐与 `impeccable` 打磨指南

Last updated: 2026-12-06

> 本轮统一风格整合（基于 `material-components/material-web` + `searxng` `simple` + `Cinnamon/kotaemon` 实读观察与 4 项合约差距收敛）已在 `feat/5-6-google-material-web`（PR #11）全部实现，以下为合并前后的核心参考与验收基线。

## 1. 先读这些文件

1. [web/DESIGN.md](../DESIGN.md)（9 节约束唯一真源）
2. [web/design/design-contract.md](design-contract.md)（参考边界与当前 4 项差距清单）
3. [web/src/theme.css](../src/theme.css)（M3 `#014da1` 变量表）
4. [web/scripts/check-ui-guardrails.mjs](../scripts/check-ui-guardrails.mjs)（自动化护栏）
5. 目标修改文件：[web/src/components/ustc-result-list.ts](../src/components/ustc-result-list.ts)、[web/src/components/ustc-overview-card.ts](../src/components/ustc-overview-card.ts)、[web/src/components/ustc-doc-inspector.ts](../src/components/ustc-doc-inspector.ts)

## 2. 不可违背的绑定规则

- **纯 Google 原生栈**：只允许 `lit` 与 `@material/web` 及原生 HTML/SVG；不得出现 React / Tailwind / Radix 导入或 `.tsx` 文件。
- **零色值字面量 & 零内联 `style=`**：所有颜色必须走 `var(--md-sys-color-*)` 或 `var(--ustc-*)`；仅 `src/theme.css` 允许存放在 `.css` 文件中。
- **离线 SVG 图标**：新增图标统一写入 `src/lib/icons.ts`（Lit `svg`），严禁联网请求 Google Fonts Icon。
- **静态资产**：品牌资产固定引用 `/ustc-logo-side.svg` 与 `/ustc-emblem.png`（位于 `web/public/`）。
- **响应式底线**：`1440×900` 打开文档保持 `52% / 48%` 左右双栏网格；`390×844` 页面宽严格 `<= 390px` 零横向溢出，Shadow DOM 内保留 `box-sizing: border-box`。

## 3. 已落地的统一风格改动清单

1. **[已落地] `theme.css` M3 官方 Shape / Motion 扩展**：补全 `--md-sys-shape-corner-*`、`--md-sys-motion-*`、`--ustc-mark-active-*` 与 `prefers-reduced-motion`，全部 7 个 Lit 组件对齐同一视觉节律。
2. **[已落地] `ustc-result-list.ts` 部分检索词提示 + SearXNG 结构融合 + 去 `·`**：新增 `以下结果均未包含：…` 横幅与单条 `缺少：…`，增加 `3px` 左边缘选中蓝条，修复 Shadow DOM `<mark>` 样式与 `+N 份文件` 按钮边框。
3. **[已落地] `ustc-overview-card.ts` 引用按 `doc_id` 去重 + M3 统一圆角**：抽取模式按 `doc_id` 去重后再取前 3 条与计算展开数量，保持 `byIdx` 全量索引不变。
4. **[已落地] `ustc-doc-inspector.ts` 命中跳转（`n` / `Shift+N`）+ 证据定位清除**：非锚点正文展示 `第 i / n 处命中` 与 `上一处`/`下一处` 按钮，锚点高亮展示 `已定位原文段落` 与 `清除定位` 按钮。

## 4. 验收标准（本轮改完必须全部证明）

1. **构建与护栏**：
   ```bash
   cd web && bun run check && npx -y modern-web-guidance@latest legacy-scan src --json
   ```
   需输出 `UI guardrails OK`、`0` TypeScript 错误、`totalFindings: 0`。
2. **浏览器真实验收**（启动 `uv run --no-sync uvicorn ustc_search.api:app --port 18000` 后测 `1440×900` 与 `390×844`）：
   - `qwxzv 不存在的东西 zzkq`：明确展示「以下结果都不包含」提示，不装作全部命中；
   - `奖学金 评选`：结论卡按 `doc_id` 去重展示且元信息无冗余 `·`；
   - `转专业 申请表`：并行出「检索结论」+「1,301 份」`表` 列表，点击 `[1]` 在右栏打开阅读器，支持速读卡条款跳转、局部追问与全文命中切换；
   - `培养方案` + PDF 筛选：筛选计数行准确显示「符合筛选的 N 份」；
   - 切换 `/api/feed`（如 `近期截止`）直接出结论与 `报` 徽章；`390×844` 全程 `0` 横向溢出、`0` 控制台/HTTP>=400 错误。
3. **最终评审**：跑一轮 `impeccable critique` 检查视觉对比度、信息呼吸感与交互一致性，再合并 PR #11。
