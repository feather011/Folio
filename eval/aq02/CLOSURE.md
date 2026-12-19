# AQ-02 工程收口与 AQ-06 移交

2026-12-12，用户确认工程收口并授权将原任务 3.5、4.5 的真实模型质量对照移交 AQ-06。收口前状态为 20/22，原始任务文字及未完成原因见 OpenSpec `tasks.md` 第 6 节和 Git 历史。

## 结论

- 工程实施完成。会话原生消息按本轮增量保存，按完整 Turn 选择历史，旧版本包不重放；来源绑定续问须重新授权和读取。
- 五种 Editing 冻结范围贯穿准备、准入、工具注册、候选和用户确认。权限、Revision、事务与幂等沿现有边界验证。
- 确定性验证通过。真实模型质量提升未验证，历史基线仅为观察性，未取得可严格配对的真实样本。
- 原 3.5 的受影响历史开发题对照移交 `aq-06-integration-evaluation` 1.1。原 4.5 的受影响 Editing 开发题对照移交 1.2。AQ-06 承担最终留出和三 Agent 质量验收。未执行的实验不得标为通过。

## 实施和测试追踪

| 事项 | 主要入口与证据 |
|---|---|
| 增量、旧包与完整轮 | `backend/folio/agent_runtime/runtime_service.py`、`session_model_history.py`、`agent_runtime/request_budget.py`；`test_aq02_history.py`、`test_session_model_history.py`、`test_agent_history.py` |
| 续问和当前授权 | `backend/folio/run_history.py`、`run_tool_gateway.py`；`test_aq02_history.py`、`test_agent_tool_gateway.py` |
| 编辑范围及候选 | `session_service.py`、`run_service.py`、`agent_runtime/tool_adapter.py`；`test_aq02_scope.py`、`test_proposal_domain.py` |
| 前端交互 | `frontend/src/session-panel.tsx`；隔离真实 API、确定性 TestModel 的 `folio-v2.spec.ts` 覆盖范围切换、拒绝、接受、版本冲突及刷新 |

AQ-03 后再次执行隔离 SQLite 和 PostgreSQL 定向回归，53 passed、2 skipped。两项跳过为 SQLite 不提供 PostgreSQL 行锁语义，对应 PostgreSQL 分支通过。AQ-03 另有 370 passed、2 skipped 的来源、预算和 AQ-02 相关批次，以及 55 passed、1 skipped 的 Gateway、Run 准入和历史批次。批次重叠，不合计。前端 Vitest 98 passed，工作台 Playwright 1 passed。浏览器使用确定性模型，不能证明真实模型质量。

原观察性基线、账本、失败和采样限制详见 `STAGE-02.md`。`manifest.json`、`RUBRIC.md`、`QUALITY-TARGETS.md` 保持冻结。原基线供应商未提供不可变构建号；后续条件不满足严格配对时只能报告观察值。新增付费实验须另行授权。
