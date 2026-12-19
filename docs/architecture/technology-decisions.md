# Folio 技术决策

基线核验日期 2026-12-09。Folio V1 面向本机个人使用，不以 Supabase 或在线多用户部署作为当前产品假设。下表中的依赖版本来自仓库 manifest/lock；托管服务段落是未来部署评估背景，不代表已接入或已验收。

## 版本与用途

| 组件 | 当前固定版本或用法 | 取舍 |
| --- | --- | --- |
| React / React DOM / TypeScript | `19.3.1` / `19.3.1` / `7.0.2` | 使用 React SPA。编译器和 React 类型依赖独立锁定。 |
| Vite / React 插件 | `8.3.8` / `6.3.0` | 开发时代理 `/api`，在浏览器中验证与 FastAPI 的同源通信。 |
| Tailwind CSS / shadcn/ui | `4.3.5` / BlockNote shadcn 渲染器 | Vite 加载 `@tailwindcss/vite`。shadcn/ui 提供组件源码与主题约定，由项目维护引入的组件。 |
| BlockNote | `@blocknote/core`、`react`、`shadcn` 均为 `0.57.0` | 原生 Block JSON 保存编辑语义，Markdown 用于导入导出。 |
| assistant-ui | `@assistant-ui/react 0.15.38` | 复用会话、输入、取消和消息渲染 primitives。Python 协议由 Folio Adapter 定义。 |
| TanStack Query | `5.108.3` | 管理笔记加载和保存结果。流式消息由 assistant-ui 管理。 |
| Python / FastAPI / Pydantic / Uvicorn | `3.12` / `0.165.0` / `2.14.4` / `0.54.0` | 路由与请求校验、Pydantic 返回模型与 NDJSON 流。 |
| Pydantic AI Core / Harness | `pydantic-ai==2.77.0`; `pydantic-ai-harness==0.77.0` | Core 原生 Agent、typed deps、tools、stream/cancel 和 TestModel；Harness 只通过 Folio 服务器端 allowlist 按需挂载。未启用显式 extras。 |
| SQLAlchemy / psycopg / Alembic | `2.1.9` / `3.3.9` / `1.20.1` | 业务事务走 SQLAlchemy，迁移用 Alembic。SQLite 支撑无凭证运行，PostgreSQL 使用 psycopg 3。 |
| Supabase PostgreSQL / Auth / Storage | 托管服务版本由目标项目确定 | 本地 Demo 未安装 Supabase 客户端。接入时固定客户端版本并验证项目签名、连接和权限策略。 |
| Vitest / Pytest / Playwright | `5.1.1` / `9.2.0` / `1.65.1` | 分别覆盖帧解析、服务集成和浏览器交互。 |

React 19 在 BlockNote、assistant-ui 和 TanStack Query 的 peer 范围内。BlockNote shadcn 渲染器的 Tailwind peer 为 `^4.1.12`。Vite 8 使用 Node 24 运行，React 插件与 Vitest 声明支持 Vite 8。直接依赖见 manifest，完整解析结果见锁文件。 [React 发布日志](https://react.dev/blog)、[TypeScript 文档](https://www.typescriptlang.org/docs/)、[Vite 要求](https://vite.dev/guide/)、[Tailwind 的 Vite 集成](https://tailwindcss.com/docs/installation/using-vite)、[shadcn Vite 安装](https://ui.shadcn.com/docs/installation/vite)、[TanStack Query](https://tanstack.com/query/latest/docs/framework/react/overview)、[Vitest](https://vitest.dev/guide/)、[Pytest](https://docs.pytest.org/en/stable/)、[Playwright](https://playwright.dev/docs/intro)。

## BlockNote

- React 使用 `useCreateBlockNote`，异步加载后用 `initialContent` 创建编辑器，由 `BlockNoteView` 渲染并通过 `onChange` 读 `editor.document`。shadcn 主题补齐 Tailwind token 和组件路径 `@source`。 [React 安装](https://www.blocknotejs.org/docs/getting-started)、[shadcn 集成](https://www.blocknotejs.org/docs/getting-started/shadcn)、[保存与加载](https://www.blocknotejs.org/examples/backend/saving-loading)。
- 采用原生 JSON，保存块 ID、层级、属性和内容。生产 schema 设计需考虑旧块类型读取与迁移。`tryParseMarkdownToBlocks` 和 `blocksToMarkdownLossy` 支持基础互操作，自定义块、部分嵌套和样式需要专门定义导出语义。 [格式互操作](https://www.blocknotejs.org/docs/foundations/supported-formats)、[Markdown 导入](https://www.blocknotejs.org/docs/features/import/markdown)、[Markdown 导出](https://www.blocknotejs.org/docs/features/export/markdown)。
- 通过 `createReactBlockSpec` 和 `BlockNoteSchema.create` 注册自定义块。Demo 用一款带样式的提示块验证渲染及 JSON 回读。Obsidian Wiki 链接及 YAML frontmatter 的转换约定留给 MVP。 [自定义块](https://www.blocknotejs.org/docs/features/custom-schemas/custom-blocks)。

## Pydantic AI 与 assistant-ui

- Foundation 直接使用 `pydantic-ai==2.77.0` 与 `pydantic-ai-harness==0.77.0`，Harness 0.77.0 的 metadata 锁定 `pydantic-ai-slim==2.77.0`。`uv tree` 在 Python 3.12 环境解析为 118 个 package；没有选择包 extras。`pydantic-ai` meta distribution 默认会解析多个 Provider 依赖，后续若要收窄安装面，应单独评估改用 slim distribution 的变更。
- Core 实际入口：`pydantic_ai.Agent`、`RunContext[Deps]`、`@agent.tool`、`Agent.run_stream_events()`、`pydantic_ai.models.test.TestModel`。Foundation 使用 Core 管理模型循环、工具执行、流式事件及取消；Folio 只将事件映射到自己的协议。
- Harness 实际入口：`pydantic_ai_harness.ToolBudgets` 是 0.77.0 中真实 Capability；通过 `Agent(capabilities=[...])` 挂载。`CapabilityAllowlist` 只查找服务端登记的 ID，客户端不提供 Python 类或 import 路径；生产默认集合为空。Typed dependencies 和 Capability 不是沙箱，所有业务读取仍由 Folio 服务授权。
- 源码核对基于本机锁定 wheel：Core `pydantic_ai/agent/abstract.py` 的 `run_stream_events`；`pydantic_ai/capabilities/abstract.py` 的 `for_run`、run hooks 和 `wrap_tool_execute`；Harness `pydantic_ai_harness/tool_budgets/_capability.py` 的 `ToolBudgets.for_run` 与 `wrap_tool_execute`。这验证接口和生命周期，不代表真实 Provider 或托管服务验证。
- Demo 的依赖范围仍只有一个示例笔记的只读函数。无凭证模式使用 Core `TestModel`；显式配置的 OpenAI 模式将模型名映射到 Core 的 `openai:<model>` Provider。Live Provider 未验证且未在自动化测试中调用。

### 协议适配

| Core stream event | Folio NDJSON v1 | assistant-ui LocalRuntime |
| --- | --- | --- |
| `PartDeltaEvent(TextPartDelta)` | `text-delta` envelope，携带 `item_id` 和增量 | 在相同文字项上累积后提交完整内容快照。 |
| `FunctionToolCallEvent` | `tool-started`，携带 `call_id`、名称和参数 | 创建同 ID 的 `tool-call` 消息项。 |
| `FunctionToolResultEvent` | `tool-completed`，携带 `call_id` 和允许展示的摘要 | 原位补入结果、来源和工具状态。 |
| Run result / failure / cancellation | `run-completed` / `run-failed` / `run-cancelled` | 结束消息、显示安全错误；AbortSignal 取消 Fetch 并中断服务器执行。 |

每行 envelope 包含 `schema_version`、`run_id`、递增 `sequence`、`type` 和 `payload`。前端通过 `ChatModelAdapter.run` POST 并传入 `AbortSignal`，校验协议版本和顺序后适配 LocalRuntime。框架事件和原始异常不会直接出现在浏览器。当前 UI 本地保留会话；服务端 Session 由后续阶段设计。 [Core streaming](https://ai.pydantic.dev/agent/)、[Core function tools](https://ai.pydantic.dev/tools/)、[Harness](https://ai.pydantic.dev/harness/)、[assistant-ui LocalRuntime](https://www.assistant-ui.com/docs/runtimes/custom/local-runtime)、[FastAPI StreamingResponse](https://fastapi.tiangolo.com/advanced/custom-response/#streamingresponse)。

## 未来托管部署评估（当前未实施、未验证）

以下内容保留为未来路线的技术调研，不属于当前个人版 V1 的架构承诺。若产品转向远程托管或多人共享，须另行制定产品、安全和运维规格，并以目标 Supabase 项目实测。

| 能力 | 决策 | 目标环境验收 |
| --- | --- | --- |
| PostgreSQL | `postgresql+psycopg://...`。持久 FastAPI 服务使用直连，IPv4-only 时用 session pooler。云连接启用 TLS 并验证证书及主机名。限制 SQLAlchemy 池大小。迁移优先用直连和独立 DDL 角色。 | 核验实际网络、TLS、连接池预算与部署环境，确认运行角色可用。 |
| Auth | React 用 Supabase Auth 登录和刷新，每个业务请求带 Bearer access token。FastAPI 验签用项目 `/auth/v1/.well-known/jwks.json`，固定 issuer、audience、允许的非对称算法，校验 `exp` 和 `sub`，处理 key 轮换。兼容旧 HS256 项目时，用 Supabase Auth 服务校验用户。 | 测试有效、过期、异项目、签名异常和密钥轮换。依据已验证 `sub` 查询业务权限。 |
| Storage | 使用 private bucket。FastAPI 校验业务权限后确定对象路径，规约为 Workspace/Context/附件 ID。小文件用标准上传；若选签名直传，由用户作用域客户端签发并确认落地，写入附件元数据。下载经用户 JWT 与 Storage RLS 或短时签名授权。 | 用两个用户验证上传、下载、错误路径及撤销后的访问。签名 URL 的既有访问持续到过期，签发时相应限制生命周期。 |
| RLS | 业务数据走 FastAPI，优先用不暴露给 Data API 的 schema。所有业务表的读写都按 Workspace 校验。数据库纵深防御使用非所有者、无 `BYPASSRLS` 的运行角色，以及对 `SELECT`、`INSERT`、`UPDATE`、`DELETE` 明确定义的策略。直连 SQLAlchemy 不自动注入 JWT，应在事务内设置服务验证过的身份，由 RLS 策略读取。Storage 使用 `storage.objects` 的用户 JWT 策略。 | 以实际运行角色验证同租户和跨租户、缺少 identity、池复用和事务回滚。单独验证 Storage RLS。平台管理员或 `service_role` 的行为无法代表用户 RLS。 |
| 迁移 | Alembic 单独拥有应用 schema，禁止运行时自动修表。平台专有对象如 `storage.objects` 的策略由后续 Supabase 平台迁移维护。两条轨道分属不同对象，记录执行顺序。 | 用空独立环境完成升级、回退检查和策略验证。 |

[Supabase PostgreSQL 连接](https://supabase.com/docs/guides/database/connecting-to-postgres)、[SQLAlchemy psycopg 方言](https://docs.sqlalchemy.org/en/21/dialects/postgresql.html#module-sqlalchemy.dialects.postgresql.psycopg)、[Alembic](https://alembic.sqlalchemy.org/en/latest/tutorial.html)、[JWT 与 JWKS](https://supabase.com/docs/guides/auth/jwts)、[签名密钥](https://supabase.com/docs/guides/auth/signing-keys)、[FastAPI Security](https://fastapi.tiangolo.com/tutorial/security/first-steps/)、[Storage 访问控制](https://supabase.com/docs/guides/storage/security/access-control)、[标准上传](https://supabase.com/docs/guides/storage/uploads/standard-uploads)、[私有下载](https://supabase.com/docs/guides/storage/serving/downloads)、[RLS](https://supabase.com/docs/guides/database/postgres/row-level-security)、[平台迁移](https://supabase.com/docs/guides/deployment/database-migrations)。
