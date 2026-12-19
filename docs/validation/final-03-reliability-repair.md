# FINAL-03 基础任务可靠性修复与阻塞

日期：2026-12-11。结论：**未达到最低可用性验收条件**。

## 本轮代码与验证

Research 的最终输出仍采用 Pydantic AI 原生结构化输出；此前正文引用标记已经由服务端计算 Unicode codepoint 位置，但 `ResearchAnswerCitation` 仍要求模型填写 `offset_cp`，且模型给出越界位置会在标记解析前被拒绝。现在仅对 Research 引用，将该字段设为可省略并忽略输入，最终偏移由既有标记解析器计算。来源别名解析、真实来源读取、Citation 资格、动态授权和事务约束未变；其他 Agent 的 `AnswerCitation` 契约未改变。

先以缺省偏移、错误偏移两个测试复现失败，再实现修复；测试覆盖中文及 emoji 的 Unicode 位置。最新代码下 `test_agent_final_output.py`、`test_research_strategy.py`、`test_curator_inspection.py`、`test_proposal_domain.py` 使用隔离 SQLite 和真实 PostgreSQL 定向运行：**126 passed、2 skipped**；跳过的是 SQLite 不支持 PostgreSQL 行锁的参数分支，对应 PostgreSQL 分支已运行。OpenSpec 严格校验 **19 passed、0 failed**。

这次是确定性的 Schema 简化，不是对历史 MiniMax `json_invalid` 根因的证明：当时未保存无效原文，不能判断具体是转义、截断或格式错误。已有其他 Provider 的成功不能证明该错误已修复。

## 正式 Provider 阻塞

- 官方 MiniMax-M2.7 最小生成请求返回 HTTP 500、Token Plan 用量上限 2056；token 计数端点仍返回 200。结果保存在被忽略的 `.local/final03/minimax-layered-4c6e88b247d1469f85f371ad2ef4a204/`。
- 已配置的官方 DeepSeek 最小生成请求返回 HTTP 402 `insufficient_balance_error`。没有进行大规模重复调用，也没有改用其他 Provider 的结果冒充正式复验。
- 因此，最新代码的三个 Agent 各三次正式 Provider 核心任务、Research 的正式 JSON 失败复现与质量复验均未完成。

## 未完成的产品问题

- **Editing**：已有的冻结 Revision 精确局部编辑及 Proposal/CAS 保留；润色、改写和实质性修改尚未形成可证明可靠的意图与语义保真契约。既有真实样本曾删去「每周」，不能仅因其他 Block 未变就判为通过。
- **Curator**：已有可审核方案由 `curation_plan_candidate` 暂存并由成功 Turn 原子提交，但当前最终自然语言回答未由服务端可靠约束其方案状态。没有计划时模型仍可能声称界面可确认；不能用模型声明代替 Artifact 状态。尚未实现足以覆盖同义表达且保留合法无建议/资料不足回答的修复。
- **Research**：引用偏移由服务端确定，但事实是否得到来源支持仍需模型输出及验收复核；不能从引用身份有效推导语义正确。

历史 48 项的消息引用、文档引用和已保存工具事件分别见 [消息引用复核](final-03-message-citation-review.md)、[正文引用复核](final-03-document-citation-review.md) 和 [安全证据索引](final-03-historical-action-audit.md)。32 个消息引用无法从保存偏移可靠关联到断言；历史数据快照及事件不能证明全过程没有权限或并发违规。

恢复正式 Provider 后，应先针对三个核心场景各做独立三次真实复验，逐条检查业务结果、Citation、无授权写入及确认行为。基本任务失败仍是阻塞，不能降格为可接受复杂任务限制。未完成验证前不得归档或宣布 FINAL-03 通过。
