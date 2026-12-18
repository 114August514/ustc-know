# 服务接入与访问边界

## 选对入口

- 无私有数据时使用[本机演示](../README.md#本机演示)。它只接受固定虚构快照，允许的文件是配套虚构 PDF 和空白表。问答的授权理由见 [ADR-019](adr/019-demo-reading.md)，配置方法见[演示问答设置](../web/README.md#可选的演示问答)。
- 使用正式投影服务时，先按[数据发布流程](V2_PUBLICATION.md)取得该投影的正式许可和对应回执。默认生成的候选不能直接启动服务。回执摘要可发现内容变化，签发身份与保管仍由操作者负责。不得手改批准字段或复用演示入口处理真实材料。

## 本机私有阅览

仅限有权使用这批资料的操作者在自己电脑上演示。先按[首页](../README.md#本机演示)安装依赖、构建网页，然后在仓库根目录执行下面的命令。

```sh
PYTHONPATH=src uv run --offline --no-sync python scripts/serve_local.py --private
```

打开 [127.0.0.1:8765](http://127.0.0.1:8765/)，搜索“转专业”，点“学院 / 学系”，再点资料助手中的编号核对原句。按 Ctrl+C 停止。该进程只读本机已有的[指定快照和配套工件](../src/ustc_know/api/local.py)，校验失败就退出。没有这些文件请使用虚构演示，勿改指纹或发布回执。

- 首次请求前在临时副本中移除受限正文和部分名单，遮盖常见标识，再同步处理全文索引、摘要与截止日期。首页分别显示收录数与有正文的记录数。搜索还有去重与排除规则，结果数可能更小。
- 不提供公网或局域网服务、校园登录、原件代理或远程问答。受限条目需到原站登录。仅绑定回环地址无法隔离本机的其他进程，请勿反向代理、转发端口或在多人共享主机上运行。
- 网页不保存最近搜索。浏览器仍可能记录访问地址，建议用无痕窗口。自动遮盖无法保证匿名，录屏仅选获准画面，避免名单、联系人和敏感信息。演示不改变真实材料发布或外发许可。

## 接口定义与生成

请求、返回类型、约束与路由由 [FastAPI 和 Pydantic 定义](../src/ustc_know/api/app.py)。使用[生成的 OpenAPI 规范](../web/openapi.json)或本机运行时的 [交互文档](http://127.0.0.1:8000/docs)查询。公共契约变更后，在已安装演示与前端依赖的仓库根目录执行以下命令。

```sh
PYTHONPATH=src uv run --offline --no-sync python scripts/serve_demo.py --openapi web/openapi.json
(cd web && bun run api:types)
git diff -- web/openapi.json web/src/api/schema.d.ts
```

检查并一并提交生成结果。[持续集成](../.github/workflows/ci.yml)会重新生成并核对差异。演示专有的静态资源和表格下载不属于共享接口。

## 保持检索与阅读一致

先读取服务的后端和快照标识，整次检索、翻页、选中文档和引用回查都携带该组合。修改条件后重置分页。收到 409 时放弃旧上下文并重新开始。后端不可用时报告失败，不能切到另一套结果。

专题先对全部匹配文档求交集，再排序、去重和分页。广泛的筛选可能需要多次检索。较新材料的链接只是一条提示。通知的关联表格和文档自身就是空白表是两种关系。核对回答时保留所选顺序，按原文 Unicode 码点区间定位，不能用格式化后的字符位置替代。

## 启动已获批的本地服务

以下示例需要独立审批的投影、索引、知识工件和回执。无授权时只使用上方课程入口。

```sh
uv sync --locked --extra api --extra parsing
uv run --offline --no-sync ustc-know api-serve --backend sqlite \
  --snapshot "$APPROVED_PROJECTION" --index "$SQLITE_INDEX" \
  --knowledge "$KNOWLEDGE" --publication-receipt "$APPROVED_RECEIPT" \
  --host 127.0.0.1 --port 8000
```

使用 HBase 时选择 `--backend hbase`，将索引参数换成 `--endpoint "$HBASE_REST" --table "$HBASE_TABLE"`，检查表提交行属于同一快照。怀疑本地工件变化时使用 `--verify-deep`。其他参数以 `uv run --offline --no-sync ustc-know api-serve --help` 为准。

只能在本机回环地址使用。不要放到局域网或公网反向代理后。这个入口不代理校园身份，不提供真实原件或远程推理。对外服务须另行落实身份、权限、流量和资源限制、隐私日志及传输安全。
