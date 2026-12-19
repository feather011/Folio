# Proposal

## Why

Folio 已有可复用的 Context 快照、正式资料授权服务和 Agent 运行契约，但没有持久化 Session 身份、线性成功历史或会话级覆盖配置。Session Domain 为后续 Run Manager 提供受控的会话边界，同时避免会话历史变成 Knowledge 权限旁路。

## What Changes

- 持久化归属于一个 owner、Workspace 和固定 Context 的 Session；支持创建、重命名、最近活动排序、切换及确认后永久删除 Session 自有数据。
- Context 只要仍有绑定 Session，就禁止逻辑删除和永久删除；不级联删除 Session。
- 持久保存 Session 正式资料新增/排除、冻结的 Page/Revision 映射和搜索策略覆盖。新增选择器时冻结其当时解析出的 Page/Revision 集合；仅显式更新该选择器才重新捕获。
- 对 Context Snapshot 与 Session 覆盖进行确定性合并：Session 新增资料的 Revision 优先于共享 Context 同页版本；排除优先于包含；不同 Session 选择器为同一 Page 捕获到不同 Revision 时拒绝该次覆盖更新，不静默择一。
- 保留线性成功 Turn。业务消息与 Pydantic AI 原生模型消息分开保存；History Persistence Policy 对消息正文、来源、敏感性及重放资格作选择性持久化。临时输入和不明来源派生内容不得进入持久记录。
- 成功 Turn 原子保存业务消息、可选的合规模型历史及实际运行依据；相同 Run ID 和相同提交摘要幂等返回，冲突摘要拒绝。所有权校验先于幂等重放，幂等查找先于旧 history_version 检查。
- 幂等摘要只覆盖获准持久化的规范化提交内容与冻结策略；被省略的临时/敏感内容不写入，也不参与持久化摘要，避免通过 Hash 间接保存。
- 使用 Pydantic AI Core 2.77.0 `ModelMessagesTypeAdapter` 的窄适配器，不将框架类型泄漏到 Session Domain。
- 增加 Session 管理 UI、Alembic schema 和 SQLite→PostgreSQL 离线迁移支持。

## Capabilities

### New Capabilities
- `session-domain`: owner-scoped Session、配置覆盖、来源冻结、线性成功历史及选择性合规持久化。

### Modified Capabilities

无。Session 通过 CTX-01 与 Agent Foundation 的框架无关契约接入，不改变它们已验收的资料生命周期与授权语义。CTX 删除保护作为 Session 引用带来的关系约束，在本变更中规定并测试。

## Scope Boundary

SES-01 不执行 Agent Run，不实现 Run Manager、单 Session 活动 Run 锁、Tool Gateway、Evidence、Proposal、历史压缩、Session 搜索/归档/分支、历史编辑或重新生成。持久化模型为未来 Run Manager 提供冻结输入和成功提交契约；完整历史组装与最终来源校验仍由后续 Context Engineering/Run Manager 实施。

## Impact

- 后端新增 Session Domain、SQLAlchemy 模型、应用服务、认证 API 与 Pydantic 原生消息适配器；新增 Alembic `0010_session_domain`，并扩展 SQLite→PostgreSQL 离线迁移工具。
- 数据库新增 Session、覆盖、冻结来源、Turn、业务消息、消息来源及可选模型历史记录。Context 与 Session 采用阻止删除的引用约束；正式 Knowledge Revision 以不带外键的来源身份引用保存，避免历史 Session 阻止知识永久删除。
- 前端在已有 Workspace 中提供 Session 管理和成功历史展示，不提供发送/执行入口。
- 测试覆盖 SQLite/PostgreSQL 真实隔离数据库、锁定版 Pydantic AI 2.77.0 确定性序列化、提交幂等和竞争、来源授权、覆盖合并、Context 删除/创建 Session 竞争及迁移完整性。
- 当前 CTX-01 没有 Context 删除 API；本 Change 只定义并实现删除保护契约，不新增 Context 删除能力或 UI。
