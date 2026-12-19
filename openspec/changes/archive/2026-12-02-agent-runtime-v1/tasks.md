# Tasks

## 0. Apply 前置门槛

- [x] 0.1 完成 EVD-01 与 PRP-01 用户验收，并在单独授权后 Sync/Archive；验证 `openspec list` 中两个 Change 已归档且不遗留活动迁移冲突。
- [x] 0.2 在隔离环境确认 PostgreSQL、锁定 tokenizer、Ollama Embedding 与 Retrieval Worker 可用；补跑真实 PostgreSQL、真实 Ollama、锁定 tokenizer 和 Worker Retrieval 回归，保存逐项证据，不触碰正式数据库。
- [x] 0.3 复核当前 Alembic 单一 head、SQLite→PostgreSQL 离线迁移工具与所有既有改动；记录应用前 Git 基线及锁顺序检查结果。
- [x] 0.4 验证离线迁移同时支持旧版空 Session 升级及包含完整 Evidence、Citation、Proposal 记录的跨数据库迁移；确认迁移前置检查要求停机并只接受终态数据。

## 1. Run 持久化与准入

- [x] 1.1 新增 Run 领域状态、受信身份、冻结安全描述、fence/lease 和终态契约；用单元测试验证所有合法/非法状态转换及终态不可逆。
- [x] 1.2 新增 `agent_runs` ORM、Alembic 迁移和 SQLite→PostgreSQL 离线迁移支持；在隔离 SQLite/PostgreSQL 验证空升级、外键、唯一索引和回滚边界。拒绝迁移仍具活动执行资格的 Run，绝不将其作为可恢复任务迁移。
- [x] 1.3 实现 Workspace→Context→Session→Run 顺序的原子准入、submission ID 幂等和单 Session 活动约束；用真实 PostgreSQL 并发测试证明仅一条 Run 获得活动资格。
- [x] 1.4 实现使用数据库时间和条件更新的 fenced heartbeat、取消请求、超时、状态读取和 lease 过期 orphan 标记；heartbeat 不得续活已过期 lease。测试多进程抢占、旧 fence 工具/提交被拒绝以及仍存活 lease 不被误判。
- [x] 1.5 协调 Session 删除与活动 Run 准入/终止；测试二者竞争时只会完整删除无活动 Session 或拒绝删除，不产生悬空运行。
- [x] 1.6 覆盖 Created、Preparing、Running、Committing 的异常收口与遗留恢复；Committing 恢复先按 Turn/Run 身份核对数据库提交事实，测试已提交成功不可被后续异常改写为失败。

## 2. Context Engineering

- [x] 2.1 接入 Session `prepare_run_basis` 与 CTX 快照读取；Run 的 Goal/Instructions/Focus/Scope/搜索策略/资料 Revision 全部来自同一不可变 Snapshot；配置编辑不改已发布 Snapshot，显式 Refresh 才发布新值；旧 Snapshot 缺字段时 fail-closed 并提示刷新。覆盖重叠、排除、配置竞争和 SQLite/PostgreSQL 一致性。
- [x] 2.2 实现 Full Focus 的精确 Revision 批量读取和 all-or-nothing 注入；测试撤权、回收、删除与超预算均不会部分注入。
- [x] 2.3 实现按完整 Turn 选择的历史授权与 Native Message 组装；测试不可用来源、非法历史组和工具调用/返回不完整时安全省略相应组。
- [x] 2.4 实现完整出站请求预算：指令、Focus、历史、用户输入、工具 JSON Schema、Tool Call/完整结果、并行工具结果累计、协议开销和输出预留；验证锁定 Core 2.77.0 的可用计数接口，不能以事后 UsageLimits 代替事前保证。测试每次派发前超限拒绝、估算不可靠时 fail-closed，且不截断必需资料。
- [x] 2.5 实现 transient 输入的仅内存流转和安全诊断白名单；测试 prompt、选区、粘贴文本及其 Hash/派生内容不落入 Run 表、日志或失败消息。
- [x] 2.6 实现内存 Run Source Ledger，记录实际进入模型上下文的正式 Page/Revision/Block/Span、历史及 Full Focus 来源、真实工具结果、临时/敏感分类和保留资格；测试结构化引用必须映射 Ledger 中的服务端来源身份，未知派生来源不得持久化。

## 3. Tool Gateway 与领域工具

- [x] 3.1 建立服务端工具注册表和按模式/Run 策略筛选的注册流程；测试默认模式开关、关闭工具不注册、客户端无法提供实现路径。
- [x] 3.2 接入知识树浏览与冻结 Page 精确 Revision 读取；通过真实 Knowledge 服务测试越权、scope 外 ID、回收页和 Run fence 失效均不返回正文。
- [x] 3.3 分别接入关键词与语义 Retrieval 工具，并保留 CTX 独立开关；以真实 PostgreSQL/Worker/Ollama 数据验证结果 Page/Revision、全请求版本失配拒绝和空授权范围。
- [x] 3.4 接入 Evidence/Citation 与单 Page Proposal 候选生成及校验，但只暂存在 Run 内存；测试无来源、临时来源、跨 Workspace 和超限候选被拒绝且成功提交前数据库无候选记录。
- [x] 3.5 为工具参数、结果摘要和可见事件实现 allowlist 脱敏及大小预算；测试限制内容不会进入模型可见结果、浏览器事件或日志。
- [x] 3.6 为 Agent 工具提供真正互斥的 Keyword-only 与 Semantic-only 服务路径；真实 PostgreSQL 测试证明关键词路径不调用向量、语义路径不调用 pg_trgm/标题/链接/字面检索，语义覆盖不完整时不得回退；既有用户混合搜索契约保持不变。

## 4. Pydantic AI Core 执行与成功提交

- [x] 4.1 扩展现有 Core 2.77.0 适配器接入产品 Agent、RunContext、动态服务端工具集、取消 token 和 UsageLimits；用锁定版本 TestModel 验证真实 tool-call loop、失败与取消。
- [x] 4.2 扩展 Core→Folio NDJSON v1 事件适配，并只在成功事务提交后发出 `run-completed`；用流协议测试验证事件顺序、工具 call/result 配对和敏感字段缺失。
- [x] 4.3 将 Session 成功 Turn 持久化拆为 caller-owned UoW flush 与兼容包装入口；测试既有 Session API 语义不变，并确认无领域服务自行 commit。
- [x] 4.4 实现 Run+Turn+业务消息+合规模型历史+Evidence/Citation+Proposal+索引意图单事务提交；用真实 PostgreSQL 失败注入验证全回滚及成功幂等重放只产生一个 Turn。
- [x] 4.5 覆盖 Run 提交与取消、超时、撤权、Page 编辑/回收/永久删除、Session 删除的并发竞争；证明 fencing/CAS 与锁序不会产生部分提交或过期结果。
- [x] 4.6 在每个长时间模型/外部调用返回后重新验证 fence 与来源授权；测试旧执行者不能继续派发工具、发布有效结果或提交正式数据，并验证授权在模型请求准备和最终提交前重新检查。

## 5. FastAPI 与 Session UI

- [x] 5.1 将真实产品 Run API 仅挂载于 workspace 应用模式，提供 start/stream、cancel、status 和 owner 检查；用真实 API 测试验证 idempotency、错误状态码及跨用户拒绝。
- [x] 5.2 将 Session 面板接入现有 assistant-ui/NDJSON adapter，展示文本、允许的工具活动、运行/取消/失败状态；Vitest 验证解析、顺序与错误恢复。
- [x] 5.3 加入真实 Run 的发送、取消、活动 Run 禁止重复发送及刷新后状态/成功 transcript 恢复；Playwright 使用隔离数据库验证浏览器/API 完整流程。
- [x] 5.4 验证编辑器 IndexedDB 草稿、Session 导航和未保存保护未被 Agent 入口破坏；运行相关浏览器回归并保存截图/Trace。
- [x] 5.5 验证重复 submission ID 返回现有 Run 状态、旧 Run 的取消请求不能影响新 Run、Running 断流触发取消而 Committing 断流不撤销提交；未提交流式文本不进入正式历史或持久化客户端缓存。

## 6. 端到端验收与规格核对

- [x] 6.1 运行 Pytest、Vitest、Playwright、TypeScript、Vite build、SQLite/PostgreSQL 并发和迁移回归；逐项记录真实 Core、确定性 TestModel、真实 Ollama/Worker 与 Mock 边界。
- [x] 6.2 执行真实浏览器闭环：Research/Editing/Curator 模式、显式搜索开关、精确读、关键词与语义搜索、Citation、Proposal 候选、取消、失败与刷新恢复；使用隔离合成资料并保留证据。Playwright 证据见 `frontend/test-results/` 中的 RTM closed-loop、cancel 和 failure trace/attachments。
- [x] 6.3 对照 agent-runtime、agent-foundation、context-workspace、session-domain 全部需求和场景检查实现；运行 `openspec validate --all --strict` 并修复范围内偏差。逐项追踪见 `docs/validation/agent-runtime-v1-traceability.md`。
- [x] 6.4 形成最终验证报告，区分确定性框架测试、真实数据库/检索集成、Live Provider 与未验证托管环境；完成后等待人工验收，不自动 Sync/Archive。见 `docs/validation/agent-runtime-v1-report.md`。
- [x] 6.5 完成经授权的非 TestModel 真实模型闭环：隔离 PostgreSQL 中由真实 Ollama Worker 建立合成 Page 索引，经认证 Run API 调用 DeepSeek `deepseek-flash`；实际触发 `search_keywords` 与 `read_page`，返回 Ledger 校验的 Citation，并原子提交成功 Turn。完整请求使用 DeepSeek V4 tokenizer 与锁定 Pydantic AI Core 2.77.0 的实际 Responses 请求构造进行保守预检，叠加协议预算和输出余量；本次 3 次请求的供应商 usage 均低于估算，若未来超估或无 usage 则 fail-closed。逐请求数值及来源 Revision 验证见忽略目录 `.local/rtm01-final-test/live-6.5-results.json`。该估算经本次真实调用校准，不构成所有未来请求/模型行为的数学精确 token 证明。
