# FINAL-03 基础可靠性复验（2026-12-12）

结论：**不通过**。已修复两处正式模型真实输出的结构兼容缺陷，但 Research 和 Curator 未达到三次稳定完成与质量验收；Editing 的三个样例合格不证明通用语义保真。保留全部失败，不 Sync 或 Archive。

## 真实 Provider 与数据

官方 MiniMax-M2.7 的最小真实请求已恢复，隔离 PostgreSQL 新建 schema，三篇冻结合成 Page 经真实 Ollama 索引 3/3 就绪。总费用保守预留上限保持用户授权的 $20，预留不是账单。此前官方 DeepSeek 仍返回余额不足。OpenCode Go [官方说明](https://opencode.ai/docs/console/go/)将其定位于典型编码 Agent 流量，未确认 Folio 非编码任务许可，本次正式验收未使用 Go。

## 已修复的确定性问题

- 首次 Research 复验失败后，脱敏形状显示模型将 `source_ids`、`limitations` 输出成仅含 `item` 的对象。服务端仅展开这一明确形状，不猜测来源；未知来源、额外字段、过长列表依然拒绝。Research 定向测试 94 passed，提交 `3f47fc7`。
- Curator 首次复验两次失败于整理操作的 `source_ids` 同类形状。仅展开单一 `item`，UUID、数量、重复来源和后续授权校验继续执行。隔离 SQLite/PostgreSQL Curator 定向测试 55 passed，提交 `166891c`。
- 运行内建议工具明确返回建议仅在 Run 内及当前是否有暂存方案；前端不再把普通运行内建议标记为待审核方案。该修改不能保证模型最终回答不会虚报方案状态，提交 `4187e3b`。

## 正式 MiniMax 结果

在 `3f47fc7` 的三次 Research 复验：一次失败、两次正常结束。失败的最终 JSON 在第 588 字符处达到结束但缺少分隔符；对应请求未观察到达到 4096 输出 Token 上限，尚不能判断来源是模型生成不完整还是适配层流传输。第二次回答将「浇水日碰上降雨则跳过」标为推论，原文不直接支持；第三次正确回答每周频率与雨后不额外浇水。引用对应冻结的浇水与交接页面。**不满足三次业务合格**，不能宣称 JSON 问题已修复。

同一代码的三次 Editing 均生成待审核局部 Proposal，候选保留每周二、周五、早晨与雨后不额外浇水；数据库比较确认其他 Block 及目标 Block ID、属性不变。它们是三个合成样例，不证明任意润色不会改变事实，也未建立润色、改写和实质修改的可靠服务端语义保真约束。未在这批复验中确认执行提案。

`166891c` 的三次 Curator 复验：两次失败，一次生成 5 项待审核操作；隔离数据库核对方案实际存在且未执行。失败还包括模型未提供标签操作的添加/移除方向及最终引用结构不合法，系统没有默认执行方向或放宽来源验证。最终自然语言与 Artifact 状态的服务端一致性仍未得到完整保证，**不满足三次稳定通过**。

原始脱敏运行与费用记录在 Git 忽略的 `.local/final03/4d00f97ee15049e08511f3c8f403a9e6/`、`.local/final03/core-minimax-retest-*` 和 `.local/final03/core-minimax-curator-repair*`；不包含真实业务资料。后一次 Curator 修改没有改变既有 Research/Editing 代码，但上述结果不是最后 HEAD 上的完整九次重跑。

## 既有证据和剩余事项

[消息引用复核](final-03-message-citation-review.md)、[正文引用复核](final-03-document-citation-review.md) 和 [历史安全证据索引](final-03-historical-action-audit.md) 保留 48 项原始结果；32 个消息 Citation 的开头偏移不能可靠绑定相邻断言，不能记为通过。已有数据库快照与工具事件不能证明历史全过程无权限或并发违规。

正式复验未通过，仍须解决 Research 不完整 JSON 与事实推断、Editing 意图和语义保真、Curator 最终回答与真实方案状态一致性。不可把结构兼容、正常 Run 终态或样例表现当作总体通过。通过后才可进行人工验收，不得提前归档。

## 最终代码回归

`166891c` 代码版本的后端全量回归使用隔离 PostgreSQL、真实 Ollama 和 Worker：**881 passed、11 skipped**，11 项为 SQLite 不支持 PostgreSQL 专有行锁或向量语义的分支，相应 PostgreSQL 分支已运行。完整记录在 `.local/final03/full-regression-20261212-final.txt`。前端 Vitest **96 passed**，TypeScript/Vite 构建通过，保留大 bundle 告警。OpenSpec strict **19 passed、0 failed**。这些工程回归均不替代真实模型质量验收。

## 后续协议修复与官方模型复验

- `a476478`：当运行中不存在整理方案时，服务端拒绝若干明确声称方案已暂存或可确认的回答；允许资料不足和没有建议的回答。该有限文本匹配并不能穷举自然语言表达，不能视为所有虚假声明均已被证明不可出现。
- `31b2a43`：整理工具提供明确的添加、移除标签语义，再由服务端转换为现有操作；方向冲突仍拒绝，用户确认及权限检查不变。
- `8629a9f`：证据候选工具接受本 Run 的短来源别名并由账本确定性解析；未知别名和没有正文证据资格的来源仍被拒绝。SQLite/PostgreSQL 定向测试 86 passed；整理领域定向测试 56 passed。

官方 MiniMax-M2.7 对同一合成基础问题各运行三次（隔离 PostgreSQL、真实 Ollama）：Research 三次均产生包含引用的回答，主要结论符合浇水页面；逐项对照引用锚点与证据记录，浇水结论指向浇水页面，补充内容对应值班及育苗页面。第三次计划准备失败后采用显式直接执行，不能视为完整计划路径稳定。Curator 一次完成并产生待审核方案，另两次在最终输出阶段失败：一次 Citation 来源列表未满足 Schema，另一次记录不完整 JSON。三次均保留在 `.local/final03/protocol-r2-*`。正常终态不是质量验收；Curator 未达到三次稳定通过。

不完整 JSON 的记录显示在输入末尾发生解析错误，未证明是模型截断还是传输问题；不能借助自动补全猜测缺失引用。上述局部修复不能宣称已解决该问题。最终输出对方案存在性的有限规则也仍有覆盖边界，因此本轮仍**不通过**，不进入归档。

最新代码 `8629a9f` 的全量后端测试结果为 **884 passed、11 skipped、1 failed**，使用隔离 PostgreSQL、真实 Ollama 和 Worker。失败为 `test_real_ollama_worker_and_semantic_gateway[postgresql]`：第二次页面索引更新后 Worker 返回空而非 succeeded；独立重跑该测试 1 passed，但根因未查明，单次重跑不能抹去全量失败。11 项跳过均为 SQLite 不支持的 PostgreSQL 向量或锁语义参数分支。日志位于 `.local/final03/full-regression-protocol-final.txt`，含本地隔离数据库连接信息，必须保持忽略且不得公开。

同一代码的前端 Vitest **96 passed**、TypeScript/Vite 构建通过（保留大 bundle 告警）；OpenSpec 严格校验 **19 passed、0 failed**。这些结果不消除后端失败或 Curator 真实验收阻塞。

## 后续方案入口与 Worker 诊断

`839a3c4` 修复了工具返回候选、成功事务尚未提交时就显示审核按钮的问题：运行内提示仅表示候选已准备，审核入口从已持久化方案 API 获取。定向 Playwright 两项通过，覆盖确认前无写入、用户确认、刷新和回读；该浏览器测试使用确定性测试模型，不能作为真实模型质量验收。前端 Vitest 97 passed，构建通过。

该界面修复并未替代服务端最终回答状态规则。无方案时自然语言“这三项方案现在等待你审核”仍可绕过现有有限匹配规则；服务端权威状态与自由文本不一致仍是阻塞，不得称为已修复。

`34ae097` 为真实 Ollama 索引测试添加失败时的任务状态诊断。隔离 PostgreSQL 上重复 12 次均通过，不能由此推断此前失败原因或抹除全量失败。MiniMax 原始执行记录显示错误出现在 Pydantic AI 最终输出验证，流已结束且有用量记录，但现有数据无法分辨模型生成不完整、供应商响应缺片或 SDK 处理问题；未通过猜补 JSON 解决。

包含上述修改的最新后端全量回归为 **884 passed、11 skipped、1 failed**（`.local/final03/full-regression-authoritative-plan.txt`）。失败项目是 `test_worker_heartbeats_while_embedding_exceeds_original_lease[postgresql]`，三次尝试均返回 `lease_lost`；该测试使用 150 毫秒租约，随后单项重复五次通过，但尚无足够证据区分执行调度延迟与产品心跳缺陷，不能据此宣称已修复。此结果与上一次全量的 Worker 返回空是两个不同的失败记录。前端 97 项通过；OpenSpec 严格校验 19 passed、0 failed。
