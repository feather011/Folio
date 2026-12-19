# RSA-01 实施与最终验证记录

日期：2026-12-03。下文按时间记录实施和验证；文末“最终收尾结果”覆盖此前各阶段的暂时性阻塞状态。

## 前置收口

用户明确确认 RTM-01 人工验收并授权 Sync/Archive。RTM 四份 Delta 已同步并归档至 `openspec/changes/archive/2026-12-02-agent-runtime-v1/`。Context 标题匹配修复保留原有来源冻结场景及 Goal/Instructions 冻结；严格校验 11 passed、0 failed。EVD/PRP 不重复归档。

## 已落地模块

| 位置 | 职责 |
|---|---|
| `backend/folio/agent_runtime/research_plans.py` | 优先级分类、类型化计划、10 分钟服务端预览缓存及绑定 |
| `backend/folio/agent_runtime/research_preparation.py` | 一次有界分类/准备、原子准入依据校验、确认幂等 |
| `backend/folio/agent_runtime/research_strategy.py` | 运行内维度、真实操作、证据评估、阶段、预算与最终输出校验 |
| `backend/folio/agent_runtime/research_tools.py` | 复用 Gateway 工具，执行前状态限制，禁止 Research Proposal |
| `backend/folio/agent_runtime/core_adapter.py` | 复用锁定 Core Agent、原生 toolset、output_validator 和取消机制 |
| `backend/folio/research_service.py` | 用户主动发起的报告 → 独立 Editing Run 准入；数据库操作归业务层 |
| `frontend/src/research-review.tsx` | 计划编辑、确认、跳过、过期及真实进度 |
| `frontend/src/research-save.tsx` | 选择已有 Page，启动独立 Editing Run，随后在原 Proposal UI 审核 |

没有新增业务表或 Alembic revision。模型请求、计划、ResearchState 和临时内容不写入独立研究任务存储。持久化复用成功 Turn / Evidence / Citation / Proposal 事务。

## 验证证据与失败记录

- 确定性模型：真实安装 Core 2.77.0 TestModel，覆盖证据充分、缺失及冲突；并通过真实 SQLite/PostgreSQL 业务服务，非 Mock API。初始 FunctionModel 夹具缺少 streaming 回调的失败已修复，最终夹具采用原生 TestModel 流式机制。
- 计划准备专项曾为 20 passed（SQLite/PostgreSQL），研究循环 6 passed，保存交接 4 passed；后续新增状态测试 8 passed。新增测试及全量汇总仍需最后核对。
- 后端首轮全量：476 passed、1 failed、5 skipped。失败为新增准备/保存逻辑违反 Foundation 的 Agent 模块不得包含 SQL 的边界。已将 SQL 留在 Run/Research 业务服务，相关定向回归 17 passed；不删除或降低原断言。
- 最终后端全量重跑在 14% 时遇到 Docker/PostgreSQL 无响应并被中止，不能宣称全量通过。5 项首轮 skip 均为 SQLite 参数下无法验证 PostgreSQL 专属向量/进程/行锁行为。
- Vitest：59 passed；`npx tsc --noEmit` 通过；`npm run build` 通过。并发运行时曾发生 Node/Rust 内存分配失败，降低测试工作进程及串行执行后完成。仍有既有大 bundle 警告。
- Playwright Research 专项：3 passed，真实 FastAPI + 隔离 SQLite + 锁定 TestModel。覆盖计划编辑/确认/跳过/取消、引用详情及历史 Revision、刷新恢复、真实缺口/冲突、独立 Editing 保存、状态依据变化拒绝旧计划。成功截图/Trace 在 `frontend/test-results/`。
- 浏览器发现保存交接完成后 Proposal 列表未失效刷新；已修复并专项重验通过。流式响应 `response.text()` 在浏览器 CDP 上无法再次获取的问题改为读取真实持久 Run 状态验证。
- 默认 Playwright 全量采用逐项目启动环境，避免同时启动所有服务。全量仍在执行，须从 `.local/rsa01/e2e-*.log` 汇总，不能以专项代替全量。
- 真实 DeepSeek：使用环境凭证、锁定 tokenizer、真实隔离 PostgreSQL、Ollama 和索引 Worker。API Key 未写入文件/日志。多轮真实失败与原始事件/请求用量保留在 `.local/rsa01/live-evidence-*.json`。曾有三例均提交但均为部分完成的记录，不能算三类策略验收通过。
- 真实运行暴露了评估文本逐字比较过严，以及把题外限制混为必要缺口的问题。已允许合规结构化最终评估走相同来源校验，自动保留已评估缺口；区分必要缺口与适用限制，不放宽来源、覆盖状态或预算约束。充分证据单例随后达到 complete；最新完整三类验收的 sufficient/missing 已通过，conflict 尚未收齐结果，遭环境卡住中断，仍待验证。

## 已知限制及待完成

- 真实数据库/Worker 全量及三类 DeepSeek 最终验收必须补齐。当前 Docker 命令无响应，数据库 TCP 可连但未返回握手；用户已协助恢复，正在复核。
- 预览采用独立 SQLite 合成资料；SQLite 无语义向量检索。前端 5230，后端 8050；开发令牌仅在 `.local/rsa01/preview-access.txt`。
- 预览后台启动曾被自动审批拒绝（只返回 blocked by policy），已改用持久终端。未停止其他项目服务。
- 同步/归档仅执行已获授权的 RTM；RSA 不自动 Sync/Archive。无 Commit/Push/Merge。
- 计划与研究状态为进程内存；进程重启后预览需重建，无断点恢复。
- 材料充分性及质量为模型判断，来源真实不代表论断客观正确。生产负载、Supabase、多 Profile、其他 Provider 不在本轮已验证范围。

## 最新验证补记

- 当前 OpenSpec 实施进度 **24/30**。4.1、5.5、7.1–7.4 保持待完成，不能因局部通过虚假勾选。
- 默认 Playwright 全量 **38 passed**，采用 `FOLIO_E2E_PORT_SHIFT=200 FOLIO_E2E_PROJECT=<project> npx playwright test --project=<project>` 串行执行。分组为 Demo 2、Workspace 18、KB/MVP-01.5 7、Context/Session 6、Runtime 1、Cancel 1、Research 3。额外 `playwright.agent-runtime-closed-loop.config.ts` **1 passed**，验证原有 Research/Editing/Curator 冻结工具及真实 Citation/Proposal 记录。
- SQLite 全量实际执行 `uv run pytest -q -ra -o faulthandler_timeout=90`：**285 passed、199 skipped**；skip 含关闭的 PostgreSQL 参数变体与真实 Ollama/Worker 路径。这不是 PostgreSQL 全量验收。其后新增维度、软/硬预算和事务故障测试另行定向执行，不把重复用例相加冒称独立总数。
- 额外发现 Gateway 只核验命中候选、遗漏不命中但已变更的范围内 Page。新增测试先真实失败，随后改为查询前与外部向量请求后批量核验整个请求范围。SQLite 定向已通过，PostgreSQL 变体仍待环境恢复后验证。未修改已归档规格；这是落实既有整请求拒绝契约。
- 新增 Research 成功提交中 Evidence 已写入后注入故障的回滚测试，SQLite 已验证不遗留 Turn/业务消息，继续核对 Evidence/Citation 并补跑 PostgreSQL。
- Research 实际预算测试验证：软探索额度耗尽可生成带缺口的成功部分报告；硬完整请求预算超限不产生正式历史。SQLite 通过，PostgreSQL 仍待补跑。
- 持续预览已使用持久终端运行：前端 http://127.0.0.1:5230/，后端 http://127.0.0.1:8050/；两者返回 200，认证后的 `/runs/availability` 返回 available=true。此预览为隔离 SQLite 合成资料，关键词可用，语义检索不可用；不能冒充真实 PostgreSQL 检索验收。
- 暂存区仍为空，main HEAD 未改变；无 Commit/Push/Merge。RSA 未 Sync/Archive。

```mermaid
flowchart TD
 UI[Session / Plan Review] --> Prep[Bounded Research Preparation]
 Prep --> Admission[Run Service: atomic frozen-basis admission]
 Admission --> Core[Pydantic AI Core 2.77.0 native loop]
 Core --> Strategy[ResearchState and execution/output validation]
 Strategy --> Gateway[Fenced authorized Tool Gateway]
 Gateway --> Read[Exact Revision / current-only Retrieval]
 Strategy --> Commit[Atomic Run / Turn / Evidence / Citation commit]
 Commit --> UI
 UI -->|explicit Save, existing Page| Editing[Separate Editing Run]
 Editing --> Provenance[Business service: all report sources + target Revision]
 Provenance --> Proposal[Normal successful Turn and pending full-body Proposal]
 Proposal --> Review[Existing user review and draft protection]
```

### 未完成任务的恢复顺序

1. 确认 Docker 引擎、隔离测试 PostgreSQL 及 Ollama 11436 响应；先单独运行新增范围一致性、回滚和预算 PostgreSQL 变体。
2. 补齐 PostgreSQL/Worker 全量回归，串行执行以控制资源；保留所有失败/中断日志。
3. 继续真实 DeepSeek 冲突场景，要求真实 conflicted 评估、多来源 Citation、成功 Turn；充分/缺口场景也必须在最终代码上统一复核，不能拿旧结果代替。
4. 完成最终代码/规格逐场景追踪和完整阶段报告，再更新剩余任务。

当前等待 Docker/PostgreSQL 环境恢复，不请求新的产品或架构审批。

## 2026-12-02 恢复检查与补充回归

### 环境实测

- Docker Desktop 的 `com.docker.service` 实际状态为 `Stopped`，启动类型 `Manual`。当前用户调用 `Start-Service com.docker.service` 返回“Cannot open ... service”；这不是 PostgreSQL 测试断言失败，而是 Windows 服务权限/Engine 启动阻塞。`docker --version` 可执行，但 `docker ps` 不返回；18790 端口有 `com.docker.backend` 的监听代理，不能据此视为数据库可用。
- 使用隔离测试 DSN 执行只读 `SELECT version()`，psycopg 连接在 4 秒连接超时内失败（ConnectionTimeout）。没有对数据库、容器卷或业务数据执行写操作或清理。
- Ollama 11436 `/api/version` 返回 0.40.16；锁定模型 `qwen3-embedding:0.6b-q8_0` 的真实 API embed 探针成功，输出 1 个 1024 维向量，L2 norm 为 1。模型 digest 为 `ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`。这是 Ollama 连通性/配置验证，不是 Retrieval Worker 或 PostgreSQL 集成验收。
- 隔离预览 `http://127.0.0.1:5230/` 返回 HTTP 200；`http://127.0.0.1:8050/` 为预览 API。当前预览仍使用合成资料和 SQLite，只适合界面验收；不得用它替代本次要求的真实 PostgreSQL/真实 DeepSeek 闭环。
- 使用隔离预览访问令牌和预置 Context/Session 参数调用真实 `/runs/availability` API，返回 `available=true`。令牌仍只存本机忽略路径，没有写入报告。

### 本轮前端与规格回归

- Vitest：`cd frontend; npm test -- --maxWorkers=1`，18 个测试文件、59 passed。
- TypeScript / Vite：`cd frontend; npm run build`，通过；保留已有约 2 MB 主 bundle 警告。
- OpenSpec：`openspec validate --all --strict`，11 passed、0 failed。
- Playwright：逐项目串行执行七个项目，共 37 passed、1 failed。分组：Demo 2、Workspace 18、KB/MVP-01.5 7、Context/Session 5 passed + 1 failed、Agent Runtime 1、取消 1、Research 3。失败在既有 `context-workspace.spec.ts:100` 的“Folder Scope 创建、刷新后重新选择”场景：刷新后列表没有该 Context，超时等待其按钮。失败截图及错误上下文保存在 `frontend/test-results/rsa-final-context-workspace/`；逐项日志在 `.local/rsa01/e2e-final/`。
- 对该 Context 用例作单项重跑诊断时，服务在用例启动前报告 `Out of memory`，因此不能认定该失败为已修复或纯脚本问题。当前可用物理内存约 0.96 GB。RSA Research 的三个浏览器场景均通过。Playwright 使用项目确定性夹具/SQLite，只作为前端流程回归，不构成真实生成模型或 PostgreSQL 验收。

### 30 项任务场景证据对照

逐任务的代码入口、测试证据和未验收状态已整理到 [research-agent-v1-traceability.md](research-agent-v1-traceability.md)。

当前 tasks 保持 24/30；以下六项没有标记完成：

| 未完成任务 | 代码/场景已有证据 | 本轮剩余验收 |
|---|---|---|
| 4.1 维度检索及全范围 Revision 一致性 | `research_tools.py`、`run_tool_gateway.py::_require_frozen_scope`；SQLite 有命中/非命中变更拒绝测试 | 真实 PostgreSQL 并发/整请求拒绝测试 |
| 5.5 联合提交故障原子性 | SQLite 故障注入已验证 Turn、消息和 Evidence/Citation 回滚 | 同一事务故障注入在真实 PostgreSQL 执行 |
| 7.1 Research 定向矩阵 | TestModel 策略与 SQLite 服务测试已有；此前 PostgreSQL 参数化定向测试部分通过 | 在恢复的 PostgreSQL 上重跑完整定向矩阵并区分每种数据路径 |
| 7.2 全量工程回归 | 本轮 Vitest、构建、OpenSpec 通过，Playwright 37/38 | 最终代码的 Pytest 全量；修复/解释 Context E2E 失败并再跑；真实 PG 测试计数 |
| 7.3 Live Provider 三场景 | 最终实现上的真实 DeepSeek 充分证据和缺口场景曾通过；Ollama embed 探针本轮通过 | 同一最终代码上恢复真实 PostgreSQL/Worker 后完整复核充分、缺口、冲突三场景及真实 Citation/Turn |
| 7.4 需求逐项追踪 | 实现与测试文件可按 11 项 Research 需求及 Agent Governance Delta 对照 | 将最终真实 PG/Provider/E2E 运行证据及未验证项逐场景归档，之后再关闭任务 |

其余 24 项仍按此前真实实现和定向测试证据保留为完成；没有因为本轮环境阻塞取消其已有状态。上表证明尚不能宣称 30/30。

### 需要用户执行的恢复操作

请在 Windows 管理员 PowerShell 中启动 Docker 服务，并确认 Engine 正常：

```powershell
Start-Service com.docker.service
docker info
docker ps
```

如果 `Start-Service` 仍失败，请以管理员身份启动 Docker Desktop，等待状态显示 Engine running 后再执行 `docker info` 与 `docker ps`。不要运行 `docker compose down`、`docker system prune`，不要删除或重建现有 volumes。恢复后我会先验证隔离 PostgreSQL 18790 的只读查询，再串行补跑 PostgreSQL/Ollama/Worker、最终 DeepSeek 三场景及全量后端回归；不会连接真实业务数据库。

本轮没有更新任务勾选状态，没有 Sync/Archive/Commit/Push/Merge。RSA 仍等待上述真实环境验收及最终人工验收。

## 2026-12-03 最终收尾续查

### 环境诊断复核

- 本机再次报告 `com.docker.service=Stopped`，启动类型 Manual；18790 的监听进程确认为 `com.docker.backend.exe`，它是 Docker Desktop 转发代理，不代表 Postgres Engine 健康。
- Docker CLI `docker info` 在 5 秒内无响应；隔离 DSN 的 PostgreSQL SQL 握手超时。没有启动/停止未知进程、删除容器、卷或数据库。启动服务需要管理员权限；已向用户提供管理员 PowerShell 命令并等待其确认 Engine 恢复。
- Ollama 11436 仍通过真实模型 API 返回 1024 维、单位归一化 Embedding。真实 PG、Worker 及 DeepSeek 三场景尚未补齐。

### Folder Scope Playwright 失败定位

- 旧失败日志确认故障表现为刷新后 Context 列表没有 `Folder Scope`，30 秒后等待按钮超时。代码核查发现当时的 Playwright 流程点击“新建”后没有等待创建 POST 返回，也没有在刷新后以 Context ID 校验后端列表；因此已定位为测试缺少异步写入完成屏障和持久化断言。旧运行没有保留网络 Trace，无法进一步断言那次是 POST 未完成还是 GET 读到旧状态；没有证据证明发生过业务数据丢失。
- 最终测试修复是在创建时等待真实 POST 响应并断言 201、响应 ID/名称；保存时等待 PUT 完成；刷新后等待真实 GET 并确认同一 ID/名称仍存在，再检查 UI 选择和刷新预览。该修复不增加延时、不降低断言。
- 证据：隔离重跑 `FOLIO_E2E_PROJECT=context-workspace npm run test:e2e -- --project=context-workspace --reporter=line` **6 passed**，Folder Scope 用例通过；此前 Playwright 全量 **38/38**。当前测试输出保存在忽略目录 `.local/rsa01/e2e-final-context/`，逐项目日志在 `.local/rsa01/e2e-context-workspace.log`。结论是修复了可确认的测试时序/断言缺口；旧失败的具体服务端请求状态仍不能从已保存证据还原。

### Git 归属与提交安全

- 分支 `main`，HEAD `ee49589cabb405860ebe8fac3f469ac0f2933f4d`；暂存区为空。此次盘点约 185 个路径变更（39 modified、146 untracked）。
- 文件归属已按 Knowledge Experience、Retrieval、Context、Session、Evidence/Proposal、Agent Foundation/Runtime、RSA-01 及共享文件初步分类。约 66 个路径为共用入口、fixture、schema 注册、跨阶段规格或文档，含 RSA 对共享 Runtime 文件的后续修改；按路径整文件分组会把未验收 RSA 混进已完成阶段，或使早期提交缺少当前依赖。
- `AGENTS.md` 仅含用户更新的 Git 规则，本轮不纳入功能提交。`frontend/.local-evidence-proposal-results/` 含本地截图、Trace 和运行配置，本地 `.local/` 数据/凭证也均排除。工作区敏感模式扫描未发现可提交的 API 私钥模式；`git diff --check` 未发现空白错误（Git 提示既有工作文件会从 LF 转 CRLF）。
- 虽然用户授权已完成切片可本地 Commit，但当前仍有失败的 Context E2E、真实 PG/Worker/DeepSeek 验收阻塞，且共享文件不能安全切片；因此本轮尚未创建任何 Commit。HEAD 未变，改动仍在工作区。环境恢复并完成场景验证后，再按实际可独立构建的文件/补丁边界拆提交；不能安全拆分的继续保留。

### 本轮停止点

- RSA tasks 仍为 24/30；4.1、5.5、7.1–7.4 没有勾选。
- 本轮已复跑 Vitest 59、TS/Vite Build、OpenSpec 11 项；Playwright 上次实际为 37 passed / 1 failed，修订后的 Folder Scope 测试仍待执行。全量 Pytest、PostgreSQL/Worker 和最终三场景真实 DeepSeek验收仍待 Docker/内存条件恢复。
- 隔离预览继续运行：前端 `http://127.0.0.1:5230/`，后端 `http://127.0.0.1:8050/`，Run availability 认证检查 `true`；后端使用 SQLite 合成资料，明确不是检索/模型验收环境。
- 未 Sync、Archive、Commit、Push 或 Merge。

### Docker 服务启动后的增量诊断

- 用户以管理员 PowerShell 成功启动 `com.docker.service`，状态现为 Running。Docker Desktop Service 的服务注册正常，启动账户为 LocalSystem；前次 Start-Service 错误来自未提升的 Codex PowerShell，本次管理员启动已解决该服务权限问题。
- Engine 仍未恢复：用户的 `docker info` 与 `docker ps` 均返回 Docker API 500。对照探测 API 1.55 及显式 API 1.44 都超时，排除单纯 CLI/API 版本不匹配。
- 只读 `wsl --list --verbose` 显示 `Ubuntu-24.04` Running、`docker-desktop` Stopped、均为 WSL 2。Docker 后端滚动日志记录此前 VM 初始化/关停超时，以及 Docker Desktop WSL exec/terminate 失败。当前主机可用物理内存约 2.15 GB。
- PostgreSQL 18790 仍由 `com.docker.backend.exe` 代理监听，但隔离只读 SQL 握手返回 ConnectionTimeout；不视为 PG 可用。尚未执行 `wsl --shutdown`、`wsl --terminate`、Docker 重启/重置或任何容器/卷清理。
- 管理员启动服务后只读运行 `docker desktop start` 返回“Docker Desktop is already running”；`wsl --list --verbose` 仍显示 `docker-desktop` Stopped、Ubuntu-24.04 Running。Docker Server API 请求在 12 秒边界内超时，设置 `DOCKER_API_VERSION=1.44` 也未恢复。当前故障确认位于 Docker Desktop WSL Engine 启动层，不是 PostgreSQL 认证或数据库迁移。
- 下一步需用户查看 Docker Desktop UI 的 Engine 状态/错误提示。若 UI 要求重启 Docker Desktop，这会中断所有 Docker 容器（虽不会删除卷），应先确认现有 RAGFlow/PostgreSQL 容器可被短暂中断，再执行 GUI 的正常 Restart；不要使用 factory reset、Clean/Purge data 或 WSL 重置选项。Engine 恢复后先验证 `docker ps` 和 18790 的只读 SQL，再继续测试。

## 2026-12-03 最终收尾复测（覆盖此前停止点）

### 当前结论

RSA-01 的确定性、SQLite、隔离 PostgreSQL、前端与浏览器回归现已完成；30 项任务中 29 项有实现及自动化验收证据。唯一未完成任务是 7.3：真实锁定 Ollama Embedding、PostgreSQL Worker 和 DeepSeek 生成模型共同运行的三场景闭环。没有用 TestModel、SQLite 或其他 Embedding 模型冒充该项通过。

### 环境恢复

- Docker Desktop Engine 已由用户启动；Codex 实测 `docker info --format 'Server={{.ServerVersion}}'` 返回 `Server=29.6.1`。
- 原隔离容器 `folio-rtm01-test-97558ee4` 在 Engine 关闭后以 Exited (255) 停止。只读检查确认仍挂载原有 pg18 volume；执行 `docker start` 恢复原容器，没有删除、重建容器或卷。
- `pg_isready` 接受连接；只读 SQL 确认数据库 `folio_test`、PostgreSQL 18.7，扩展 `pg_trgm`、`vector` 存在。启动日志显示 WAL 自动恢复后数据库 ready。所有测试使用 pytest 为每个 PostgreSQL 用例建立并删除隔离 schema，不连接业务数据库。
- PostgreSQL Research 用例第一次因测试进程未设置 `FOLIO_RETRIEVAL_MODEL_DIGEST` 而抛出安全错误 `model_digest_missing`。补齐锁定 Profile 配置后相关回归通过；这是测试进程配置遗漏，不是产品断言失败。
- 已恢复本地锁定 tokenizer 文件；其 SHA-256 后缀匹配项目锁定值。

### 最终自动化结果

| 检查 | 实际命令/配置 | 结果 |
|---|---|---|
| Pytest 全量 | `cd backend; uv run pytest -q`，配置隔离 `FOLIO_TEST_POSTGRES_URL`、锁定 Retrieval Profile digest 与 tokenizer 路径 | **483 passed, 9 skipped, 0 failed**，297.92 秒 |
| Research Runtime 定向 | `uv run pytest tests/test_research_runtime.py -q`，SQLite + 隔离 PostgreSQL | **16 passed**；含充分/缺口/冲突/新维度策略和 5.5 故障注入 |
| Retrieval/Gateway 定向 | `uv run pytest tests/test_agent_tool_gateway.py tests/test_agent_retrieval_methods.py -q -rs` | **8 passed, 5 skipped**；跳过项为真实 Ollama opt-in 和 SQLite 不运行 PostgreSQL 语义 SQL的分支 |
| Vitest | `cd frontend; npm run test` | **59 passed**（18 文件） |
| TypeScript + Vite | `cd frontend; npm run build` | 通过；保留主 bundle 约 2 MB 的既有体积提示 |
| Playwright 全量 | `cd frontend; npm run test:e2e` | **38 passed**（7 个项目，2.1 分钟） |
| OpenSpec | `openspec validate --all --strict` | **11 passed, 0 failed** |

Pytest 的 9 个跳过项未计作真实 Provider 通过；包括 opt-in 的 Ollama/Retrieval 验收及数据库专用测试的非 PostgreSQL 参数。

### Folder Scope 根因检查

- 加强后的 `frontend/tests/context-workspace.spec.ts` 等待创建 POST 并验证返回的 Context ID/name；刷新后验证 GET 列表仍含同一 ID/name。单项隔离重跑通过，全量 Playwright 也 38/38 通过。
- 旧失败在当前环境未复现；当前证据说明创建与刷新持久化链路正常，但无法反推旧失败当时唯一根因，因此不将其描述为已确认产品 Bug 或已修复产品 Bug。旧截图/Trace 仍保留。

### Ollama 与真实模型阻塞

- Ollama API `http://127.0.0.1:11434` 已启动，版本 0.40.16；模型清单只有 `qwen2.5:7b`，没有项目锁定的 `qwen3-embedding:0.6b-q8_0`。
- 尝试 `ollama pull qwen3-embedding:0.6b-q8_0` 后，manifest 请求持续等待并中止。只读 DNS 检查显示 `registry.ollama.ai`、`ollama.com` 和 R2 Storage 均解析至 Clash Fake-IP 段 `198.18.x.x`。需在 Clash Verge 活动配置中为相关域名应用真实 DNS/绕过 fake-IP 解析后重载；单独重启 Ollama 不会解决 DNS。
- 因模型缺失，本轮未运行锁定模型 Worker 端到端，也未执行 DeepSeek 的证据充分、证据缺口、观点冲突三种最终闭环；7.3 保持未完成。

### 浏览器观察与已知缺陷

- 全量 E2E 期间所有 38 项通过。Vite 日志多次出现 BlockNote/React `flushSync was called from inside a lifecycle method` 控制台错误。
- SES 负向状态用例另触发 `runtime_availability → SessionApplicationService.get` 对不存在 Session 的 `None` 解引用 traceback。对应浏览器断言通过，但这是服务端错误日志/错误映射缺陷，留待独立小修，不与 RSA 范围混合。
- 隔离预览：前端 `http://127.0.0.1:5230/`、后端 `http://127.0.0.1:8050/`，SQLite 合成资料；不连接 PostgreSQL 或 Ollama，不作为真实检索验收环境。
- 本轮最终检查发现预览进程已退出，已按 `.local/rsa01/serve_preview.py` 的 SQLite 隔离模式重新启动 FastAPI 和 Vite 持久进程。实测前端 HTTP 200、后端 `/api/health` 正常、Bearer 认证后的 `/runs/availability` 返回 `available=true`；对应合成数据库及令牌仍只保存在 `.local/rsa01/`，未加入 Git。

### OpenSpec 与 Git

- `openspec/changes/research-agent-v1/tasks.md` 目前 **29/30**：4.1、5.5、7.1、7.2、7.4 已依实测完成；7.3 留待真实模型环境。
- Change 仍 active；未 Sync、Archive、Commit、Push 或 Merge。基线 `main` / `ee49589cabb405860ebe8fac3f469ac0f2933f4d`；大量跨阶段工作区修改仍未提交。按最新 AGENTS 规则，后续提交需另行询问授权；本地测试结果和凭证不纳入提交。

## 2026-12-03 最终收尾结果

此前关于锁定 Embedding 模型缺失、Docker/PostgreSQL 不可用及 7.3 阻塞的记录是历史状态；以下结果是本轮实际复测后的当前结论。

### 阻塞根因与修复

- Ollama 下载失败的根因是 Clash Verge fake-IP DNS 将 `registry.ollama.ai`、`ollama.com` 和 `*.r2.cloudflarestorage.com` 的下载/重定向目标映射到 `198.18.0.0/16`，Ollama 安全策略因此拒绝访问 R2 地址。按用户授权，将 Ollama 域名加入 fake-IP 排除规则并重载 Clash 配置；域名恢复公共 DNS 解析后，锁定模型下载成功。
- 当前 Ollama 为 0.40.16；`qwen3-embedding:0.6b-q8_0` 的本地 digest 与锁定 Profile 一致。真实 `/api/embed` 探针返回 1024 维向量，真实 Worker 测试也实际用该模型完成 Embedding。
- Docker Engine 29.6.1 和原隔离 PostgreSQL 容器恢复正常。PostgreSQL 18.7、`vector`、`pg_trgm` 可用；未删除或重建容器、volume 或数据库。每个真实 Research 场景使用合成资料和独立临时 schema，测试结束后清理该 schema。

### 真实 Research 闭环

使用真实 DeepSeek Provider、隔离 PostgreSQL、真实 Ollama Worker 和锁定 Qwen3 模型运行 `.local/rsa01/run_live.py`。每个场景通过真实 `/runs/stream` API，验证实际工具查询、终态事件和持久化 Session Turn；不调用互联网或使用私人笔记。

| 场景 | 实际检索行为 | 验收证据 | 结果 |
|---|---|---|---|
| 证据充分 | 关键词初检 0 个候选，语义检索 2 个候选；两篇合成 Page 的 Worker 均 `succeeded` | 停止结果为 `complete`；成功 Turn 存在 Citation | 通过 |
| 证据缺口 | 共执行 3 次检索（语义、关键词、关键词）；两篇合成 Page 的 Worker 均 `succeeded` | 结果为 `partial` 并报告缺口；根据缺口追加检索，不伪装为完整回答 | 通过 |
| 观点冲突 | 关键词初检 0 个候选，之后执行两次语义补充检索；两篇合成 Page 的 Worker 均 `succeeded` | 研究状态标记冲突；最终消息有 Citation，来源引用至少包含两个不同来源；Run 完成并持久化 | 通过 |

冲突场景中 DeepSeek 曾给出两次未通过来源校验的输出；系统拒绝无效来源，随后模型在有界重试内纠正并通过验证。这暴露了 Research 模式输出校正次数不足。已将锁定 Pydantic AI Core 2.77.0 的 Research Agent 原生 `retries` 从 1 提高到 3（Editing/Curator 仍为 1），未改写 Agent Loop 或放宽来源校验。新增确定性回归用例证明多个无效 Citation 经反馈后可恢复为 Run Source Ledger 中的真实来源；定向测试 **1 passed、1 skipped**。该次定向命令未配置 PostgreSQL，跳过的是 PostgreSQL 参数化分支；本轮全量回归与三场景真实运行随后覆盖 PostgreSQL。

逐场景机器结果保存在忽略目录 `.local/rsa01/live-results.json`，可复现入口为 `.local/rsa01/run_live.py`。三场景均 `passed=true`、HTTP 200，各自执行 2、3、3 次真实检索。

### 最终回归

| 项目 | 实际命令 | 结果 |
|---|---|---|
| Pytest 全量（隔离 PostgreSQL、锁定 digest/tokenizer、真实 Retrieval/Ollama 开启） | `cd backend; uv run pytest -q -rs` | **489 passed, 5 skipped, 0 failed**，236.60 秒 |
| 5 个跳过项 | 同上 `-rs` 报告 | 两个 `test_agent_retrieval_methods.py` 与三个进程竞争/Proposal 行锁用例是 SQLite 参数化分支；这些用例明确要求 PostgreSQL，PostgreSQL 专属分支在本轮环境执行。不是 PostgreSQL、Ollama 或 tokenizer 配置缺失造成的全局跳过。 |
| Vitest | `cd frontend; npm test -- --reporter=dot` | **59 passed**，18 个文件 |
| Playwright | `cd frontend; npm run test:e2e -- --reporter=line` | **38 passed**，7 个项目，约 2.1 分钟；包括 Folder Scope 刷新、Context、Agent Runtime 和 Research UI 场景 |
| TypeScript + Vite | `cd frontend; npm run build` | `tsc --noEmit` 及生产构建通过；主 bundle 仍有约 2 MB 体积提示 |
| OpenSpec | `openspec validate --all --strict` | **11 passed, 0 failed** |

Playwright/Vite 日志仍有 BlockNote/React `flushSync was called from inside a lifecycle method` 警告；38 个 E2E 均通过，未扩大范围处理该既有警告。Folder Scope 旧失败的唯一历史根因仍无法反推；本轮加强后的单项及全量回归通过，不能据此声称已证明旧故障的唯一根因。

RSA 研究专属 Playwright 再验：`FOLIO_E2E_PROJECT=research-agent FOLIO_E2E_OUTPUT_DIR=D:\\Folio\\.local\\rsa01\\e2e-final-research npm run test:e2e -- --project=research-agent --reporter=line` **3 passed**。覆盖计划展示、修改并确认；证据不足后追加检索及部分完成状态；引用来源定位、冲突/缺口展示；通过独立 Editing Run 创建并在真实 API 查询到成功 Run 与待审核 Proposal。使用隔离 FastAPI API + 确定性 TestModel，不替代真实 DeepSeek 闭环证据。

重试边界核对：Research 专属 Core 原生 retries=3；每次重试仍通过 `BudgetedModel` 对完整模型请求做事前计数和授权/Fence 检查，单次输入、输出预留及安全余量不得超过配置上限。每次尝试计入 Research 最多 12 次请求以及 Core 的 12 请求/20 工具调用限制；Research 状态还保留最终合成预算与运行截止时间。Run 持久化五分钟绝对 deadline，心跳每 10 秒更新 30 秒租约，过期/丢失 Fence 会取消 Core `CancellationToken`；客户端取消和流断开也沿现有取消路径传入 Core。因重试没有新建模型循环或绕开 `BudgetedModel`，Retry 次数不能重置这些边界。全量 Pytest 489/5 skip/0 fail，覆盖请求预算、Fence、取消及 Research Runtime 测试。

人工验收入口仍是隔离预览 `http://127.0.0.1:5230/`（后端 `http://127.0.0.1:8050/`）。建议依次：创建一个 Research Session；发送复杂研究问题并修改计划后确认；发送资料缺口问题并检查追加检索与部分完成；检查引用详情、冲突与缺口；选择“保存到已有页面”，启动独立 Editing Run，再到修改提案中预览并审核。运行记录和资料均应使用隔离验收数据。

### 任务与交付状态

- OpenSpec Apply 任务现为 **30/30**，7.3 已由真实 Provider 场景完成；7.4 需求追踪保留对应报告和测试证据。
- RSA-01 Change 仍为 active：本轮只更新任务和验证文档，**未 Sync、未 Archive、未 Commit、未 Push、未 Merge**。按项目 Git 规则，提交需另行征求用户授权。
- 隔离人工验收预览保持运行：前端 `http://127.0.0.1:5230/`，后端 `http://127.0.0.1:8050/api/health`。预览使用本地合成 SQLite；真实 PostgreSQL/DeepSeek 场景由独立 harness 验证，两者不混淆。
- 后续仍需验证真实生产规模性能、Supabase 兼容性及真实业务 SQLite→PostgreSQL 迁移。以上均未标记为已验证。


### RSA-01 最终验收与收口（2026-12-03）

用户已确认 RSA-01 人工验收通过，并授权 Sync/Archive。`research-agent-v1` 的增量规格已同步至 `openspec/specs/agent-governance/spec.md`，新增主规格 `openspec/specs/research-agent/spec.md`；变更已归档至 `openspec/changes/archive/2026-12-03-research-agent-v1/`。归档后 `openspec validate --all --strict` 为 **11 passed、0 failed**；归档前 CLI 任务统计为 **30/30**。本节为本报告的最终状态，覆盖上文按时间记录的“仍 active / 未归档”历史状态。

最终已知限制仍包括生产规模性能、Supabase 兼容性和真实业务 SQLite→PostgreSQL 迁移；研究模型的材料充分性判断仍是模型分析，不构成客观事实核验。Playwright 的 deterministic TestModel 浏览器验收与真实 DeepSeek/PostgreSQL/Ollama 集成验收是两类独立证据，不能互相替代。
