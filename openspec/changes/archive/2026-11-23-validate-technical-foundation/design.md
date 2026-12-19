## Context

Folio 的技术验证聚焦于一条可执行链路。正式产品的领域决定记录在产品简报。

## Goals / Non-Goals

验证本地 BlockNote JSON 读写、Markdown 互操作、自定义块、SDK 工具执行和 assistant-ui 流式展示。多用户、完整知识库、提案和外部资料接入属于后续功能规格。

## Decisions

- 使用 React、TypeScript、Vite、Tailwind、shadcn/ui 和 BlockNote shadcn 渲染器。TanStack Query 缓存笔记请求，assistant-ui LocalRuntime 管理 Demo 会话展示。
- 使用 FastAPI、Pydantic、SQLAlchemy、Alembic 和 Agents SDK。持久化默认使用本地 SQLite，仍使用 PostgreSQL 方言及 psycopg 验证可切换路径。
- 采用 POST 和 NDJSON。FastAPI 将 SDK 文本增量及语义工具项映射成应用事件。React 的 `ChatModelAdapter` 解析事件并逐次提供累积消息。应用服务持有笔记读取能力。
- 无凭证模式使用 SDK ScriptedModel，编排、工具、数据库、服务端和前端流链路照常运行。显式启用的 OpenAI 模式使用同一 Adapter。
- Supabase 目标接入采用受限数据库运行角色、Auth JWKS 验签和私有 Storage。应用角色和策略需在目标项目验收。兼容性依据及接入细节集中记录在 `docs/architecture/technology-decisions.md`。

## Risks / Trade-offs

- 文本和工具事件的映射需要契约测试。关闭连接时取消 SDK 运行，流中断时显示错误。
- JSON 保留编辑器语义。Markdown 转换有格式损失，需要单独验证。
- 本地数据库与模型 Mock 无法提供托管服务的认证、访问策略、运行延迟和真实模型行为证据。
