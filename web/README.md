# 科大知道 V2 搜索与精读

先看[学生任务与参考设计](design-contract.md)、[界面规范](DESIGN.md) 和 [后端契约](../docs/V2_API.md)。本机虚构演示为 2026-12-18 的固定快照，9 个虚构来源、27 份材料。网页在本地运行。校内系统菜单中的真实外站仅在用户点击后打开。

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

1. 首页直接打开临近截止的通知，或点击“近期截止”进入专题。在“筛选”中选择“公共平台”，核对两条通知和原文日期。清除条件后可切换“年份待核对”。在“申请表”打开转专业空白表，可导出演示 CSV。
2. 搜索“转专业”，使用部门标签、筛选和排序。点击资料助手中的编号，在主栏核对原话。在“本科生专业调整与学分认定管理办法”可打开演示 PDF、缩放并切回提取文本。
3. 打开修订版转专业通知，在“问本文”输入“需要提交哪些材料？”。回车查找原文，或在启用模型后点击“AI 提问”。搜“转专业 奖学金”，依次勾选修订版和星桥创新奖学金通知，问两者何时截止。点回答中的编号核对出处，助手保留回答。小屏通过“资料助手”“问本文”和“返回文档”切换。

没有勾选时，助手使用当前页最多六篇不同的可读材料，排除已提示有较新版本的条目，优先通知。只有表格时允许使用表格。手动勾选按所选顺序，最多十二篇。点击份数可管理来源。选择可跨页，改变查询、筛选或排序后重置。推荐问题只填入输入框。制度、培养、办事、科研四项采用固定关键词快捷查询，期限与表单使用专门的专题接口。保留未知状态。当前只有《本科生专业调整与学分认定管理办法》提供虚构演示 PDF，空白表的 CSV 由已校验文本导出。没有开放任意文件路径或真实原件。

## 维护与验收

```sh
PYTHONPATH=src uv run --offline --no-sync python scripts/serve_demo.py --openapi web/openapi.json
(cd web && bun run api:types && bun run check)
(cd web && KNOW_URL=http://127.0.0.1:8000 bun run browser:check)
```

设计选择和截图复查见[参考契约](design-contract.md)与[界面验收记录](acceptance.md)。最后一条需运行中的演示服务和本机 Chromium，可用 `CHROME_BIN` 指定浏览器路径。仅对回环地址操作，拦截外发模型请求。临时截图在 `web/output/playwright/`。界面保留快捷键 `/`、`j`、`k`、`n`、`Shift+N` 和 `Esc`。最近查询只保存在同源浏览器，可在首页清空。运行时所有字体、图标、PDF 阅读器与文字选择资源均不依赖外部内容分发网络。
