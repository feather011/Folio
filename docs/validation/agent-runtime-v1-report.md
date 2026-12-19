# RTM-01 Apply 验证报告

日期：2026-12-01
范围：RTM-01 实施、CTX Snapshot 冻结契约修复及最终真实模型验收；未执行 Sync、Archive、Commit、Push 或 Merge。

## 结果摘要

- Context Snapshot 现冻结 Goal、Instructions、Focus、Scope、搜索策略和 Page/Revision 清单。编辑当前 Context 只改变当前配置版本，不改写已发布 Snapshot；显式 Refresh 才发布新 Snapshot。
- 旧 Snapshot 的新增冻结字段保留为 `NULL`。不能证明历史值的 Snapshot 保持原身份和旧内容，Freshness 标为需处理；Run Admission fail-closed，用户必须显式 Refresh。
- Runtime 从 Session 的冻结运行依据读取所引用 Snapshot 配置，不使用实时 Context Goal/Instructions 补缺。
- RTM-01 tasks 当前为 **38/38 完成**。6.5 已在隔离 PostgreSQL 上以真实 DeepSeek 生成模型完成闭环；本地隔离证据见 `.local/rtm01-final-test/live-6.5-results.json`。

## Context Snapshot 实现

1. Alembic `0014` 为 `context_snapshots` 新增 nullable 的 `goal_snapshot`、`instructions_snapshot`。NULL 是旧 Snapshot 的真实状态，不以当前配置回填。
2. Snapshot v2 指纹包含 Goal/Instructions；Refresh 在 Context 与 Workspace 一致性保护内读取完整配置和资料清单，事务内写入新 Snapshot 并切换 current pointer。
3. 编辑配置只递增当前配置版本。既有 Snapshot 不变，Freshness/Refresh Preview 报告配置差异。
4. `SessionApplicationService.prepare_run_basis` 只接受字段完整的已发布 Snapshot；历史 Snapshot 缺字段时拒绝运行，并要求 Refresh。
5. SQLite → PostgreSQL 离线迁移保留新增列和旧 NULL 语义；迁移不是 Snapshot 回填或 Retrieval 索引回填。

主要实现：`backend/migrations/versions/0014_context_snapshot_configuration.py`、`backend/folio/context_models.py`、`backend/folio/context_service.py`、`backend/folio/session_service.py`、`backend/folio/sqlite_to_postgres.py`。

## Runtime 调用和数据边界

```text
Session UI / assistant-ui
  → authenticated FastAPI Run API
  → Run admission：owner、固定 Context、submission 幂等、active-run fence
  → Session run basis + 完整 Context Snapshot
  → Context Engineering：当前授权、精确 Revision、Focus、历史筛选、完整请求预算、Source Ledger
  → Tool Gateway：服务端注册的知识树/精确读取/独立检索/Evidence 与 Proposal 候选
  → Pydantic AI Core 2.77.0 Agent tool loop
  → fenced source revalidation
  → caller-owned 单事务：Run + Turn + 业务消息/合规模型历史 + Evidence/Citation/Proposal + Retrieval intent
  → 数据库终态事件 + 前端历史刷新
```

Runtime 核心文件位于 `backend/folio/agent_runtime/`：`runtime_service.py` 负责编排；`context_engineering.py`、`request_budget.py`、`source_ledger.py` 负责上下文和来源边界；`tool_registry.py`、`tool_adapter.py` 与 `backend/folio/run_tool_gateway.py` 负责白名单工具和业务服务调用；`core_adapter.py`、`product_stream.py` 适配 Core 与 Folio NDJSON；`run_service.py` 持有 Run fencing、状态和原子成功提交边界。Agent Loop、模型适配和工具循环仍由锁定的 Pydantic AI Core 提供。

长模型/外部调用期间不持有数据库事务。每次调用前后及最终提交前重新检查 Run fence 和来源授权。取消只在 Committing 前生效；数据库提交成功后以数据库状态为准。临时输入进入本次内存上下文；因无法可靠剥离派生内容，带有 transient 的 Turn 保守省略用户/助手正文、native history、Evidence/Citation/Proposal 候选和相关摘要。

## 验证证据

| 项目 | 实际结果 | 说明 |
|---|---|---|
| 后端全量 Pytest（隔离 PostgreSQL + 真实 Ollama + 锁定 tokenizer） | **434 passed、5 skipped、0 failed** | 实际完整命令 `uv run pytest -q`；环境启用 `FOLIO_TEST_REAL_OLLAMA=1`、`FOLIO_TEST_REAL_RETRIEVAL=1`。5 项是只适用于 PostgreSQL 的语义/行锁/进程竞争测试在 SQLite 参数变体上的预期跳过；不是环境缺失导致。新增 DeepSeek 预算用量校准用例后，定向 `test_agent_request_budget.py` + `test_agent_runtime_service.py` 为 **19 passed**。 |
| CTX Snapshot / Context Engineering / Run Admission | SQLite 与 PostgreSQL 变体通过 | 全量套件使用真实隔离 PostgreSQL schema，并覆盖 SQLite 参数变体。 |
| Vitest | **55 passed，17 files** | `npm test` 实际运行。 |
| TypeScript + Vite build | **通过** | `npm run build` 实际执行；Vite 提示主 bundle 约 2.04 MB，超过 500 KB 提醒阈值。 |
| Playwright Runtime 专项 | 3 passed、0 failed | 在隔离 SQLite 和真实 FastAPI 上，闭环覆盖 Research/Editing/Curator、搜索开关、浏览/精确读取、关键词/语义工具注册、Citation、Proposal 持久化 API、刷新恢复；另分别覆盖取消与失败后刷新恢复。使用锁定 Pydantic AI TestModel，不是生成模型供应商验证。每个测试保留独立 Trace 和成功截图，见 `frontend/test-results/rtm-closed-loop/`、`rtm-cancel/`、`rtm-failure/`。 |
| Playwright 全量回归 | **35 passed、0 failed** | `FOLIO_E2E_PORT_SHIFT=100 npm run test:e2e` 实际运行，避免与现存 5197 预览服务冲突；覆盖 Workspace、KB-05、MVP-01.5、Context/Session 和 Runtime。原端口尝试因 5197 已占用而未启动完整套件，未停止占用服务。 |
| Runtime 正常流 Playwright | 通过 | 隔离 SQLite + Pydantic AI TestModel、真实 Run API；普通回复、成功 Turn、刷新恢复。 |
| Runtime 取消 Playwright | 通过 | 隔离 SQLite + TestModel 真实工具循环；取消运行中的工具调用，API 和刷新后的数据库状态均为 cancelled，失败/取消内容不进入正式成功历史。 |
| Ollama / Retrieval Worker | 3 passed | 实际本地 Ollama embedding、真实隔离 PostgreSQL Worker 集成；不是文本生成模型验证。 |
| `openspec validate --all --strict` | **10 passed、0 failed** | 本轮在 38/38 任务更新后重新运行通过。仍有一条 INFO：归档时 `context-workspace` 的增量规格标题与主规格不匹配；按既有边界本轮不 Sync/Archive、不改已验收主规格。 |
| Preview | 前端 5196 返回 200；后端 8022 health 正常 | 使用 `.local/rtm01-acceptance-preview/folio.sqlite3` 隔离数据库，迁移到 Alembic 0014。 |
| 真实生成模型闭环 6.5 | **通过** | DeepSeek `deepseek-flash` Responses API，经 Folio 认证 Run API 完成真实 Context 组装、`search_keywords`、`read_page`、Citation 和成功 Turn 原子提交。真实 Ollama Worker 已索引合成 Page；PostgreSQL 为每次验收创建并销毁独立 schema。3 次模型请求估算/供应商 usage 分别为 1731/934、2203/1321、2604/1606；一条 Citation-Evidence 关联指向本次合成 Page 的确切 Revision。数据见 `.local/rtm01-final-test/live-6.5-results.json`。校准只证明本次请求未超过估算，不保证所有将来请求。 |

浏览器运行中的 BlockNote 仍输出 React `flushSync was called from inside a lifecycle method` Console 警告；本轮没有发现它阻断编辑或浏览器断言，不以忽略警告代替后续调查。

## 规格与测试边界

逐领域核查采用这些实现/测试入口：

- Agent Foundation：`backend/folio/agent_runtime/contracts.py`、`core_adapter.py`；`backend/tests/test_agent_foundation.py`、`test_agent_product_stream.py`。
- Runtime 准入、fencing、取消、终态、幂等和提交：`backend/folio/run_service.py`、`agent_runtime/runtime_service.py`；`test_agent_run_domain.py`、`test_agent_run_admission.py`、`test_agent_run_persistence.py`、`test_agent_runtime_service.py`。
- Context 冻结和请求装配：`context_service.py`、`session_service.py`、`agent_runtime/context_engineering.py`；`test_context_snapshot_freeze.py`、`test_agent_context_engineering.py`、`test_agent_request_budget.py`、`test_agent_history.py`。
- Tool Gateway、Capability 白名单、精确读取和独立检索：`run_tool_gateway.py`、`agent_runtime/tool_registry.py`、`tool_adapter.py`；`test_agent_tool_gateway.py`、`test_agent_tool_registry.py`、`test_agent_retrieval_methods.py`、`test_retrieval_worker_integration.py`。
- Source Ledger、Citation、候选写入及原子提交：`agent_runtime/source_ledger.py`、`final_output.py`、`run_service.py`；`test_agent_source_ledger.py`、`test_agent_final_output.py`、`test_evidence_domain.py`、`test_proposal_domain.py`。
- Session 与持久化：`session_service.py`、`session_model_history.py`；`test_session_domain.py`、`test_session_persistence.py`、`test_session_model_history.py`、`test_agent_run_persistence.py`。
- 浏览器回归：`frontend/tests/agent-runtime.spec.ts`、`agent-runtime-cancel.spec.ts`，以及 Workspace/Context/KB 回归 suites。

逐项 requirement/scenario 到实现与测试套件的核对见 `docs/validation/agent-runtime-v1-traceability.md`。严格校验只证明规格制品有效，不替代该代码追踪。

## 尚未验证与阻塞

- DeepSeek 的本地 tokenizer 预检是保守估算，不是供应商对完整 tokenization 的事前精确保证；运行时以本次实际 usage 校准，未来若实际 usage 超出估算或不可用会 fail-closed。其他 DeepSeek 模型和请求功能组合未验证。
- 未验证托管 PostgreSQL、Supabase、生产负载及跨区域部署；未操作真实用户数据库。
- Playwright 控制台仍会出现 BlockNote/React `flushSync was called from inside a lifecycle method` 警告；本轮 E2E 35 项通过，但该警告尚未单独根因修复。
- OpenSpec 主规格与活动 Change 的 Context delta 尚未同步；严格校验通过，但存在归档标题不匹配 INFO。本轮仅 Apply，不 Sync/Archive。

## 当前任务状态与建议下一步

截至本报告：**38/38 已完成**。当前等待人工验收；不自动 Sync/Archive。

## Git 与服务

- 当前分支 `main`，HEAD `ee49589`；工作区和索引中存在多组此前已存在/持续积累的未提交内容。本轮未执行 Git 写入操作，不提交、不推送、不合并。
- 正确 Folio 预览保持运行：前端 `http://127.0.0.1:5196/`，后端 `http://127.0.0.1:8022/`。
- 本机预览令牌保存在忽略路径 `.local/rtm01-acceptance-preview/preview-access.txt`。

## 2026-12-01 MiniMax Live Provider 尝试补记（历史失败尝试）

用户提供了 MiniMax 凭证并授权运行真实闭环。本次只使用全新隔离 SQLite 数据库和合成资料，配置 `MiniMax-M3.1-Flash`、`https://api.minimax.io/v1`，并通过 Pydantic AI 2.77.0 的 Responses 输入 Token 计数做事前预算。

- 隔离 API 可启动，Run API 返回 HTTP 200；Run 最终状态为 `failed`，没有成功 Turn、Evidence 或 Citation。
- 预算预检请求被 MiniMax 返回 HTTP 401（`ModelAuthenticationError`）。由于预算器 fail-closed，模型生成及工具调用没有发生；因此没有完成真实生成模型端到端验收，也没有证据可把 6.5 标记完成。
- 两次预检均未通过认证。第一次本地 harness 导入路径错误，在调用供应商前退出；随后已修复 harness。失败尝试中 `search_keywords`、`read_page` 调用数为 0，Citation 数为 0。
- 测试上下文仅含合成页面。凭证通过隐藏终端输入，仅在测试进程环境中短暂存在；测试结束后清除，未写入仓库或报告。凭证已在聊天中暴露，建议在 MiniMax 控制台撤销并轮换。
- MiniMax 官方文档确认 M Plan OpenAI-compatible 配置使用该 Base URL/模型，并列有 Responses 输入 Token 估算 endpoint；本次 401 表明当前提供的凭证未被该 endpoint 接受，不能据此推断模型调用或 MiniMax tool-call 兼容已验证。[配置说明](https://platform.minimax.io/docs/m-plan/other-tools) · [输入 Token 估算 API](https://platform.minimax.io/docs/api-reference/responses-input-tokens)
- RTM-01 仍为 **37/38**；6.5 保持阻塞。当前已忽略的隔离 harness 与 SQLite 文件位于 `.local/rtm01-live-20261201/`，没有修改产品代码或此前已有的 Git 改动。

### DeepSeek 后续兼容性探测（该次仅探测，随后已完成真实闭环）

- 官方 DeepSeek 文档确认 `deepseek-flash` 支持 Responses API 和 function tools；实际 `GET /models` 使用用户提供的凭证成功，模型列表包含 `deepseek-flash` 与 `deepseek-v4-pro`。[Responses API](https://api-docs.deepseek.com/guides/responses_api/) · [工具调用](https://api-docs.deepseek.com/guides/tool_calls/)
- 锁定的 Pydantic AI `OpenAIResponsesCounter` 对 `https://api.deepseek.com/responses/input_tokens` 的事前计数探测返回 HTTP 404（`ModelNotFoundError`）。DeepSeek 文档展示的是生成响应后返回 Token Usage，以及一个注明为估算的本地 tokenizer；未找到其可供当前计数器调用的官方事前完整请求计数 endpoint。[Token Usage](https://api-docs.deepseek.com/quick_start/token_usage/)
- 依照 RTM-01 的 fail-closed 预算契约，未调用 DeepSeek 生成接口。没有模型输出、工具调用、Citation 或成功 Turn。故此前 MiniMax 的 401 属于凭证/认证拒绝；DeepSeek 的认证有效，但被预算接口兼容性阻塞。两者都不能据此判断模型质量。
- API Key 仅用于非生成模型列表和合成输入预算探测，未保存到文件或报告。两把凭证都已出现在聊天中，建议撤销并轮换。6.5 仍保持未完成。

## 2026-12-01 请求预算预检边界修复

- 根因：`OpenAIResponsesCounter` 只检查 Core 模型类和 `model_name`，没有验证底层 API 地址是否支持 Core 2.77.0 实际调用的 `/responses/input_tokens`。所以 DeepSeek 作为 OpenAI-compatible Responses Provider 被错误地视为已配置计数能力，直到发起预检网络请求才返回 404。
- 修复：计数器现在只绑定经过验证的官方 OpenAI HTTPS `/v1` endpoint；`AgentRuntimeService.from_environment()` 在服务配置阶段创建并校验计数器。其他兼容地址没有专用且验证过的计数器时，Runtime 保持不可用，Run 准入前返回 503，不写入 Run 记录。前端状态文案改为准确说明缺少已验证的预算预检配置。
- 回归：先运行新增的 DeepSeek-compatible endpoint 回归用例，旧代码下失败（没有拒绝该 provider）；修复后 `uv run pytest tests/test_agent_request_budget.py tests/test_agent_runtime_service.py -q` 为 **12 passed**。覆盖未知兼容端点早期拒绝、拒绝 Run 准入和官方 OpenAI 计数器仍可配置。
- 当时边界：DeepSeek 官方说明 Responses API 在生成响应后返回 usage；离线 tokenizer 的结果为估算值。该次尚未发起生成调用。以下最终验收补记记录后续采用固定 tokenizer、协议余量及实际 usage 校准的真实运行结果。[DeepSeek Token Usage](https://api-docs.deepseek.com/quick_start/token_usage/) · [Responses API](https://api-docs.deepseek.com/api/create-response/)

## 2026-12-01 最终验收补记：6.5 完成

- 用户指示复用已配置的 DeepSeek 凭证；运行进程从环境读取凭证，未输出或写入凭证值。
- 预算路径：`DeepSeekResponsesCounter` 使用锁定的 Pydantic AI Core 2.77.0 Responses 请求构造，对消息、Context、工具 JSON Schema 和协议字段整体序列化后用锁定 DeepSeek V4 tokenizer 估算，并增加 1024 token 协议余量；`RequestBudget` 另保留 2048 输出预留和 512 safety margin。每次 Provider 响应后以 usage 做校准：缺 usage、标记为 unmeasured 或实际超过估算时使计数器失效并阻止成功提交。该策略是经真实调用校准的保守估算，不宣称与供应商 tokenizer 完全等价，也不绕开 fail-closed 行为。
- 真实闭环在隔离 PostgreSQL schema 中完成：真实 Ollama Worker 建立 Qwen3-Embedding-0.6B 1024 维索引；认证 Folio Run API 调用真实 `deepseek-flash`，实际触发 `search_keywords` 与 `read_page`；供应商 usage 低于三次请求的本地估算；最终状态为 `succeeded`，数据库内存在 1 个 Turn、1 个 Evidence、1 个 Citation 和 1 条 Citation-Evidence 关联，关联来源的 Page/Revision 与隔离验收数据完全一致。HTTP API 返回 200，最终 NDJSON 事件为 `run-completed`。运行结束删除隔离 schema；测试容器和本地 Ollama 服务保持运行，预览未被测试服务替换。
- 预算计数器回归：`uv run pytest -q tests/test_agent_request_budget.py tests/test_agent_runtime_service.py` 为 **19 passed**，包含低估、缺失 usage、unmeasured usage 后 fail-closed 的测试。
- 最新后端完整回归在新增上述 5 个校准单测之前为 **434 passed、5 skipped、0 failed**；新增单测随后以定向套件通过。5 个 skip 是 SQLite 参数变体无法验证 PostgreSQL 专属语义。Vitest **55 passed**；Playwright 全量 **35 passed**；TypeScript 与 Vite build 通过；`openspec validate --all --strict` 待本轮任务状态更新后复核。
- 未验证托管数据库/Supabase、生产性能及 DeepSeek 其他模型/协议组合；Folio BlockNote 现有 `flushSync` 控制台警告仍在。未操作真实用户资料、正式数据库或远程服务资源。


## 2026-12-02 授权收口

用户明确确认 RTM-01 人工验收通过，授权 Sync/Archive 并继续 RSA-01。四份 Delta 已同步；Context 标题匹配已修复，保留 Goal/Instructions 及原有三个来源冻结场景。三段超长描述仅作等义压缩，全部场景保留。归档：`openspec/changes/archive/2026-12-02-agent-runtime-v1/`。归档后 `openspec validate --all --strict` 为 11 passed、0 failed。此前报告中的等待验收/标题 INFO 状态由本补记更新；测试、兼容性和已知限制仍按原记录保留，本次不重跑或冒称新增测试。
