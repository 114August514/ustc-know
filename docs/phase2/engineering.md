# 工程验收与独立审计

2026-12-18 · 科大知道 V2 · 架构决策记录 ADR-017

目标是判断离线模型能否在受控条件下提供可核验的相关性建议。代码集成与模型质量准入分开判断。只在 `rewrite/v2` 集成。第一版所在的 `main` 保持在 `0096e5e`。生产请求不加载评测流水线，未移动发布指针。

## 版本与复核凭据

先前的 [#60](https://github.com/114August514/ustc-know/pull/60)、[#62](https://github.com/114August514/ustc-know/pull/62)、[#63](https://github.com/114August514/ustc-know/pull/63)、[#64](https://github.com/114August514/ustc-know/pull/64)、[#65](https://github.com/114August514/ustc-know/pull/65)、[#66](https://github.com/114August514/ustc-know/pull/66) 提供了离线运行凭据、诊断协议、事件和授权、适配器与锚题、实施记录和保守证据诊断。本轮从 `fd8b7f2` 开始。任务见 [#67](https://github.com/114August514/ustc-know/issues/67)，与课程交付 [#7](https://github.com/114August514/ustc-know/issues/7) 分开核销。

| 合并请求 | 审查分支最终提交 | 合并提交 | 本地 unittest / pytest | 持续集成 |
|---|---|---|---:|---|
| [#68](https://github.com/114August514/ustc-know/pull/68) 执行隔离 | [`21564d0`](https://github.com/114August514/ustc-know/commit/21564d08046b988db58713cc6cfb8554bd413884) | [`ed95885`](https://github.com/114August514/ustc-know/commit/ed9588520eea7f3ad499bbca801ab515b75bbff3) | 183 / 189 | [分支](https://github.com/114August514/ustc-know/actions/runs/50225413072) · [主线](https://github.com/114August514/ustc-know/actions/runs/50225898040) |
| [#69](https://github.com/114August514/ustc-know/pull/69) 语义复核 | [`259d098`](https://github.com/114August514/ustc-know/commit/259d098aa6df975ad9ce7eb9d126d50811c6cd98) | [`d74c399`](https://github.com/114August514/ustc-know/commit/d74c39942f91ade38302512a6ef27d373f8fb190) | 224 / 230 | [分支](https://github.com/114August514/ustc-know/actions/runs/50228650780) · [主线](https://github.com/114August514/ustc-know/actions/runs/50228779930) |
| [#70](https://github.com/114August514/ustc-know/pull/70) 合成评测 | [`c7039a8`](https://github.com/114August514/ustc-know/commit/c7039a8963564a49ef2e4605375972d08280f333) | [`e640bd5`](https://github.com/114August514/ustc-know/commit/e640bd597f762965030e3230daa303b219d41511) | 240 / 246 | [分支](https://github.com/114August514/ustc-know/actions/runs/50229067595) · [主线](https://github.com/114August514/ustc-know/actions/runs/50229332072) |
| [#71](https://github.com/114August514/ustc-know/pull/71) 来源与重评分 | [`b218ec2`](https://github.com/114August514/ustc-know/commit/b218ec2b624f316106161b2b9eed9900faa9d1ca) | [`f1b3331`](https://github.com/114August514/ustc-know/commit/f1b3331bdadbb6eab70b7c4790ff06ad7974a0bd) | 268 / 274 | [分支](https://github.com/114August514/ustc-know/actions/runs/50230660239) · [主线](https://github.com/114August514/ustc-know/actions/runs/50230944005) |
| [#72](https://github.com/114August514/ustc-know/pull/72) 模型试验 | [`c6ccdf3`](https://github.com/114August514/ustc-know/commit/c6ccdf37b884a466d99a52f093ab734d09b028a9) | [`8a0a40f`](https://github.com/114August514/ustc-know/commit/8a0a40f32e6a4aba4e8b8dd78a0a3b1a083332e7) | 303 / 309 | [分支](https://github.com/114August514/ustc-know/actions/runs/50233930387) · [主线](https://github.com/114August514/ustc-know/actions/runs/50234089287) |
| [#73](https://github.com/114August514/ustc-know/pull/73) 单对准入 | [`b9b62e6`](https://github.com/114August514/ustc-know/commit/b9b62e6fee228dc50ab1748efed58e89faa4e6df) | [`4957dc9`](https://github.com/114August514/ustc-know/commit/4957dc90a91b9f390341326336c0902e966b3cd2) | 323 / 329 | [分支](https://github.com/114August514/ustc-know/actions/runs/50235977942) · [主线](https://github.com/114August514/ustc-know/actions/runs/50236126573) |

两套本地测试有重叠。表中 #70 使用与当时主线组合后内容一致的副本，评分改动单独测试为 199 / 205。其他行按最终修复版统计。各项均检查差异格式并通过推送、合并请求与合入主线后的检查。GitHub 的常规流程运行合成单元测试，不能替代目标机进程隔离试验。实验提交的 329 项 pytest 另有 308 个子测试及一条已有的 TestClient 收集警告。时间与结果仅表示本次运行记录。

## 哪些问题改变了实现

每条主工作线先在新建的 Astra 上下文中审查设计、固定提交和自造的最小反例，形成结论后再对照原始设计和旧审计。主实现方独立判断、复现并修复，随后按修复提交复验。上下文独立仅降低历史讨论造成的引导。审计来自同一模型家族，不能当成人类复核、异构模型验证或安全认证。

| 发现 | 处理与证据 |
|---|---|
| 旧提议可在同账本换权后复用 | 将授权编号纳入提议与复验。950 毫秒与整秒交接对照中旧提议均被拒，新提议正常通过。授权上界同时考虑失效、撤销和新授权生效。 |
| 大账本拖慢取消、启动阶段缺少清理证据 | 当前执行配置限制账本为 32 KiB，超过上限在解码前拒绝。异步监督器在发送前验证资源组，分块派发、采集、落盘前分别检查，退出后核对整个组。无法证明清理时封锁主管。 |
| 完整引文仍可能误导判断 | 修复身份集合交叉、例外理由不等价、标题更正、未知有效期、遗漏时刻、材料与办理渠道混淆等。宿舍管理员招募无法证明宿舍申请资格，材料提交期限也不能直接覆盖报名期限。最终复核包含另行构造的 39 组对照。 |
| 按引用顺序选反证，漏记失败和派发 | 用事实命题绑定反证目标，固定角色与实质文字，核对顺序变化。独立复测 700 个位置目标。首试、未派发、无有效响应、主动作答与弃判分开。 |
| 仅标题复核也可写入等级，修改元数据可以虚报 Gold | 逐条重放已固定的观察和语义判断。标题或不完整证据不能充当充分复核。单模型结果最高为探索性建议，文件自报的非 Silver 来源单列为未核实。旧记录通过外部摘要走独立的只读归档检查。 |
| 同步写盘失败、审批过期或后补时间 | 将签发、授权、执行起止、观察时间连在一起。写前复核，失败后保留可能已经提交的证据。拒绝过期读取、回拨及换用新视图追认过去的任务。 |
| 空摘要或损坏的回放报告可能触发新执行 | 用显式操作模式区分回放与评分。程序在占用前验证清单、充足有效期和回放报告，重复任务零派发。外部凭据与独占消费约束跨目录有效。 |
| 只看字词的对照组缺少关键字段 | 追加同字段且保留数值的词法对照。固定主比较后不再更换。另测提示注入和礼貌改写，不混入正式分数。 |
| 文件角色误填、读取跨期、移动输出后重试 | 打开文件前检查目录角色，按块复验，使用内存中同一份内容核对快照和数据集。单次审批另在稳定的用户状态目录登记，模拟 16 个并发占用仅 1 个成功。真实材料路径要求语义正面支持，未知不导出等级。 |

## 执行器的现场验收

目标机为 Linux x86-64、Intel Core i7-13700H，14 核、20 个逻辑处理器、约 16 GiB 内存。主机配备 NVIDIA RTX 4060 Laptop 8 GiB，但工作进程没有图形设备访问权限。采用本机中央处理器（CPU）单通道配置，避免将强制超时依赖于模型配合。详见[执行契约](../LOCAL_JUDGE_RUNTIME.md)与[完整故障记录](preflight.json)。

进程使用 Bubblewrap 隔离目录、网络和进程空间。每个任务有独立的用户资源组，最多 12 个任务、256 MiB 内存，限制为一个核心的处理器配额，禁用交换空间。输入上限 280 KiB，输出上限 64 KiB，错误流上限 4 KiB。预设执行 400 毫秒，回收宽限 500 毫秒，主动干预上限 200 毫秒。实际执行配置固定为小型只读分类器，文件上限 1 MiB。初次开发曾因未压缩模型约 1.5 MB 被拒绝，随后使用无损压缩并核对解压后系数完全一致。

最终版本按 23 种情形各 20 次，共 460 次。最长记录为 412.498 毫秒，干预至结束最长 35.396 毫秒。测试脚本要求所有任务回收，启用中途失效的任务没有产出可用判断。

| 场景 | 最长实测 | 验收含义 |
|---|---:|---|
| 派生进程另建会话后卡住 | 412.498 毫秒 | 整个组回收，结果超时 |
| 输入发到一半发生撤权 | 35.396 毫秒 | 干预到停止的上界观测，未派发剩余内容 |
| 模型卡住时撤权 | 12.429 毫秒 | 干预到停止，丢弃结果 |
| 宿主异常退出 | 6.647 毫秒 | 测试工作进程所在资源组已清空 |
| 内存超限、任务数耗尽 | 124.055 / 47.191 毫秒 | 前者失败、后者判为资源超限，均无评分 |

旧的外部预演只监管直接子进程，卡住并撤权的最慢一次约 254 毫秒。新试验还包括整个进程组和不同期限，不能把两次最大值的比值作为系统加速倍数。隔离依赖受信宿主、操作系统和稳定时钟，不能防止特权本地操作者重写记录。未证明其他系统、多机环境、图形处理器、常驻服务和生成式大模型的安全性。

## 最终盲审与方法学复核

复核者先从汇总混淆矩阵重新计算五种模型的四级宏平均 F1，检查分母、各层和三轮重复。随后对照原设计与验收要求，并从独立保管的匿名组级计数重算两项配对差值和区间。两次均接受合成实验的工程证据，拒绝将模型定型、真实材料试点或 Phase 3 标为通过。主对照逐层剔除一类时，剩余七类的分数增量始终为正。次要对照净增 11 个等级与理由同时正确的案例，其中 7 个来自条件例外类，不能把改进外推到所有政策。

复核者没有接触正式留出题、逐条预测、模型权重和真实材料。原始观察到匿名计数的转换以及主机身份仍依赖受信保管方。正式批次不能再次用于选型。新方案必须使用未参与开发的新场景族，保留原门槛并事先约定每类需要实际做出判断的最小覆盖。

## 交付审查新增的反例

独立审查者在固定提交外另做了标题对照。保持通知正文和问题不变，把“通知”换成“本通知已撤销，请勿执行”。原本有 14/20 个主张得到支持，换标题后仍有 14/20 个得到支持。主实现方用相同的 20 组公开改写题原句复现，也验证了停办和替代标题存在同类风险。正文引文正确并不足以否定标题中的撤销声明。这一结果单列于历史版本，后续修复不会改变原实验结果。

## 复核资料

[授权与运行](../AI_JUDGMENT_PIPELINE.md) · [语义复核](../V2_SEMANTIC_REVIEW.md) · [评测设计](../V2_PILOT_BENCHMARK.md) · [单次保管](../PILOT_CUSTODY.md) · [事件及重评分](../V2_PILOT_TRACE.md) · [单对准入](../OPERATOR_PILOT.md)
