# AQ-05 Curator 任务导向整理：工程验证

## 实际调用链

用户任务和冻结范围进入 `AgentRuntimeService`，由 Pydantic AI 现有循环选择 `inspect_knowledge`、`read_page`、`compare_pages`、`recommend_organization` 或 `stage_curation_plan`。Gateway 执行现有授权和版本检查；工具结果经过模型侧来源别名转换、预算和来源预检后，`CuratorRunCoverage` 记录实际送达内容。成功 Turn 与覆盖摘要在同一事务提交；前端从权威 Artifact 展示方案，由用户确认，`curation_service` 再次校验版本与权限。

## 覆盖及来源边界

- 巡检仅表示服务端执行了结构检查，绝不视为模型阅读正文。结构、节选、完整正文使用不同集合，分别按冻结 Page/Revision 去重，不相加，也不代表模型理解或事实判断质量。
- 工具返回先登记本 Run 调用身份和内容摘要，仅当预算整理之后的最终模型请求中仍完整包含对应返回时才计数；预算拒绝、被省略或截断的结果不计作全文。搜索候选不计入节选覆盖，既有证据资格校验不变。
- 比较返回的实际节选使用 Block、路径、Unicode 范围和 Hash 定位；空节选仅是元数据，同页多个选中片段保留各自定位。模型依旧负责选择证据，身份和授权由服务端验证。
- 原来用户看到“巡检完成”，容易误以为阅读了所有正文；现在分别展示结构检查、节选、全文和候选操作。已确认操作和可用目标来自实际方案状态，不等同于候选；旧历史缺少摘要显示未知。
- 摘要复用 Run 的版本化 `usage_counters`，与成功 Turn 原子写入，失败回滚；旧 Run 没有该标记时不伪造覆盖。未增加表或迁移，也不保存正文或来源身份副本。

示意一个包含 3 页的结构任务：工具原有的 `coverage` 可报告 `inspected_page_count: 3`，但不能推导模型读过 3 篇正文。现在成功 Turn 的用户侧摘要可显示“结构巡检 3/3；节选 0；全文 0；候选操作 0”。这是说明计数关系的示例，不是模型语义质量评分。比较工具的来源从“整页身份”改为实际节选的 Block/文本范围，避免将被截断的剩余内容作为已阅读的证据。

## 工程验证与边界

- 确定性测试覆盖实际 Gateway 和 Pydantic AI FunctionModel/TestModel、预算拒绝、重复读取、不同 Revision、多个节选、旧记录和非法元数据；3、30、60、501 Page 使用隔离数据库测试，巡检上限仍为 500，超出时明确标示部分结果。
- 真实 API 浏览器测试使用隔离数据库与 TestModel：结构巡检、直接方案、确认和刷新回读均通过；确认前不写入知识库。它们不构成真实 Provider 或用户人工验收。
- 来源撤权、版本变更、范围隔离、方案幂等及成功 Turn 回滚沿用现有真实领域与数据库回归。此次新增搜索候选误计入节选的回归先失败后修复；未降低证据或权限校验。
- AQ-06 仍需在另行授权的 Provider 和费用内进行同条件质量与效率评估。模型是否选对资料、结论是否被证据支持、是否高效收敛均不能由覆盖计数或确定性测试证明。

## 实际执行结果

- SQLite 和真实隔离 PostgreSQL 的 Curator、事务、会话与工具回归：274 passed、1 skipped；跳过项是 SQLite 不支持的进程并发分支，相应 PostgreSQL 分支已执行。其后新增的搜索候选误计数回归在修复前失败、修复后单独通过。
- Research、AQ-02 历史与请求预算的 SQLite/PostgreSQL 相关回归 95 passed、4 skipped；跳过的四个是 SQLite 不具备 PostgreSQL 行锁的分支，对应 PostgreSQL 参数分支已执行。最后的 Curator 覆盖定向测试 10 passed、3 skipped；三项因该次命令未设置 PostgreSQL URL，相关 PostgreSQL 用例已包含在前述 274 项回归中。
- Vitest 100 passed；TypeScript 检查与 Vite 生产构建通过，存在既有大 bundle 提示。
- Playwright 使用真实 API、隔离数据库和 TestModel：巡检 1 passed、关系建议 1 passed、方案审核与历史恢复 2 passed。
- 冻结数据和采集器离线检查 16 passed；OpenSpec 严格校验 25 passed。此前一个 PostgreSQL 测试启动命令遗漏默认用户名，产生连接初始化错误后已纠正并完成上述真实 PostgreSQL 回归，不计为通过的测试结果。

`STAGE-01.md` 保留第一切片执行时的真实状态，并非当前总体进度。
