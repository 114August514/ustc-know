# 科大知道协作约定

- 从 `main` 建分支，经 PR 合入。遵守[主线与恢复约定](docs/adr/020-v2-main.md)。不强推，不移动或删除 V1 保留标签，不覆盖旧工作区与数据。
- 优先复用成熟组件和服务，先配置组合，再做必要适配。只有能说明实际差距和维护收益时才自研。先保障[课程交付](docs/COURSE_DELIVERY.md)。
- 未经逐项授权不外发真实材料。本机网关转发仍按远程处理。遵守[数据发布边界](docs/V2_PUBLICATION.md)与[演示问答授权](docs/adr/019-demo-reading.md)。不提交密钥、私有语料或原始日志。离线判断与产品请求分离，自动判断不晋级为人工真值。
- Python 使用 uv。按改动范围运行[持续集成检查](.github/workflows/ci.yml)和[浏览器验收](web/README.md)。常规测试不用真实账号、远程推理或正式数据。

## 单一事实来源

同一知识只在一个地方维护，其他地方链接过去。实现、配置和接口以代码与生成结果为准，修改生成源后按现有命令重新生成。README 做介绍和导航，[ADR](docs/adr/README.md) 记录技术决策与取舍，进度查 Git 和 [Issues](https://github.com/114August514/ustc-know/issues)。保留可复核的实验、审计和交付证据。只更新受影响的说明，不另建临时交接或进度副本。

## 前端改动

依次使用 `reference-design-contract` 核对[学生场景和成熟产品](web/design-contract.md)，`frontend-design` 依[界面规范](web/DESIGN.md)设计，`frontend-engineering` 复用组件实现并截图，`impeccable` 对照打磨，`playwright` 复测桌面、窄屏和键盘。按同一材料、查询和视口复拍，记录差异及未覆盖项。
