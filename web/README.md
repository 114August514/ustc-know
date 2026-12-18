# 科大知道 V2 搜索与精读

使用 [V1 实机设计契约](design-contract.md)、[界面规范](DESIGN.md) 和 [后端契约](../docs/V2_API.md)。本机虚构演示为 2026-12-18 的固定快照，9 个虚构来源、27 份材料。网页在本地运行。校内系统菜单中的真实外站仅在用户点击后打开。

## 启动

在项目根目录使用 Python 3.12、uv、Node.js 24 及 Bun 1.4.5。源码首次运行需要安装依赖。提交压缩包已带静态构建，可跳过第二行。

```sh
uv sync --locked --extra api
(cd web && bun install --frozen-lockfile --ignore-scripts && bun run build)
PYTHONPATH=src uv run --offline --no-sync python scripts/serve_demo.py
```

打开 [127.0.0.1:8000](http://127.0.0.1:8000)。服务可用 `--port` 改本机端口。开发热更新另开终端执行 `cd web && bun run dev`，开发服务器只代理本机 8000 端口。

### 可选模型

有演示授权、已有 Qoder 额度与本机兼容入口时，单独安装 `uv sync --locked --extra api --extra llm`。由服务端环境提供 `QODER_API_KEY`，不得发给前端、写入仓库或放入交付包。将启动命令末尾加 `--qoder`。带 AI 标识的操作会把虚构材料和演示问题发送到远程 DeepSeek-Flash，必须由操作者确认问题只含演示内容。普通搜索、阅读、回车提交本地问题均不调用模型。见 [ADR-019](../docs/adr/019-demo-reading.md)。

## 三步演示

1. 不输入关键词，点击“近期截止”，核对日期和引用。切换“年份待核对”和“申请表”，查看空白申请表，可导出一份演示 CSV。
2. 搜索“转专业 申请条件”，使用部门标签、筛选和排序。点击概览引文，右栏定位到原文。搜“学分认定”可打开演示 PDF、缩放、切回提取文本。
3. 打开修订版转专业通知，展开“本文速读”。提问“需要提交哪些材料？”，点击编号核对出处。开启模型时可试“先修课程还在读，可以怎么申请？”。搜“转专业 奖学金”，勾选两份通知后点“汇总所选”，可对比各自的截止时间。

自动概览最多使用当前页六篇不同的可读材料，优先保留通知，排除已提示有较新版本的条目与空白表。手动勾选严格按所选顺序，最多十二篇。制度、培养、办事、科研四项采用固定关键词快捷查询，期限与表单使用专门的专题接口。保留未知状态。当前只有《本科生专业调整与学分认定管理办法》提供虚构演示 PDF，空白表的 CSV 由已校验文本导出。没有开放任意文件路径或真实原件。

## 维护与验收

```sh
PYTHONPATH=src uv run --offline --no-sync python scripts/serve_demo.py --openapi web/openapi.json
(cd web && bun run api:types && bun run check)
(cd web && KNOW_URL=http://127.0.0.1:8000 bun run browser:check)
```

最后一条需运行中的演示服务和本机 Chromium，可用 `CHROME_BIN` 指定浏览器路径。仅对回环地址操作，拦截外发模型请求。临时截图在 `web/output/playwright/`。界面保留快捷键 `/`、`j`、`k`、`n`、`Shift+N` 和 `Esc`。最近查询只保存在同源浏览器，可在首页清空。运行时所有字体、图标、PDF 阅读器与文字选择资源均不依赖外部内容分发网络。
