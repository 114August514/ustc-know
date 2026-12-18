# 开发和验证科大知道网页

按[根目录说明](../README.md#本机演示)启动。演示任务见[课程交付说明](../docs/COURSE_DELIVERY.md)。开发时另开终端运行 `cd web && bun run dev`，保留默认后端端口。界面改动先看[参考契约](design-contract.md)与[视觉规范](DESIGN.md)。

## 可选的演示问答

仅在[演示授权](../docs/adr/019-demo-reading.md)范围内使用。需要已有 Qoder 额度、本机兼容入口和服务端环境中的 `QODER_API_KEY`。密钥不进入网页、Git 或演示包。完成前端构建后，在仓库根目录改用以下命令。

```sh
uv sync --locked --extra api --extra llm
PYTHONPATH=src uv run --offline --no-sync python scripts/serve_demo.py --qoder
```

点击 AI 操作会远程发送演示问题及获准文本。`--offline` 只限制 uv 获取依赖。普通回车仍查本地原文。需要彻底关闭模型时，不带 `--qoder` 重启。

## 验证改动

接口发生变化时先按[接口说明](../docs/V2_API.md)重新生成客户端。启动本机演示后，在项目根目录执行以下命令。

```sh
(cd web && bun run check)
(cd web && KNOW_URL=http://127.0.0.1:8000 bun run browser:check)
```

浏览器测试需要 Chromium，可用 `CHROME_BIN` 指定路径。只允许回环地址，阻止模型请求。核对终端退出码、控制台错误与 `web/output/playwright/` 中的真实截图。[界面验收记录](acceptance.md)说明对照方法与限制。
