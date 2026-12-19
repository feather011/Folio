# Folio MVP-01.5 · Knowledge Experience

## Why

冻结后的 Folio 已支持正文搜索、草稿恢复和历史版本。日常使用仍需要更直接的目录与页面定位，以及更可靠的浏览器草稿存储。

## What Changes

- 新增 Workspace 内的标题快速定位，支持快捷键和键盘选择。Folder 和 Page 都能命中，结果展示类型和完整所在路径，按节点 ID 定位。
- 将未保存正文迁移到 IndexedDB。按所有者、Workspace、Page 和编辑会话保存，兼容已有草稿，保留并发冲突和保存过程中新增的输入。
- 沿用历史列表、时间、只读预览、对比和恢复入口。为当前版本与过期恢复补齐可观察反馈，并回归验证不可变快照、恢复事务和并发检查。
- 增加可点击的页面面包屑和最近打开页面。所有入口沿用现有的未保存内容保护。
- 标题快速定位独立于已验收的正文及标签搜索。语义检索和 Agent 属于后续阶段。

## Capabilities

### New Capabilities

### Modified Capabilities

- `knowledge-workspace` 增加标题快速定位、面包屑和最近页面，更新草稿持久化与恢复规则，明确历史版本与恢复状态。 [现有知识库主规格](../../../specs/knowledge-workspace/spec.md)

## Impact

- 前端在现有 React Workspace 和 BlockNote 编辑流程上扩展导航及草稿存储。IndexedDB 拟采用 `idb` 的 Promise API，依赖与锁文件在实施时一并验证。
- 复用 FastAPI 的授权节点列表和正文版本接口。正文快照、标签、回收站及搜索沿用现有 SQLAlchemy 数据模型。本变更无需服务端数据库迁移。
- 既有 MVP-01 和 Workspace Trash 已同步并归档。实现与验收完成后，以本 Change 为单位核对增量、同步主规格及归档，代码、测试和相应规格一起提交。提交与推送各自需要授权。
- 提案按独立入口、草稿存储、历史体验和导航组成验收切片。标题匹配细节、最近页数量和草稿候选处理作为可审核设计记录在 [技术设计](design.md)。
