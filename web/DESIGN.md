# DESIGN.md：中科大校内文库（Google Material Design 3 原生架构）

Last updated: 2026-12-06

## 1. 设计与架构定位

本前端基于纯 Google 原生 Web 技术栈（**Vite + TypeScript + Lit 3 + `@material/web`**）构建，结合 Google Search / AI Overview 与 Chrome Side Panel 交互习惯，并以中国科学技术大学主题蓝（**USTC Blue `#014da1`**）作为 Material Design 3（M3）统一种子色。

### 核心视觉原则
1. **色调表面层级替代重边框**：画布使用 `#ffffff`（`surface`），AI 专题结论卡与右侧阅读器外底板使用 `#f0f4f9`（`surface-container`），筛选展开条使用 `#f8f9fa`（`surface-container-low`），依靠柔和色阶而不是硬边框划分信息结构。
2. **单一强调用色与明确对比度**：全站所有主按钮、选中 Tab 指示条、链接与原文高亮统一使用 `#014da1`（`--md-sys-color-primary`）及配对容器色 `#d8e2ff`（`--md-sys-color-primary-container`）。
3. **Google Search 极简结果流**：每条检索结果呈现「来源图标 + 站点 › 栏目 + 日期 → `1.125rem` 蓝色主标题 + 克制的 `报`/`表`/`有新版` 标记 → 抽取的截止时间提示 → 两行摘要 → 浅灰附件胶囊」。
4. **公文原件阅读区 + 速读辅助**：右侧文档阅读器保持宋体（`--ustc-font-serif`）排版与 `normalizeReading()` 段落梳理，顶部内置可折叠「本文速读卡」（核心条款一键锚点定位）与单文档「针对本文提问」局部追问。

## 2. Token 与文件规范

| 路径 | 职责 |
| --- | --- |
| `src/theme.css` | 唯一的全局 CSS 文件，存放 M3 `--md-sys-color-*` 与 `--ustc-*` Token |
| `src/components/ustc-*.ts` | 基于 Lit Shadow DOM 与 `@material/web` 的业务 Web Components |
| `src/lib/*` | 离线 SVG 图标、正文整理（`reading.ts`）、匹配高亮（`highlight.ts`） |
| `scripts/check-ui-guardrails.mjs` | UI 护栏校验（单一 CSS、禁止组件内色值字面量、禁止遗留 React/Tailwind 导入与内联 `style=`） |

## 3. 验收标准

```bash
cd web
bun install --frozen-lockfile
bun run check
npx -y modern-web-guidance@latest legacy-scan src --json
```
- 桌面端（`1440×900`）：首页呈现极简 Google 搜索居中入口与 7 个免搜直达 Chip；结果页顶部使用 `<md-tabs>` 切换 7 类专题及「工具」筛选栏，搜索默认并行输出「检索结论」与「官方信源列表」；点击引用角标或文档标题在右侧分栏打开阅读器与速读卡。
- 移动端（`390×844`）：`document.documentElement.scrollWidth === window.innerWidth`，顶部 Tab 与工具栏局内横向滚动，点开文档切换全屏阅读器并支持「返回列表」。
