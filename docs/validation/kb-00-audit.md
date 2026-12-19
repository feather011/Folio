# Folio KB-00 能力审计

## 基线

- 审计开始时，本地 `main` 为 `aface10`。暂存区为空，工作区已有切片 4、回收站、测试及相关 OpenSpec 文档的未提交改动。
- OpenSpec 的 MVP-01 和回收站 Change 分别为 14/14 和 9/9，均保持打开。主规格已经记录 MVP-01，回收站产品规则位于独立 Change。
- React、Vite、TanStack Query 和 BlockNote 构成知识库界面。FastAPI 以服务端身份和 Workspace 归属约束 SQLAlchemy 查询。Alembic 基线为 `0004`，包含 Workspace、节点、正文快照和回收站，支持 SQLite 与 PostgreSQL。

## 能力盘点

| 能力 | 状态 | 已有实现与缺口 |
| --- | --- | --- |
| 标题和正文搜索 | 尚未实现 | 主规格已约定搜索，正式知识库只有树列表、按 ID 读写和版本读取。缺少正文检索 API、结果摘要和搜索入口。 |
| 草稿 | 部分实现 | 未保存正文留在编辑器内存中。退出或切页有保护，刷新有离开提醒。遇到版本冲突可复制草稿。刷新或浏览器异常退出后没有持久化草稿恢复。 |
| 保存 | 已完整实现 | 当前手动保存路径具备未保存、保存中和已保存状态，显示提交失败，并通过 `409` 保留冲突草稿。 |
| 版本 | 部分实现 | 每次成功保存追加不可变快照，已有历史列表和指定版本的读取 API。正式界面显示当前版本，历史浏览与恢复为后续缺口。回收站恢复的是页面和已有版本记录。 |
| 标签 | 尚未实现 | 当前节点和正文模型没有标签关联，也没有标签筛选入口。 |
| 双向链接 | 尚未实现 | 编辑器可保存普通链接。没有按 Page ID 建立的知识引用、反向引用表或反向引用界面。 |
| Markdown 导入导出 | 部分实现 | Demo 能在单篇示例笔记中转换 Markdown。正式知识库的单页导出、Workspace 导出和目录导入仍待实现。 |

## 代码与既有测试

- `backend/folio/knowledge_tree.py` 提供活动节点、移动、回收站、正文和历史。授权来自 `backend/folio/auth.py`，Workspace 所有者解析与查询由现有 Workspace 服务提供。
- `frontend/src/knowledge-workspace.tsx` 管理树和当前页，`page-editor.tsx` 与 `page-draft.ts` 管理保存、草稿状态和冲突，`workspace-trash.tsx` 管理恢复与清空。Demo 中的转换在 `workspace.tsx`。
- 现有 Pytest 覆盖迁移、权限、版本与事务，Vitest 覆盖编辑和树状态，Playwright 覆盖登录、导航、并发保存、回收站和 Demo。搜索尚无测试。上一轮记录的全量结果为 Pytest 50、Vitest 9、Playwright 8。见 [回收站验证](workspace-trash-report.md)。

先交付 KB-01 搜索。上述草稿、历史界面、标签、知识引用及正式导入导出缺口分别留给 KB-02 至 KB-04。
