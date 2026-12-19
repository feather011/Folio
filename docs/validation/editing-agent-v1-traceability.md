# Editing Agent V1 需求追踪

状态以可定位的实现及验证为准；真实模型结果和 TestModel/UI/API 测试分开计数。总计 26 项：26 项完成。INTEGRATION-2 使用真实 Chromium 浏览器直接启动 DeepSeek Run，并完成计划、研究/工具进度、分章节候选预览、确认创建及刷新回读。

| Task | 实现位置 | 验收证据 | 状态 |
| --- | --- | --- | --- |
| CONTENT-1 | `frontend/package.json`, `frontend/src/rich-content.tsx` | 锁定依赖检查、生产构建、许可证记录 | ✅ |
| CONTENT-2 | `frontend/src/rich-content-contract.ts`, `rich-content-version.ts`, fixtures | Vitest 旧格式/未知节点兼容 | ✅ |
| CONTENT-3 | `frontend/src/rich-markdown.tsx`, `editor-schema.tsx` | Vitest + 富内容 Playwright 保存回读 | ✅ |
| CONTENT-4 | `frontend/src/rich-content.tsx`, `rich-content.css` | 恶意/超限 SVG 浏览器断言；节点文字回归断言 | ✅ |
| CONTENT-5 | `frontend/src/rich-content-markdown.ts`, `rich-content.tsx`, `backend/folio/retrieval_chunker.py` | Markdown 与检索单测 | ✅ |
| CONTENT-6 | `frontend/tests/editing-rich-content.spec.ts` | 多界面 Playwright 1 passed；截图见报告 | ✅ |
| EDIT-1 | `backend/folio/run_service.py`, `run_tool_gateway.py` | 权限/目标范围 Pytest，PostgreSQL full suite | ✅ |
| EDIT-2 | `backend/folio/agent_runtime/editing_operations.py`, `frontend/src/editing-anchor.ts` | Unicode、重复 ID、跨块锚点 Vitest/Pytest | ✅ |
| EDIT-3 | `editing_operations.py`, `backend/folio/agent_runtime/tool_adapter.py` | 候选/冲突/正文不变 Pytest | ✅ |
| EDIT-4 | `frontend/src/editing-page-draft.tsx`, `frontend/src/page-editor.tsx` | `evd-prp-preview.spec.ts` 使用真实隔离 API：未保存本地草稿时 Editing 发送按钮禁用且没有 Run 请求；Proposal 接受按钮在保存前禁用 | ✅ |
| EDIT-5 | `backend/folio/proposal_service.py`, `frontend/src/proposal-review.tsx` | Proposal 服务/API 测试；TestModel Runtime Playwright 可生成提案 | ✅ |
| EDIT-6 | `backend/folio/editing_draft_service.py`, `backend/folio/agent_runtime/editing_draft_domain.py` | 刷新、取消、过期及隔离 API/Pytest | ✅ |
| EDIT-7 | `backend/folio/editing_draft_service.py`, `knowledge_tree.py` | 幂等创建、目标复核及事务 API/Pytest | ✅ |
| EDIT-8 | `document_citation_service.py`, `proposal_service.py` | Citation/Revision 事务 Pytest、离线迁移检查 | ✅ |
| EDIT-9 | `evidence_service.py`, `document_citation_service.py` | 来源删除/撤权不泄露服务层测试 | ✅ |
| EDIT-10 | `backend/migrations/versions/0020-0022`, `sqlite_to_postgres.py` | SQLite/PostgreSQL 迁移与一致性回归 | ✅ |
| EDIT-11 | Runtime Editing 服务与 UI | Pytest 全量 656 passed/11 skipped；Vitest 81 passed；官方 Playwright 40 passed、富内容专项 1 passed、EVD/PRP 真实 API 浏览器 1 passed；真实 DeepSeek API 选区、续写、整页改写、分章节构建及新 Page 创建通过；确定性测试覆盖失败注入、权限及并发 | ✅ |
| RESEARCH-1 | `runtime_service.py`, `tool_registry.py` | 默认/关闭联网能力注册、隔离及工具测试 | ✅ |
| RESEARCH-2 | `research_preparation.py`, `research_plans.py` | TestModel 计划显示/自动继续/取消验证 | ✅ |
| RESEARCH-3 | `editing_build.py`, `tool_adapter.py`, `research_strategy.py` | 真实 DeepSeek 在隔离 PostgreSQL 中完成两次章节工具调用、整篇组装及整体验收；证据充分与证据不足安全停止两条路径均完成；预算约束及状态转换有 Pytest 覆盖 | ✅ |
| RESEARCH-4 | `research_tools.py`, `runtime_service.py`, `source_ledger.py` | 结构化状态、Citation 与不足/冲突反馈 Pytest | ✅ |
| RESEARCH-5 | `backend/tests/test_research_preparation.py`, `research_model.py` | TestModel 多状态测试；另有一个 DeepSeek/Ollama/PostgreSQL 真实生成场景 | ✅ |
| INTEGRATION-1 | `document_citation_service.py`, `knowledge_tree.py`, `session_service.py` | `test_document_citations.py` 覆盖普通保存、Revision 恢复、来源永久删除后的 unavailable；`test_proposal_api.py` 现覆盖 Session 删除后接受 Revision 及 Citation 仍可解析（SQLite/PostgreSQL 各 1 passed）；Evidence 服务覆盖内部来源授权/回收；Retrieval/Ollama Worker 回归 6 passed | ✅ |
| INTEGRATION-2 | `frontend/tests/evd-prp-preview.spec.ts`, `editing-rich-content.spec.ts`, `.local/editing-agent-v1-live/integration2-real-browser/` | 浏览器直接驱动 DeepSeek Run `573240ea-3bb9-4734-8408-cbd4573cd6f6`：计划和研究/工具活动可见；候选预览中 KaTeX/Mermaid/Table/Code/Citation 为 1/1/1/3/2；用户确认创建返回 201。刷新后展开目标 Folder、打开 Page，前端重新渲染相同富内容；Citation Resolver 返回 internal 与 external。截图、脱敏 Trace 和隔离 Run/页面记录均保留。Proposal 接受/拒绝由真实隔离 API Playwright 覆盖；草稿取消、确认幂等重放由 SQLite/PostgreSQL API 测试覆盖。较早一次 Run 在 PG 恢复时提交连接超时，未计入通过；探针恢复后成功 Run 完成且只创建一个 Page | ✅ |
| INTEGRATION-3 | 多个 pytest/Vitest/Playwright 配置 | 本轮 Pytest 656 passed/11 skipped；真实 Retrieval/Ollama Worker 专项 6 passed/2 SQLite skips；Vitest 81；官方 Playwright 12 项目 40 passed，三个独立专项各 1 passed；TypeScript/Vite 通过 | ✅ |
| INTEGRATION-4 | `docs/architecture/overview.md`, 本追踪表、验收报告 | 规格对照与事实/未验证状态均记录 | ✅ |

本轮真实模型浏览器旅程与 TestModel/既有 API 测试分开记录；本轮未修改产品代码，也没有重跑此前全量工程回归。

## 全量测试摘要

- Pytest：656 passed，11 skipped；其中 9 项为 SQLite 参数分支不适用的 PostgreSQL 语义/行锁场景，2 项为语义 Retrieval 的 SQLite 分支；PostgreSQL 对应场景及单独启用的真实 Retrieval/Ollama Worker 专项 6 passed、2 skipped（仅 SQLite 分支）。
- Vitest：81 passed。
- Playwright：上次全量官方配置 12 个项目 40 passed；富内容、EVD/PRP 和 `agent-runtime-closed-loop` 三个专项各 1 passed。本轮真实 DeepSeek 浏览器 Run 与刷新回读额外通过 1 次；本轮未重跑全量 Playwright。
- TS/Vite：上次全量回归通过。本轮仅更新验收文档与任务状态，OpenSpec strict 在更新后重新执行。
- 真实 DeepSeek：隔离 PostgreSQL 场景通过直接浏览器提交完成计划、检索/阅读、分章节候选预览、用户确认创建及刷新回读；成功 Run `573240ea-3bb9-4734-8408-cbd4573cd6f6`，Page `9b855653-e66b-4251-bee6-6585e7f79c5e`，版本 1。候选与保存页均渲染数学公式、Mermaid、表格、代码块和两个 Citation，内部与外部来源解析均可用。截图、脱敏 Trace 和结构化记录见 `.local/editing-agent-v1-live/integration2-real-browser/`。另有既有 API 驱动充分/不足研究测试；全量回归统计沿用 2026-12-06 日志，本轮未重复运行。
