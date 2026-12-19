# AQ-04 工程核验与 AQ-06 质量移交

## 实际调用链

- 普通：`research_preparation.prepare` 不请求分类 → `runtime_service.events` 选择 `ResearchInlineAnswer`，保留 Gateway、预算和授权 → 模型按需检索阅读 → `core_adapter.CoreRun` 解析内联短别名 → `resolve_answer_citations` 构建并核验证据 → 成功 Turn 原子提交。
- 深度：用户明确选择并确认 `ResearchPlan` → 同一 Runtime 在冻结范围使用 `ResearchState` 和现有维度工具 → 停止探索后模型输出正文内联来源 → 相同解析器检查来源与外部摘录 → 服务端依照真实维度状态形成结果并验证所选来源覆盖 → 同一成功 Turn 事务。
- 升级建议是普通消息；不会自动变为计划或新 Run。用户另行选择深度，看到范围和预算并审核计划后才进入后续运行。

深度旧协议要求最终输出重复填写 `outcome`、`assessments`、Citation 列表和位置；新协议为 `text`（含 `[[cite:<本轮别名>]]`）及公开网页所需 `external_quotes`。ResearchState 的缺口、冲突和实际停止状态由服务端处理，不能借此补造引用或证据。实现入口为 `backend/folio/agent_runtime/{runtime_service,core_adapter,final_output,research_strategy}.py`。

## 规格与证据

| 场景 | 确定性验证入口 |
|---|---|
| 多维、补查、冲突与缺口 | `test_research_runtime.py::test_real_domain_research_changes_behavior_with_evidence`，含 `discovery`、`conflict`、`missing` |
| 已读资料跨维度复用 | `test_research_strategy.py::test_a_verified_read_can_support_two_dimensions_without_fabricating_another_read`，及仅搜索来源拒绝用例 |
| 内联、重复、多来源及伪造 | `test_agent_final_output.py::test_inline_research_sources_are_selected_and_positioned_without_model_mapping` 等；深度 Run 中遗漏已评估来源后拒绝并纠正 |
| 外部摘录及截断 | `test_research_web_read_is_assessed_cited_and_persisted_as_external_evidence`，`test_inline_research_public_quote_requires_exact_delivered_excerpt`，`test_inline_research_rejects_quote_outside_delivered_web_excerpt` |
| 动态授权 | PostgreSQL `test_postgresql_research_revocation_during_model_call_denies_commit`，覆盖普通/深度和回收/永久删除 |
| 预算与事务 | `test_soft_budget_can_commit_partial_but_hard_budget_cannot`，`test_research_turn_evidence_failure_rolls_back_all_formal_records` |
| 深度选择、确认、取消、过期 | `frontend/tests/research-agent.spec.ts`，真实 API 和隔离数据库；升级建议另有浏览器测试确认无计划、无自动新 Run |

本轮相关后端重跑：SQLite/PostgreSQL 179 passed、4 skipped；跳过项仅 SQLite 行锁语义，对应 PostgreSQL 分支通过。历史同范围较广回归见 `STAGE-03.md`。浏览器为真实 API 加确定性 TestModel，非真实模型质量评测。OpenSpec 全部严格校验 25 passed。

**阶段结论：**AQ-04 工程实现和确定性验证完成，不等于真实模型的事实、引用语义或效率达标。AQ-02 未完成对照及 AQ-04 同条件质量对照保留在 AQ-06；未使用新付费调用、未更改冻结评测集，也未 Sync 或 Archive。
