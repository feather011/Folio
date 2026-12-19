## Why

在实现 Folio 的知识管理功能前，先验证编辑器持久化、Agent 工具调用和 React 流式展示能否组成一条可重复运行的本地链路。

## What Changes

- 验证 BlockNote 的 React 编辑、原生 JSON 保存、Markdown 转换和自定义块。
- 验证 FastAPI 的健康检查、输入校验、存储路由与流式响应。
- 验证 OpenAI Agents SDK 的 Runner、函数工具和流事件。核对 Session 和 Tracing 接入。
- 验证 assistant-ui 的自定义 Runtime，以及通过 HTTP 从 React 到 FastAPI 的文本和工具结果展示。
- 实测 SQLite 和本地 PostgreSQL。核对 Supabase 的连接、Auth、Storage、RLS 及迁移接入方案，记录托管验证条件。
- 汇总固定版本、兼容性、执行证据、Mock 边界及待验证项。

## Capabilities

### New Capabilities

- `foundation-demo` 提供用于验证本地编辑、持久化和 Agent 事件集成的最小工作区。

### Modified Capabilities

无。

## Impact

新增 React 前端、FastAPI 后端和 Alembic 初始迁移。该变更可独立运行，供后续 MVP 规格引用。
