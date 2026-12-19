# RES 容错专项最终完整性核查

日期：2026-12-14。范围：对照原始容错目标核查当前源码与测试；没有付费模型、账户或 Token 计数请求。此报告不改变 AQ 历史质量结论。

## 结论摘要

- 当前具有三级但边界不同的恢复：请求操作级的可证明预发送连接重试；Pydantic AI 原生 Agent Loop 内的有限工具/输出纠错；Run 外围的独立候选部分提交。任意 Agent Loop 崩溃后的 Run 重放与任意 Checkpoint 恢复**没有实现，也不安全**。
- 核查发现一个确定性资源缺口：当普通 Research 的模型请求硬上限低于固定探索上限时，探索可能用尽综合所需的最后一轮；显式内部/外部来源策略还可能在零探索预算时继续强制工具。
- 已以确定性测试补齐：Research 探索最多使用硬请求上限减一；若探索上限为零，就清除强制工具并切换到受完整预算检查的综合请求。资源边界结束时，未满足的内部/外部来源标记为本 Run 已无法继续取得，使最终回答按缺口/部分结果收口。没有增加任何资源硬上限。
- 其余发现是已说明的安全边界或部分实现，没有证据支持安全增加通用 Run 重放，故不引入新恢复框架。

## 三级恢复结构

```mermaid
flowchart TD
  A[BudgetedModel: 每次物理请求完整计数与预检] --> B{失败结果已知且确认未发送?}
  B -- 是: ConnectError / ConnectTimeout --> C[最多两次额外请求]
  C --> D[每次重新检查取消、来源授权、lease/fence、deadline 与同一Run预算]
  B -- 否: 已开始、读写超时、429、额度、5xx、未知 --> E[不盲目重发]
  A --> F[Pydantic AI 原生 Loop]
  F --> G[工具 ModelRetry / 输出 Schema 或引用校验纠错]
  G --> H{有限纠错与原Run硬上限仍允许?}
  H -- 是 --> F
  H -- 否 --> I[Run 安全收口]
  I --> J{存在独立验证通过的 Editing / Curator Artifact?}
  J -- 是 --> K[同一 fence 下原子提交 Turn + Artifact + partial]
  J -- 否 --> L[failed / cancelled / timed_out]
  K --> M[仅报告部分完成; 用户仍须确认写入]
```

## 证据矩阵

| 核心能力 | 状态 | 实际实现与调用链 | 测试证据 / 结果 | 边界及影响 |
|---|---|---|---|---|
| 操作级有限重试 | **部分实现（刻意收窄）** | `request_budget.py::_is_pre_dispatch_connect_failure` → `BudgetedModel.request/request_stream` → `CoreRun.request_guard` → `RunAdmissionService.consume_usage`。仅连接建立失败；最多两次额外尝试；SDK 重试关闭。 | `test_safe_connect_failure_retries_are_each_budgeted`、`test_safe_connect_retry_exhaustion_fails_after_charging_every_attempt`、`test_cancellation_during_provider_recovery_prevents_the_next_dispatch`、`test_unknown_outcome_transport_error_is_not_retried`；所在模块组最终定向回归见下文。 | 读写超时、429、Provider 5xx/错误回执均不自动重试，因为无法可靠证明请求未被受理或计费。Retry-After 未被用于自动重试。减少不确定重复费用和副作用，代价是可恢复的供应商错误也可能结束 Run。 |
| 工具纠错耗尽后的降级/继续 | **部分实现** | `CoreRun` 把有限 `retries` 与 `UsageLimits` 交给 Pydantic AI；工具业务拒绝通过 `ModelRetry`；可恢复不可用、语义不可用和 Research stop 多用结构化结果，模型可改走合法路径。Run 失败后 `runtime_service.py::fail_run` 可独立验证已暂存的单个 Editing/Curator 产物并提交 `partial`。 | `test_stale_malformed_research_assessment_after_freeze_returns_safe_noop`、`test_research_operation_limit_transition_returns_structured_stop_not_retry`、`test_valid_editing_draft_survives_final_request_budget_stop_as_partial`、`test_stream_reports_partial_only_after_durable_candidate_commit`。 | 没有通用“纠错次数耗尽后忽略错误继续”的逻辑。身份、权限、版本或候选格式错误不能被降级为成功；Research 无独立可审核产物时会失败。此边界避免错误数据进入知识库。 |
| 模型输出格式失败恢复 | **部分实现** | Pydantic AI `Agent(retries=...)` + `CoreRun` 的来源/引用/计划输出 validators；模型输出格式错误由原生 Loop 得到有限修正机会。截断 (`OutputTokenLimitExceeded`) 不猜补；失败时执行候选部分提交审查。 | 新增 `test_schema_failure_can_be_corrected_inside_the_bounded_agent_loop`：首次 Citation `source_ids` 形状错误，第二次纠正后成功提交；既有 `test_selection_output_schema_and_atomic_commit[True]` 验证纠正耗尽后合法 Proposal 保留为 `partial`；`test_budget_failures_have_clear_safe_user_messages`。 | 并非任意 JSON 自动修复；输出截断、纠错耗尽或引用不合格仍失败。不会猜测来源或补造 Citation。 |
| Agent Loop 异常后的有限 Run 级恢复 | **未实现任意重启；安全替代已实现** | `product_stream.py::stream_product_run` 捕获异常后核实数据库终态并调用 `fail_run`；已成功提交保持成功，合格候选转 `partial`，否则失败。请求级预发送重试仍位于同一 Loop。 | `test_execution_exception_emits_terminal_failure_without_logging_exception_payload`、`test_valid_editing_draft_survives_final_request_budget_stop_as_partial`、`test_response_loss_after_commit_does_not_relabel_success`。 | 没有从任意 Agent Loop 消息边界自动重启。工具副作用或 Provider 请求可能已完成，整个 Run 重放会重复费用/操作并改变来源上下文。无法证明安全时的行为是失败或部分结果，不是伪造恢复。 |
| 安全消息边界 / Checkpoint | **任意 Checkpoint 未实现** | 运行期间的 Pydantic AI 消息在进程内；成功 Turn 才持久化 `result.new_messages()`。SSE 使用同一 `run_id`、订阅事件缓存和数据库状态回读；进程失效由 lease/fence 收口，Committing 状态与 Turn 对账。 | `test_partial_candidate...`、`test_safe_provider_retry_is_visible_in_the_real_run_stream`、前端 `agent-stream.test.ts` 中断重连用例；运行状态/提交恢复由 `test_agent_run_admission.py` 覆盖。 | 断线重连只是重新订阅，并不恢复模型计算。进程重启后的活跃 Run 按 lease 成为 orphan/timeout；只可识别已提交 Turn，不会恢复旧 fence。未提交的消息上下文不能继续。 |
| 恢复前后资源累计 | **已实现** | `BudgetedModel._check` 每个物理请求重新完整计数；`CoreRun.request_guard` 在发送前持久化扣请求/输入/输出预留；`budgeted_run_tool` 在领域副作用前扣工具调用；Run 数据库存储 deadline、usage counters、fence。 | `test_safe_connect_failure_retries_are_each_budgeted`（三次尝试三次扣账）、`test_safe_connect_retry_exhaustion_fails_after_charging_every_attempt`、`test_durable_tool_budget_rejects_before_gateway_side_effect`、`test_durable_request_budget_rejects_before_model_dispatch`。 | 已使用/预留资源不通过“恢复”重置。未完成任意 Run 重启，所以不存在重启后的继续账本问题。输入 Token 采用估算累计，另记录供应商用量；不宣称估算恒等于真实账单。 |
| 大文档分段与继续读取 | **已实现** | `tool_adapter.py::read_page` → `page_text_segment`：大于工具结果阈值或带 offset 时，每段最多 8,000 Unicode code point；返回 `next_offset`、冻结 Revision、Block 路径、精确 span/hash。下一段重新走 Gateway 授权。 | `test_large_research_page_delivers_bounded_citable_fragment`、`test_large_page_can_continue_with_exact_unicode_source_ranges`、`test_page_segments_preserve_multiple_block_paths_and_stop_at_end`、`test_large_page_continuation_uses_frozen_revision_and_current_authorization`。 | 没有服务端后台自动分页；模型需按 `next_offset` 继续。未交付或预算省略正文不获证据资格。 |
| 上下文不足时整理/安全收口 | **已实现（无法整理则硬失败）** | `BudgetedModel._check` 先计数真实完整请求，然后有限整理章节历史/旧发现索引/旧工具返回，保护证据和完整调用/返回配对；`ResearchState.check_tool_result` 可把大搜索结果降成可重读索引或 `research_stopped` 并转综合。最终重新计数，仍不合预算则 `RequestBudgetExceeded`。 | `test_budgeted_model_counts_and_sends_the_same_transformed_messages`、`test_planned_section_history_is_compacted_only_when_budget_requires_it`、`test_research_soft_budget_reuses_complete_count_when_no_compaction_needed`、`test_research_can_request_next_page_segment_as_distinct_operation`、预算拒绝相关用例。 | 当前请求、最新工具结果及证据保护名单不能静默丢弃。不能安全压缩到硬预算内时停止，不会无限删正文或放宽限制。 |
| 最终综合资源预留 | **已实现；本轮修复低调用上限遗漏** | 每个请求都预留 `reserve_output_tokens + safety_margin_tokens`。Research 在硬请求上限内为综合保留一轮。计划式 Editing 保留现有章节、候选组装和最终审查预留。新增 `ResearchState.exploration_request_limit` 与预算边界来源缺口收口。 | 新增 `test_low_request_cap_reserves_the_final_request_before_forced_research_tools`、`test_single_request_cap_starts_in_synthesis_without_advertising_tools`、`test_single_request_cap_marks_unavailable_required_sources_before_partial_synthesis`；集成 `test_soft_budget_can_commit_partial_but_hard_budget_cannot` 验证软/硬边界。 | 综合时若资料不足，任务仍会诚实标缺口或失败，不把未完成研究说成成功。 |
| 用户可配置资源预算与默认值 | **已实现（本机环境配置）** | `RuntimeResourceLimits.from_environment`；`.env.example` 和 Compose 映射 Token、请求、工具、deadline、费用；运行准入冻结 deadline 和费用上限。默认 65,536 tokens、56 请求、80 工具、35 分钟、$1/Run。 | `test_resource_limits_are_configurable_and_reject_unsafe_bounds`、`test_environment_blocks_paid_provider_without_verified_cost_limit`、`test_paid_provider_cannot_be_enabled_by_environment_without_cost_gate`。 | 预算通过本机 `.env` 配置，没有网站内设置表单。付费 Provider 只有在计费可核验时才允许出站；当前付费门禁仍关闭。 |
| 停止条件与前端诊断展示 | **部分实现** | 后端将预算、截断、超时、Provider 限流/额度/认证、取消、租约及未知错误分类；Research progress 带停止原因；SSE 输出 `recovering`、`partial`、`failed`、`cancelled`。前端 `session-panel.tsx` 显示正在安全重试/部分完成，`research-review.tsx` 显示研究停止进度，`agent-stream.ts` 将安全失败分类给出提示。 | `test_safe_provider_retry_is_visible_in_the_real_run_stream`、`test_safe_failure_validation_summary...`、前端 `agent-stream.test.ts` / `research-review.test.tsx`；本次前端 26 tests passed。 | UI 展示的是用户可理解的状态和安全提示，不展示脱敏后台诊断的全部字段、详细资源账本或栈摘要；诊断日志用于本机排查。 |

## 关键源码入口

| 责任 | 调用位置 |
|---|---|
| 连接失败分类、完整请求 Token 检查、两次额外安全重试 | [`request_budget.py`](../../backend/folio/agent_runtime/request_budget.py#L37)、[`BudgetedModel._check`](../../backend/folio/agent_runtime/request_budget.py#L572)、[`request` / `request_stream`](../../backend/folio/agent_runtime/request_budget.py#L715) |
| Pydantic AI Agent Loop、工具与输出 Retry、Run usage guard | [`CoreRun` 请求 guard 与 UsageLimits](../../backend/folio/agent_runtime/core_adapter.py#L151)、[`CoreRun.agent.run`](../../backend/folio/agent_runtime/core_adapter.py#L264) |
| 探索预算、停止转换、最终输出契约 | [`ResearchState` 限额与转综合](../../backend/folio/agent_runtime/research_strategy.py#L191)、[`prepare_next_model_request`](../../backend/folio/agent_runtime/research_strategy.py#L480)、[`_close_required_sources_at_budget_boundary`](../../backend/folio/agent_runtime/research_strategy.py#L532)、[`validate_output`](../../backend/folio/agent_runtime/research_strategy.py#L539)、[`before_model_request`](../../backend/folio/agent_runtime/research_strategy.py#L617) |
| 工具预算与页面分段 | [`tool_adapter.read_page`](../../backend/folio/agent_runtime/tool_adapter.py#L491)、[`page_text_segment`](../../backend/folio/run_tool_gateway.py#L365) |
| Run 失败后的候选验证、部分提交和用户确认边界 | [`runtime_service.fail_run`](../../backend/folio/agent_runtime/runtime_service.py#L715)、[`persist_valid_partial_candidate`](../../backend/folio/agent_runtime/runtime_service.py#L727)、[`RunService.commit_partial_run`](../../backend/folio/run_service.py#L565) |
| SSE 断开与重订阅、显式取消 | [`stream_product_run`](../../backend/folio/agent_runtime/product_stream.py#L148)、[`RunSubscriptions.subscribe`](../../backend/folio/agent_runtime/run_subscriptions.py#L37)、[`RuntimeService.cancel`](../../backend/folio/agent_runtime/runtime_service.py#L839) |
| 前端恢复、部分结果及停止状态 | [`session-panel.tsx`](../../frontend/src/session-panel.tsx#L181)、[`agent-stream.ts`](../../frontend/src/agent-stream.ts#L94)、[`research-review.tsx`](../../frontend/src/research-review.tsx#L4) |

## 本轮修复：请求硬上限下的综合预留

复现方式：直接把 `ResearchState.max_model_requests` 设为 1 或 2，且保留 `max_exploration_requests=8`。修复前，`prepare_next_model_request` 优先强制执行来源工具；1 次请求也会暴露搜索工具，2 次时可能把唯一剩余请求继续用于探索。现有运行时测试将探索上限设为 0，确认软预算可进入综合，而硬预算仍拒绝。零探索边界还会关闭本 Run 已不能继续满足的强制来源动作，最终校验会将缺少的来源保留为 gap，而不会陷入最后一轮无效工具纠错。

修复后核心逻辑：

```python
@property
def exploration_request_limit(self):
    return min(self.max_exploration_requests, max(0, self.max_model_requests - 1))

if self.exploration_request_limit == 0:
    self._close_required_sources_at_budget_boundary()
    self.forced_internal_tool = None
    self.forced_external_action = None
    self.synthesize('exploration_budget')
    return

if remaining <= 1:
    self._close_required_sources_at_budget_boundary()
    self.forced_internal_tool = None
    self.forced_external_action = None
    self.stop_before_next_request = None
    self.synthesize('exploration_budget')
    return
```

`_close_required_sources_at_budget_boundary` 仅在原 Run 已无探索请求空间时标记尚未验证的必需来源不可继续读取；`validate_output` 仍检查 `complete()`，并把未验证的来源写入 gap。它不会创建来源、改变证据资格或把部分结果转成完整结果。

计划式构建原有的章节、候选及最终检查预算预留保持不变；本轮新增修复只调整普通 Research 的低请求硬上限处理。账本硬上限、取消和授权预检不变。

变更位置：[research_strategy.py](../../backend/folio/agent_runtime/research_strategy.py)、[test_research_strategy.py](../../backend/tests/test_research_strategy.py)、[test_editing_output_contract.py](../../backend/tests/test_editing_output_contract.py)。规格新增了请求数不足时为综合保留请求的验收场景。

## 失败传播与安全恢复时序

```text
请求计数 -> 来源/取消/lease预检 -> 持久化扣同Run资源 -> Provider
   |                                                   |
   | ConnectError/ConnectTimeout (确认未dispatch)       | read/write/429/5xx/unknown
   +-> 最多2次附加尝试，每次重复完整预检和扣账          +-> 不重发，传播至Run收口

工具/输出校验错误 -> Pydantic AI RetryPrompt/ModelRetry -> 有界原生Loop
                                             | 纠错耗尽/硬预算/期限
                                             v
                         独立校验一个已暂存的编辑/整理Artifact
                           |通过，同fence事务提交 -> partial
                           |不通过/无产物      -> failed

SSE断开 -> 只分离订阅 -> 原执行者继续 -> 同Run授权订阅事件/数据库状态
进程丢失 -> lease到期 -> fence检查 -> 已提交Turn对账或 orphan/timeout
```

SSE 连接中断不会创建新 Run；用户显式 Abort 会调用取消。数据库 Committing 阶段的响应丢失由 Turn 与 Run 状态对账，不能重复提交。任意模型执行中断没有可恢复 checkpoint，因此不会重放已完成工具或重新读取旧授权来源。

## 验证与限制

- 最新最终代码全仓后端回归：`.venv\Scripts\python.exe -m pytest tests -q -rs`，`759 passed, 321 skipped`，289.55 秒，退出码 0。该全仓结果原先未包含 PostgreSQL 参数分支；本轮下列 PostgreSQL 定向补验已补足直接相关的预算、部分提交、账本、事务、lease/fence 与取消竞争路径。其余跳过项仍主要是需显式启用的 Ollama/Tokenizer 集成及未纳入本次定向范围的 PostgreSQL 测试。
- 修改前专项基线：七个相关后端模块 `271 passed, 50 skipped`；50 项因 `FOLIO_TEST_POSTGRES_URL` 未设置跳过，包含显式 PostgreSQL 锁、事务和并发分支。SQLite 对应的确定性路径通过；本轮没有把 PostgreSQL 分支宣称为通过。
- 前端恢复/运行状态测试：`agent-stream.test.ts`、`research-review.test.tsx` 共 `26 passed`。
- 请求预算及输出回归定向：`test_research_strategy.py`、`test_editing_output_contract.py` 已纳入上述最终全仓通过结果；变更前后的单项运行分别证明了新增阶段预算与 Schema 纠错路径。零探索预算集成回归如上。
- OpenSpec 最新全库严格校验：`openspec validate --all --strict`，26 passed、0 failed；RES change 单独严格校验亦通过。
- `git diff --check` 通过（仅报告 Git 的 LF/CRLF 工作副本提示，无空白错误）。本轮生产代码变化只触及 Research 的内存阶段预算策略，不改数据库 schema、Run 持久化状态、权限、来源账本、事务或前端。
- 没有发起付费模型、账户或 Token 计数请求。真实 Provider 的故障语义不由 FunctionModel 测试证明。
- 本地预算通过 `.env` 配置；没有网站内预算 UI。计价不可靠时禁止付费出站。
- 已保留用户先前工作区改动。审计新增/修复文件之外的改动不得混入本地收口提交。

## 最终 PostgreSQL 定向补验（2026-12-14）

为避免触碰现有用户数据库，本次使用本机已缓存的 `pgvector/pgvector:pg18` 创建无挂载、无命名数据卷的临时 PostgreSQL 18.7 容器；测试 URL 仅存在于当前 PowerShell 进程。测试 fixture 为每个 PostgreSQL 用例创建随机隔离 schema，并在 teardown 时删除该 schema。容器内预装 `vector 0.8.7` 与 `pg_trgm 1.6`；测试结束后仅停止本次创建的临时容器。现有容器、数据库和卷未修改。

最终定向命令分两组执行：

1. Research 软/硬预算部分提交、Run 累计请求与 Token 账本、lease 续期 fence、取消权限与提交竞争、晚到状态拒绝、硬预算在工具/模型派发前拒绝，以及低请求上限预留综合：**21 passed**（SQLite 与 PostgreSQL 参数实例及无数据库纯状态测试）。
2. 成功 Turn 原子事务与幂等重放、提交响应丢失、已过期 Committing Run 与 Turn 对账、无 Turn 安全失败、持久化候选后才报告 `run-partial`，以及模型调用期间撤权拒绝提交：**18 passed, 4 skipped**。4 项跳过是同一撤权测试的 SQLite 参数分支；该测试明确要求 PostgreSQL 行锁，PostgreSQL 的普通/深度研究及回收/永久删除分支均通过。

合计 **39 passed, 4 skipped**。第一次启动测试库后，迁移因测试库尚未预装 `vector` 和 `pg_trgm` 而失败；按项目约定仅在临时数据库 `public` 安装这两个扩展，再运行最终命令。扩展初始化失败不是产品测试失败，也没有修改迁移或生产代码。

本次实际 PG 覆盖确认：资源扣账失败不会进入模型/工具副作用；同一 Run 的请求、Token 和工具用量持续累计且受 fence 保护；软预算可在满足合法产物条件时进入 `partial`，硬预算不会被伪装为部分成功；Run 与 Turn 原子提交、响应丢失幂等回读、取消与提交竞争均维持终态和 fence 规则；来源在模型调用期间被撤权后不能提交。此补验不代表全仓所有 PostgreSQL 测试均已运行。
