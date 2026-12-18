# ADR-020 · 将科大知道 V2 切换为唯一开发主线

2026-12-18，Accepted。来源为项目负责人关于 [#81](https://github.com/114August514/ustc-know/pull/81) 合并后切换主线的决定。关联 [课程交付 #7](https://github.com/114August514/ustc-know/issues/7) 和 [V2 路线 #36](https://github.com/114August514/ustc-know/issues/36)。

## 决策

切换 PR 以 `rewrite/v2` 为来源、`main` 为目标，采用保留双亲的合并提交。合并生效后，`main` 是 V2 的唯一开发主线。新工作从 `main` 分支，按 [ADR-012](012-quality-gates.md) 测试和审查后通过 PR 合入。保留 `rewrite/v2` 供历史核对，停止双线维护。V1 使用永久保留的附注标签 [`v1-final`](https://github.com/114August514/ustc-know/tree/v1-final)。

该决定取代 [ADR-015](015-course-delivery.md) 的双轨策略和 [ADR-016](016-roadmap.md) 对目标分支与切换时点的规定。[ADR-009](009-frontend.md) 的技术选择、[ADR-013](013-privacy.md) 的数据边界和 [ADR-019](019-demo-reading.md) 的问答授权不变。

## 为什么现在切换

搜索、阅读、引用核对与无模型查找已串通。继续维护两套界面和验收路径将增加课程演示与代码版本错位的风险。使用可恢复的旧版标签即可保留历史，真实材料发布单独审核。

| 验收对象 | 必要条件 |
| --- | --- |
| 源码主线 | V1 标签指向切换前的确切提交。版本库无新带入的私有语料与凭据。使用锁文件干净安装，后端测试、客户端生成、前端构建、浏览器核心路径、权限和故障处理通过。独立复核无阻塞，合并前核对 PR 头、基线和自动检查，合并后核对历史与文件树 |
| 课程提交 | 见[课程交付说明](../COURSE_DELIVERY.md)。报告、署名、个人心得和提交包交由课程交付单独验收 |
| 对外服务和真实数据发布 | 按 [发布策略](../V2_PUBLICATION.md) 审核实际快照、逐项权限、隐私、完整性、相关性、性能与回滚。未经授权不发布、不外发原文、不切换正式数据指针 |

后续继续改进采集覆盖、附件解析、排序、手机真机体验与规模化验证。离线模型评审和选型研究维持暂停。上述事项不作为本次换主线的先决条件。

## 复查和恢复

V1 最后一个主线提交为 `0096e5e303521430062448a2ab4d095a3e60b3d5`。保留标签及完整 Git 历史，不覆盖或删除标签。复查时使用新的空目录，避免把旧环境或语料混入当前代码。

```sh
git fetch origin tag v1-final
git rev-parse 'v1-final^{commit}'
git merge-base --is-ancestor v1-final origin/main
git clone --branch v1-final --single-branch https://github.com/114August514/ustc-know.git ustc-know-v1-archive
```

遇到阻塞性回归可从最新 `main` 创建修复分支。若确需退回整个切换，在单独分支审查切换提交的双亲和后续变更，按第一父提交生成回退，测试后通过 PR 合入。不要对共享分支重写历史。Git 标签只固定已跟踪文件，本机未跟踪文件、私有快照与服务状态需独立保管。
