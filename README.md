# 科大知道 · USTC Know V2

搜索中科大的校园通知、制度和申请表。阅读时可对照多份资料，点击回答里的出处回到原文。基础检索、阅读和查找原文无需模型。

## 本机演示

准备 Python 3.12、uv、Node.js 24 或更新版本和 Bun。在项目根目录执行以下命令。

```sh
uv sync --locked --extra api
(cd web && bun install --frozen-lockfile --ignore-scripts && bun run build)
PYTHONPATH=src uv run --offline --no-sync python scripts/serve_demo.py
```

打开 [127.0.0.1:8000](http://127.0.0.1:8000/)，搜索“转专业”。默认只使用内置的虚构材料。首次安装需要访问包源。启用演示问答前请读[授权与启动说明](web/README.md)。

已有课程全量数据的操作者可另行启动[本机私有阅览](docs/V2_API.md#本机私有阅览)。

## 项目入口

- [课程演示与提交要求](docs/COURSE_DELIVERY.md) · [界面实测](web/acceptance.md)
- [系统设计](docs/V2_BLUEPRINT.md) · [架构决策](docs/adr/README.md) · [接口与访问边界](docs/V2_API.md)
- [协作约定](AGENTS.md) · [任务与进度](https://github.com/114August514/ustc-know/issues)

V2 的开发主线为 `main`。V1 保留在 [`v1-final`](https://github.com/114August514/ustc-know/tree/v1-final)，[恢复说明](docs/adr/020-v2-main.md)列出核对与回退方法。
