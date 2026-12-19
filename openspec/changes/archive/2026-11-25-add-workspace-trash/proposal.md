# Workspace 回收站

## Why

当前删除有子项的节点需要逐项移动或删除，整理一整组笔记时会反复操作。可恢复的批量删除能让用户一次处理整棵子树，也能在只想去掉某一层级时保留其中的笔记。

## What Changes

- 删除 Folder 或 Page 时，默认把直接子项提升到当前节点原来的位置，并把当前节点移入回收站。已有子项及其后代继续可用。
- 用户可以显式选择将整个子树移入回收站。恢复时保留原有节点 ID、子树结构、已保存正文和历史版本。
- 恢复优先回到原父节点。原父节点不可用时恢复到所属 Workspace 根目录。已经提升的子项留在当前位置。
- 每个 Workspace 提供回收站列表、按条目恢复和清空。只有明确确认清空才永久删除回收站中的节点和正文历史。
- **BREAKING** 现有节点删除的效果从永久删除叶子节点改为移入回收站。普通知识树和正文 API 隐藏回收站中的节点。该变更以 `implement-knowledge-workspace-foundation` 为前置基线，待 MVP-01 通过验收并同步到主规格后再 Apply。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `knowledge-workspace` 将叶子删除规则替换为可恢复删除、子树恢复和经确认的清空，同时明确回收站数据的可见范围。

## Impact

- React 工作区增加删除选项、影响范围预览、回收站入口与恢复、清空操作。
- FastAPI 和知识服务沿用 Workspace 所有者校验与写事务，扩展现有节点删除并提供回收站 API。
- Alembic 在现有知识树上增加回收站成员关系，保留正文历史和现有节点 ID。继续覆盖 SQLite、PostgreSQL 与真实 Chromium。
- Agent、Context Workspace、外部资料和引用展示的生命周期沿用各自的规划范围。
