# FINAL-03.2C 定向验证记录

2026-12-09。保留 FINAL-03.1 基线和 FINAL-03.2B 原始证据；本轮使用真实 DeepSeek、隔离 PostgreSQL 与 Ollama，未修改冻结题目和 24,000 tokens 硬上限。

## 实施切片

- 请求副本按完整请求估算值，在超出预算时从较旧工具结果开始使用明确的省略标记，保留工具调用/返回身份、当前用户消息、最近工具结果和原始消息。可信计数仍覆盖完整有效请求；放不下继续失败。Research 工具结果预检也使用相同机制。SourceLedger 和原始 Evidence 不因裁剪被修改。
- Proposal 创建时服务端将 Ledger 中全部正式 Page/Revision 去重并绑定，包括目录元数据；模型无需枚举所有身份，元数据不会因此成为 Citation。提交仍重验来源和授权；形成候选后出现新来源会拒绝整个事务。
- 本轮实现分别由 `ec8fa4c`、`1c6b4f4` 提交。没有修改数据模型、RRF 权重或模型预算。

## 六项真实复验

原始记录：`.local/final03/diag03c-59200f72098f4eddb256512b257fd781/`。该目录是隔离合成数据，不随代码提交。此前 03.2B 两个复现目录保持不变。

| 任务 | 03.2B | 本轮 | 本轮请求数 | 本轮已发送请求最高输入估算 |
|---|---|---|---:|---:|
| R01 | 工具结果累计超预算 | Run 正常结束 | 6 | 17,480 |
| R02 | 上轮计划响应修复后预算失败 | 输出 token 上限失败 | 7 | 16,861 |
| R06 | 上轮计划响应修复后预算失败 | Citation 解析 `ValueError` | 8 | 19,340 |
| R08 | 上轮计划响应修复后预算失败 | 模型工具调用不完整 | 5 | 18,893 |
| E01 | Proposal 来源覆盖失败 | Run 正常结束 | 6 | 15,628 |
| C01 | 请求预检超预算 | Run 正常结束 | 7 | 19,124 |

表中输入估算不含另加的 4,096 输出预留与 512 安全余量；成功请求总额均在硬上限内。03.2B 的 R01 拒绝请求输入估算 19,801，加余量为 24,409；C01 为 20,253，加余量为 24,861。失败请求与已发送请求不是同一输入，不能把差值解释为纯裁剪收益。

E01 创建和提交两时点均记录 Ledger 60 个 Page/Revision、候选声明 60 个、差集 0；旧记录是 60 对 1、差集 59。本轮候选没有文档 Citation；目录元数据没有被自动转换成 Citation。R01 历史响应包含 10 条 Citation 记录，尚未逐条核验结论支持度；3 个 `run-completed` 不等于产品质量验收通过。

六次定向任务合计 39 次模型请求，压力费率预算预留 $0.469713，非实际账单。三个 Research 任务仍失败，因此暂不执行完整 24 项评测，也不通过选择成功样本宣称可靠性达标。R02/R06/R08 的新失败原因需单独诊断，不能据此放宽输出限制或 Citation 校验。

## 测试与边界

- `test_agent_request_budget.py` 与 `test_research_strategy.py`：80 passed。包含旧工具结果省略、配对 ID 保留、原始消息不变及无可省略内容时安全失败。
- `test_agent_tool_adapter.py` 与 `test_agent_run_admission.py`：隔离 PostgreSQL 加 SQLite 104 passed、1 skipped；跳过项为原测试条件限制。候选后新增正式来源的专门事务测试：SQLite/PostgreSQL 2 passed；验证拒绝提交、无 Turn 写入。
- `openspec validate --all --strict`：15 passed、0 failed。
- 尚未运行完整 24 任务、全仓工程回归或人工内容质量评分；R01 Citation 的支持度、E01 候选质量与 C01 建议质量仍需检查。
- 截至六项复验，R01/E01/C01 从失败变为成功，R02/R06/R08 仍失败；需要进一步稳定性验证，不能声称六项已可靠改善。

## 03.2C 规格符合性复查（2026-12-10）

| 规格场景 | 证据与边界 |
|---|---|
| 长工具历史有界、配对不变 | `test_bounded_history_preserves_tool_protocol_and_original_messages`；`test_real_core_continues_tool_loop_after_old_result_omitted` 使用真实 Pydantic AI Core 与确定性 FunctionModel 验证工具调用与返回 ID，保留最新结果与原始消息。 |
| 来源和证据不因省略丢失 | 框架级测试核对旧来源仍可形成 Evidence；完整 Run 真实复验与来源权限是分别验证，不能将替身测试称为真实模型验收。 |
| 不可安全放入预算时失败 | `test_bounded_history_fails_when_nonreplaceable_content_exceeds_budget`。完整请求由可信计数器再次检查。 |
| 服务端绑定目录来源 | `test_proposal_automatically_binds_visible_metadata_without_creating_citations`；E01 真实复验创建和提交时均为 60/60、差集 0。 |
| 创建后新增来源 | `test_proposal_rejects_a_formal_source_added_after_candidate_creation`，SQLite 与 PostgreSQL 均通过并验证事务未写入 Turn。 |
| 来源回收、删除或授权拒绝 | 既有 `test_real_api_citation_and_proposal_review_respects_source_lifecycle` 与 `test_proposal_trash_restore_stale_base_accept_reject_and_permanent_clear` 覆盖回收、删除和其他 owner 的访问拒绝；绑定后的元数据使用相同 ProposalSource 存储与检查路径。自动绑定来源在运行中动态撤权的并发场景未单独验证。 |

上述按场景检查设计与实现，没有改变 03.2C 的原评测结论：六项中仍有失败，完整 24 项评测和人工内容质量验收尚未通过。`openspec validate --all --strict` 为 15 项通过。
