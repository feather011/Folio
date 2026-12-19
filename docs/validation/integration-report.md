# Folio 集成验证报告

验证日期 2026-11-23。环境为本地 Windows，Node.js `24.13.1`、npm `11.8.0`、Python `3.12.12`、uv `0.9.18`、Chromium Headless Shell `159.0.8154.6`。前后端依赖分别由 `frontend/package-lock.json` 和 `backend/uv.lock` 锁定。

## 验证结果

| 路径 | 证据类型 | 结果 |
| --- | --- | --- |
| React、TypeScript、Vite、Tailwind、BlockNote shadcn 渲染器、assistant-ui、TanStack Query | 真实本地 | npm 安装和类型检查通过。Vite 成功构建，浏览器加载三栏工作区。shadcn 集成覆盖 BlockNote 渲染器和主题。 |
| BlockNote 编辑与 JSON | 真实本地 | 编辑、保存及刷新回读通过，自定义 `folioCallout` 渲染且保存后仍可读。 |
| BlockNote Markdown | 真实本地 | 导出带二级标题的 Markdown，导入带标题及粗体的 Markdown 并渲染成功。自定义格式与 Obsidian 扩展的往返行为留待后续。 |
| FastAPI / SQLAlchemy / Alembic / SQLite | 真实本地 | SQLite `3.50.4`。健康 API、迁移升级及回退、持久化读写、版本冲突 `409` 和无效请求 `422` 均通过。 |
| SQLAlchemy / psycopg / Alembic / PostgreSQL | 真实本地 | 官方 Docker `postgres:18` 实际运行 PostgreSQL `18.7`。测试通过 psycopg 3 连接，在临时 schema 验证迁移升级、回退、JSONB、保存、重启应用回读和冲突行为。 |
| Agents SDK Function Tool 与前后端通信 | 模型 Mock，其他环节真实运行 | `ScriptedModel` 选择 `read_sample_note`；真实 Runner 执行工具和数据库读取。NDJSON 经 Vite 代理传输，跨 HTTP 响应分块。assistant-ui 显示工具来源、版本、文本和模式。Mock 从实际工具结果摘录文本。 |
| OpenAI 实际模型、SDK Session 与 Tracing 导出 | 未运行托管验证 | 无 OpenAI 凭证。验证模式关闭 Tracing，Demo 使用单轮请求。已阅读 SDK Session、暂停恢复和追踪配置文档。 |
| Supabase 托管 Postgres、Auth、Storage、RLS | 未运行托管验证 | 环境未提供 Supabase 项目及凭证。官方文档核对了直连和 session pooler、JWT/JWKS、私有 bucket、RLS 与迁移所有权。验证步骤见[技术决策](../architecture/technology-decisions.md)。 |

## 可复现的测试

| 命令 | 结果 | 覆盖 |
| --- | --- | --- |
| `npm.cmd run build` | 通过，有包体积提示 | `tsc --noEmit`、React/Vite 生产构建。主 JS 约 1.91 MB，gzip 约 579 KB。 |
| `npm.cmd run test` | 3 通过 | Vitest 覆盖 UTF-8 跨分块、累积文本和工具结果、序列错误和截断。 |
| `uv run --locked pytest -q`，配置本地 `FOLIO_TEST_POSTGRES_URL` | 6 通过 | SQLite 和 PostgreSQL 的迁移及读写，含 Mock 模型的 SDK 工具循环、失败帧和显式 OpenAI 配置校验。 |
| `npm.cmd run test:e2e` | 2 通过 | Chromium 驱动编辑器、保存和刷新、自定义块、Markdown 及工具卡片。第二条用真实浏览器 HTTP 检查工具帧早于结束帧。使用 SDK Mock 模型与真实 SQLite。 |
| `uv run --locked alembic check` | SQLite 和 PostgreSQL 均通过 | 迁移结果与当前 SQLAlchemy metadata 一致。 |
| OpenSpec `2.1.1` `validate --all --strict` | 通过 | 忠实记录已确认需求的三个主规格与技术验证变更。 |

OpenSpec 用官方 npm 包 `@fission-ai/openspec@2.1.1` 按项目运行，使用 core profile 生成 Codex Skills。Codex App Server `skills/list` 的重新扫描确认 `.agents/skills/` 下六个技能均为项目级且已启用。 [OpenSpec 安装文档](https://openspec.dev/docs/installation)。

2026-11-23 用户人工验收通过。收口时复跑构建、Vitest 3 项、Pytest 6 项（SQLite 和本地 PostgreSQL 18.7）及 Playwright 2 项，均通过。5 项 OpenSpec 任务全部完成，已同步 Demo 主规格并归档验证变更。 [Demo 主规格](../../openspec/specs/foundation-demo/spec.md) · [技术验证归档](../../openspec/changes/archive/2026-11-23-validate-technical-foundation/tasks.md)。

## 合同核对

- **笔记和持久化**在浏览器验证编辑和刷新，在 SQLite / PostgreSQL 测试里验证提交后新应用实例回读以及拒绝过期版本。
- **Agent 流**验证相同 `call_id` 的请求与结果合并、文本逐步可读、服务端失败帧和缺少终止帧的客户端处理。
- **验证证据**以环境、依赖锁、测试命令和托管未验证项为依据。架构与权限控制说明见[架构图](../architecture/overview.md)，业务目标主规格见 [OpenSpec](../../openspec/specs/)。

## 下一阶段验证门槛

1. 用获授权的目标 Supabase 项目对有效和非法 JWT、密钥轮换、跨用户访问、连接池和私有 Storage 执行验收。当前 Demo 的 API 没有登录入口或 Workspace 隔离。
2. 使用获得授权的 OpenAI 凭证验证真实模型选工具、延迟、取消后的服务器工作、代理缓冲与可接受的 Tracing 数据。当前 Mock 回答是确定性的数据库摘录，模型表现未测。
3. 在实现 Context 和提案时验证逐次授权、版本冲突、审核事务及历史会话访问规则。完成中文全文搜索评估以及需要保真的 Markdown / 自定义块互操作样例。
4. 前端进入 MVP 后测量冷启动并评估按需加载。当前构建已完成，较大的 JS 包仍需做加载性能验证。
