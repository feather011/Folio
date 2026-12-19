# MVP-01 Proposal

## Why

技术 Demo 已证明编辑器和持久化链路可用。Folio 现在需要一个单用户能实际组织、编辑和保存笔记的知识库，并为将来的账户隔离建立数据边界。

## What Changes

- 进入正式知识库时验证本机单用户令牌，使用服务端解析出的稳定所有者 ID 创建或打开默认 Workspace。
- 在知识树中创建、重命名、移动和删除 Folder 与 Page。统一校验父级类型、归属和循环引用。
- 打开和编辑 Page，保存 BlockNote JSON 并记录不可变正文版本。提供历史读取 API 和写入冲突反馈。
- 验证完整浏览器流程、租户边界、迁移和并发写入。用户可独立使用知识库。

### GrillMe 已确认

| 决定 | MVP-01 行为 |
| --- | --- |
| 单用户身份 | 本机令牌映射到稳定的所有者 ID。 |
| Workspace | 首次提供一个默认 Workspace。模型允许一人拥有多个，创建和切换界面留后。 |
| 删除 | 有子项的节点必须先清空。允许删除无子项的 Folder 或 Page。 |
| 版本 | 每次成功保存追加正文快照。提供历史读取 API，编辑器展示当前版本和冲突。 |
| Demo 数据 | 保留现有 Demo 数据，正式 Workspace 从空树开始。 |

### 范围之外

Context Workspace 完整功能、Agent 修改提案、全文搜索与双向链接、多用户共享与协作、完整知识库导入导出、Supabase Auth、历史浏览界面和版本恢复。Workspace 共享角色及旧会话处理沿用产品简报中的待定状态。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `knowledge-workspace` 增加单用户入口、可操作的知识树、页面版本快照和授权验收场景。

## Impact

- 前端复用 React 工作区布局、BlockNote 和 TanStack Query，加入令牌入口、知识树和按页面加载的编辑器。
- 后端在 FastAPI 中加入身份依赖和 Workspace、节点、页面、历史接口。应用服务统一负责数据归属与持久化。
- Alembic 增加 Workspace、知识节点和页面版本表。保留原 Demo 数据和可显式运行的验证路径。继续使用已锁定的 SQLite、PostgreSQL 驱动与测试工具。
