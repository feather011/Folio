# RSA-01 任务与验收证据追踪

## RSA-01 最终复核补充（2026-12-03）

本节覆盖并取代本文此前记录的暂时性 Docker、Ollama 模型缺失及 7.3 阻塞状态。详细执行数据见 `research-agent-v1-report.md` 的“最终收尾结果”。

| OpenSpec 任务 | 当前证据 | 状态 |
|---|---|---|
| 7.1 定向与数据库验收 | 确定性 TestModel、SQLite、真实 PostgreSQL、真实 Ollama Worker 和 Research 定向用例；见最终报告 | 完成 |
| 7.2 全量回归 | Pytest 489 passed / 5 skipped / 0 failed；Vitest 59 passed；Playwright 38 passed；TS/Vite 通过；OpenSpec 11 passed | 完成，跳过项已逐项解释 |
| 7.3 真实 Provider 闭环 | DeepSeek + PostgreSQL + Ollama/Qwen3；充分、缺口、冲突三场景均 `passed=true`，有真实检索、来源/Citation 和成功 Turn 证据 | 完成 |
| 7.4 需求追踪 | 30 项任务均映射到实现、测试或集成证据；已知限制仍保留 | 完成 |

最终任务状态：**30/30**。本轮未 Sync、Archive、Commit、Push 或 Merge；等待用户验收和后续授权。

日期：2026-12-03。RSA-01 当前 29/30 项任务有实施及对应自动化验收证据；唯一阻塞为锁定 Ollama 模型无法下载，Change 保持 active。

“已有证据”表示该任务实现和至少一类对应测试已有实测支持；不自动等同于最终验收完成。凡标为阻塞的任务，必须在恢复真实 PostgreSQL 后补测，不能以 SQLite/TestModel 的结果替代。

| 任务 | 代码/规格证据 | 已有实测证据 | 状态 / 尚缺 |
|---|---|---|---|
| 1.1 前置条件与授权收口 | RTM 归档记录、RSA OpenSpec | RTM 授权后 Sync/Archive；strict 11 项通过 | 完成 |
| 1.2 计划触发优先级与回退 | `agent_runtime/research_plans.py`, `research_preparation.py` | 原生 TestModel 计划/直接/歧义分类与失败回退；计划专项先前 PG/SQLite 20 项通过 | 完成 |
| 1.3 计划与冻结运行基础契约 | `research_preparation.py`, `run_service.py` | 所有者、Session、basis、policy、并发准入及 API 专项 | 完成；最终全套 PG 需在 7.1 重跑 |
| 2.1 有界准备且不创建 Run | `research_preparation.py` | TestModel/API 断言准备期无 Run、lease 或历史写入；TTL/并发限制 | 完成 |
| 2.2 计划句柄完整绑定 | `research_plans.py`, `research_preparation.py` | 篡改、跨 owner/Session/request、过期和 basis 变化拒绝测试 | 完成 |
| 2.3 确认/编辑/跳过与准入 CAS | `research_preparation.py`, `run_service.py` | 幂等确认、失败保留计划、原子 basis guard、编辑和跳过测试 | 完成 |
| 2.4 计划确定性场景 | `tests/test_research_plans.py`, `test_research_preparation.py` | 原生 TestModel/API 专项通过；最新 Playwright 研究计划编辑/确认/跳过通过 | 完成 |
| 3.1 有界内存 ResearchState | `agent_runtime/research_strategy.py` | 来源身份、状态转换、重复检索、冲突/缺口及预算策略测试；最新策略套件 8 passed | 完成 |
| 3.2 Core 原生执行接入 | `agent_runtime/core_adapter.py`, `research_tools.py` | 锁定 Core TestModel 工具调用/结构化输出/validator 专项；Research Runtime 专项 | 完成 |
| 3.3 模式搜索开关隔离 | `tool_registry.py`, `research_tools.py` | 搜索能力注册策略、禁用路径及既有 Editing/Curator 策略测试 | 完成 |
| 3.4 研究策略与既有模式区分 | `test_research_runtime.py`, Runtime suites | 充分、缺口、冲突、新维度确定性场景；闭环及 Research Playwright 3 项通过 | 完成；最终 PostgreSQL 定向回归仍由 7.1 覆盖 |
| 4.1 目标检索及冻结/当前版本一致性 | `research_tools.py`, `run_tool_gateway.py::_require_frozen_scope` | 全量 PostgreSQL/SQLite Pytest 通过；`test_research_runtime.py` 16 项通过；Tool Gateway/检索方式定向测试通过，覆盖范围完整性及版本不一致拒绝 | 完成；真实 Ollama 请求另由 7.3 验收 |
| 4.2 只将真实搜索/精读加入状态 | `research_tools.py`, `source_ledger.py`, `research_strategy.py` | 无来源、未经授权来源、非真实操作和重复来源拒绝测试 | 完成 |
| 4.3 结构化覆盖/质量/冲突判断 | `research_strategy.py` | 原生 TestModel 评估测试；不按资料数判充分、冲突需不同 Page/Revision；真实模型发现文字过严后加入安全规范化和服务端保留 gaps | 完成 |
| 4.4 按证据差异进行迭代 | `tests/research_model.py`, `test_research_runtime.py` | 确定性充分/缺口/冲突/新维度场景会产生不同搜索与停止行为；最新 3 项 Research Playwright 通过 | 完成；真实模型三类结果由 7.3 独立验收 |
| 4.5 探索预算与合成保留 | `research_strategy.py`, `request_budget.py` | 完整请求与工具结果累计预算；软探索额度部分报告、硬预算拒绝；SQLite 已通过 | 完成实现；最终 PG 变体在 7.1 待复跑 |
| 5.1 终态和停止原因 | `research_strategy.py`, `runtime_service.py` | complete/partial/failure/cancel 分离；Runtime 取消/失败 E2E 通过 | 完成 |
| 5.2 简洁回答与研究简报 | `research_strategy.py` | 充分/缺口/冲突输出与来源、推断、限制区别测试；DeepSeek 充分和缺口最终实现单例曾通过 | 完成；全三类最终模型复核见 7.3 |
| 5.3 真 Citation 与来源解析 | `source_ledger.py`, `final_output.py`, Evidence commit | TestModel/Research Playwright 刷新后 Citation 指向实际 Revision；真实 DeepSeek 充分/缺口 Citation 曾通过 | 完成实现；最终真实 PG/Worker/Citation 集成复核见 7.3 |
| 5.4 独立 Editing Proposal handoff | `research_service.py`, `run_service.py`, `runtime_service.py` | 单独 Editing Run、来源及 target/base 重验、Pending Proposal；无直接写入/Research Proposal 工具；浏览器流程通过 | 完成实现；PostgreSQL/原子提交全量重跑见 5.5、7.1 |
| 5.5 Turn/Evidence/Citation 事务故障回滚 | `session_service.py`, `test_research_runtime.py` | 全量 Pytest 中 SQLite 与真实 PostgreSQL 的故障注入测试均通过，断言正式 Turn/消息/Evidence/Citation 原子回滚 | 完成 |
| 6.1 真实且安全的 NDJSON 研究事件 | `product_stream.py`, `research_strategy.py` | allowlist、顺序、Run 关联及无原始参数/受限正文事件测试 | 完成 |
| 6.2 计划审阅 UI | `research-review.tsx`, `agent-stream.ts` | Playwright 编辑/确认/跳过/失效计划；Vitest 状态解析通过 | 完成 |
| 6.3 研究进度、引用、保存 UI | `session-panel.tsx`, `research-save.tsx`, `session-evidence.tsx` | Research Playwright 3 项通过；proposal query invalidation 已修复并复验 | 完成 |
| 6.4 前端状态测试 | `research-review.test.tsx`, `agent-stream.test.ts` | Vitest 本轮 59 passed | 完成 |
| 6.5 真实 Folio API 浏览器覆盖 | `frontend/tests/research-agent.spec.ts` | 真实 FastAPI、隔离 SQLite、确定性 Core TestModel 的 3 项 Research 流程通过；非 Mock API | 完成界面/API合同覆盖；不等价于 PG/DeepSeek 验收 |
| 7.1 定向全数据路径测试 | Research suites + PG integration fixtures | `uv run pytest -q`：483 passed、9 skipped；显式启用隔离 PostgreSQL，锁定 tokenizer fixture；Research Runtime PostgreSQL/SQLite 定向套件 16 passed；Gateway/检索定向套件 8 passed、5 skipped（说明见下） | 完成；真实 Ollama/Provider 路径由 7.3 单独验收 |
| 7.2 全量工程回归 | Pytest/Vitest/Playwright/TS/Vite/OpenSpec | Pytest 483 passed/9 skipped；Vitest 59 passed；Playwright 38 passed；`npm run build` 含 TypeScript 检查通过；OpenSpec strict 11 passed/0 failed | 完成；9 个后端跳过项包括显式 opt-in 的真实 Ollama/Retrieval、SQLite 不执行 PostgreSQL 专用测试等；不计作真实 Provider 通过 |
| 7.3 真实 Provider 闭环 | `.local/rsa01/live-*` 隔离脚本及运行证据 | 锁定 DeepSeek 的充分证据和缺口场景曾在最终策略修正后成功；Ollama 本轮真实 embed 1024 维归一化通过 | **未完成**：冲突场景未最终完成；三类需在恢复 PG/Worker 后统一复核真实引用和 Turn |
| 7.4 全需求逐场景核对 | 本矩阵、RSA spec/tasks、实施报告 | 已核对 30 项任务和 Research/Agent Governance 场景；EVD-01、PRP-01、RTM-01 的归档前置状态已核实 | 完成；矩阵保留 7.3 的真实 Provider 阻塞和其他已知限制 |

## 当前整体浏览器结果解释

此前逐项目 Playwright 记录为 37 passed、1 failed。下方 2026-12-03 最终复测已包含该用例加强断言并全量通过 38/38；失败截图仍保留，不代表新的测试失败。该测试组使用隔离 SQLite 与确定性 TestModel，仅提供浏览器/API 合同回归证据，不替代真实 Provider 验收。

## 人工恢复后重跑的阻塞项

本轮后，4.1、5.5、7.1、7.2、7.4 已有当前证据并完成；7.3 仍需锁定 Qwen3 Embedding 模型可用后执行真实 PostgreSQL + Ollama Retrieval + DeepSeek 的充分、缺口、冲突三场景闭环。不得以 TestModel、SQLite 或旧运行记录替代。

## 2026-12-03 复核

- Playwright 的 Folder Scope 用例已增加创建 POST 响应/身份和刷新后 GET 列表身份断言；单项隔离复跑通过，全量 Playwright 也通过 38/38。创建与刷新后的 Context ID/name 一致，因此此前失败未在当前环境复现，不能据此断言为产品回归；原失败证据仍保留。
- Docker 服务仍为 Stopped；18790 仅由 `com.docker.backend.exe` 监听，`docker info` 超时，PG SQL 握手超时。Ollama 单独真实 Embedding 探针通过，但不覆盖 Retrieval Worker。
- 当前 Git `main` HEAD 为 `ee49589cabb405860ebe8fac3f469ac0f2933f4d`，约 185 个文件路径变更，暂存区空。约 66 个共享入口/fixture/规格路径跨多个阶段，另有用户更新的 `AGENTS.md` 和本地验收产物；尚未提交，不能把 RSA 未验收改动混入早期阶段 Commit。

### Docker 管理员启动后的复核

- 管理员 PowerShell 已成功将 `com.docker.service` 置为 Running；`docker info` / `docker ps` 仍返回 Engine API 500。
- WSL 只读状态为 Ubuntu-24.04 Running、`docker-desktop` Stopped；后端日志有 Docker WSL VM 启动/终止超时。API 1.55 和 1.44 都未恢复，隔离 Postgres 仍握手超时。
- 未重启或终止任何发行版/容器，也未删除数据。需要先查看 Docker Desktop UI 状态；若必须通过 GUI Restart 恢复，会短暂中断现有所有容器，应先确认允许该中断。恢复后才继续真实 PostgreSQL/Worker/Provider 验收。

### 2026-12-03 Engine 恢复及最终回归

- 用户在 Docker Desktop 中启动 Engine 后，`docker info` 返回 Server 29.6.1，Engine 正常。现存隔离容器 `folio-rtm01-test-97558ee4` 原状态 `Exited (255)`；只读 inspect 确认其 pg18 数据挂载仍是原 Docker volume。通过 `docker start` 启动原容器，没有重建容器或卷。PostgreSQL 18.7 `folio_test` 可连接，`vector` 与 `pg_trgm` 均已安装；启动日志显示 WAL crash recovery 完成并 ready。
- 检索 Profile 必须设置已核验的模型 digest；此前四个 PostgreSQL Research 用例因运行环境没有 `FOLIO_RETRIEVAL_MODEL_DIGEST` 而安全失败 `model_digest_missing`，不是产品断言失败。设置锁定 digest 后 `tests/test_research_runtime.py` SQLite/PostgreSQL 全套为 16 passed；PG/SQLite 的 5.5 故障注入包含在内。
- 锁定 tokenizer 夹具恢复自 `.local/ragflow-poc-01/phase-4/tokenizer/tokenizer.json`，SHA-256 后缀与配置锁定值一致。Research/Gateway/检索定向回归通过；全量 Pytest 命令 `cd backend; uv run pytest -q`：483 passed、9 skipped、0 failed（隔离 PG DSN、Profile digest 和锁定 tokenizer 已配置）。
- 前端：`cd frontend; npm run test` 为 59 passed；`npm run build`（包含 `tsc --noEmit`）通过；`npm run test:e2e` 为 38 passed。Folder Scope 单项和全量均通过。Playwright 期间观察到既有 BlockNote/React `flushSync was called from inside a lifecycle method` 控制台错误；另有 SES 负向状态请求导致 FastAPI `SessionApplicationService.get` 的 None 解引用日志，虽对应 E2E 通过，但应作为后续缺陷单独处理，本轮未扩大范围。
- `openspec validate --all --strict`：11 passed、0 failed。tasks.md 已更新为 29/30；4.1、5.5、7.1、7.2、7.4 依据上述证据完成。7.3 仍阻塞：本机 Ollama 仅有 `qwen2.5:7b`，缺少锁定的 `qwen3-embedding:0.6b-q8_0`。`ollama pull` 在 manifest 请求处持续等待；DNS 对 registry.ollama.ai、ollama.com 和 R2 storage 均返回 Clash fake-IP `198.18.x.x`。未以不同模型替代或将真实闭环标为通过。
- 本轮启动并保持 Ollama API `127.0.0.1:11434` 和原隔离 PostgreSQL 容器运行；当前模型清单无锁定 Qwen3。RSA 预览仍应使用 `http://127.0.0.1:5230/` 与 `http://127.0.0.1:8050/`（合成 SQLite），不用于真实检索验收。
- 最终状态检查发现预览已停止，已用现有隔离脚本重新启动。前端 `http://127.0.0.1:5230/` 返回 200，后端 `http://127.0.0.1:8050/api/health` 正常，Bearer 认证的 Runtime availability 返回 `true`；新建 SQLite 与令牌仅留在 `.local/rsa01/`。
- Git 未 Commit/Push/Merge/Sync/Archive；本轮仅追加追踪报告及任务状态。需按最新 AGENTS 规则在提交时先向用户询问授权。


## 最终收口（2026-12-03）

用户已确认 RSA-01 人工验收通过。30/30 项任务完成；Research 增量规格已同步，Change 已归档至 `openspec/changes/archive/2026-12-03-research-agent-v1/`。归档后 `openspec validate --all --strict`：11 passed、0 failed。此前时间线中“仍待验收/未归档”的内容是历史状态，不代表最终状态。已知限制继续以实施报告为准。
