# Folio KB-03 仓库审计

2026-11-24，实施前基线为本地 `main` 的 `aface10`。工作区已有回收站、KB-01、KB-02 等未提交成果，暂存区为空。审计只读取实现并在独立数据库中回归。

## 现有实现

| 范围 | 实际观察 | KB-03 切入点 |
| --- | --- | --- |
| Workspace、Folder、Page | 后端用认证所有者选择 Workspace。Folder 和 Page 共用 `workspace_nodes`，父级有 Workspace 复合外键和节点类型检查。 | 复用作用域检查、Workspace 写锁和节点 ID。 |
| 正文与 BlockNote | 已安装 0.57.0，保留默认 BlockNote 内容和 Folio Callout。正式编辑器和历史均使用原生 JSON。原生外链可用，未发现内部页面链接类型或入口。 | 扩展正式 schema，验证旧正文、外链和历史可继续读取。 |
| 历史与草稿 | `page_revisions` 保存不可变正文。保存和历史恢复共用版本条件更新；浏览器草稿按账户、Workspace、Page 和实例隔离。 | 索引更新和正文快照处于同一事务。所有跳转复用草稿保护。 |
| 全文搜索 | 服务从活动 Workspace 节点与当前快照提取标题和正文，返回页面 ID、摘要及路径。前端已防抖、支持重试，并按 ID 定位。 | 在现有搜索增加标签条件，沿用文本排序和导航。 |
| 回收与永久删除 | Alembic 当前最高版本 `0004`。软删保留节点及快照，恢复保留 ID，清空回收站永久删除节点及所属快照。 | 标签关联和反向引用按活动状态过滤，永久删除时清理源关联。 |
| 标签与反向引用 | 未发现标签模型、关联表、管理入口、引用索引或现成 API。 | 新增标签、页面关联与派生引用表，优先复用现有服务接口。 |
| 前端与测试 | 当前 React / TanStack Query 已处理节点、搜索、回收站、编辑及历史缓存。Pytest 支持 SQLite 和 PostgreSQL，Playwright 以独立 SQLite 启动两套本地应用。 | 新增权限、事务、状态和端到端用例，保持既有测试。 |

实测类型声明包含自定义行内节点和在编辑器选区插入行内内容的接口。 [BlockNote 自定义行内节点](https://www.blocknotejs.org/docs/features/custom-schemas/custom-inline-content) · [内容操作](https://www.blocknotejs.org/docs/reference/editor/manipulating-content)

## OpenSpec 状态

KB-00 完成，KB-01 人工验收通过并已归档。KB-02 的 5 项实现任务完成，仍待人工验收。当前回收站和 KB-02 的细化行为分别由各自的未归档 Change 记录，KB-03 基于它们实际实现审计，并保留原有验收状态。 [阶段进度](../product/knowledge-base-progress.md) · [知识库主规格](../../openspec/specs/knowledge-workspace/spec.md)

## 本轮重跑的实施前基线

| 命令 | 实际结果 |
| --- | --- |
| `uv run --locked pytest -q --tb=short --basetemp <隔离目录>/pytest --junitxml <隔离目录>/pytest.xml` | 63 通过，SQLite 29、PostgreSQL 29、其他 5。 |
| `npm.cmd run test` | Vitest 19 通过。 |
| `npm.cmd run test:e2e -- --trace retain-on-failure --output <隔离目录>/playwright --reporter=line,html` | Chromium 12 通过。 |
| `npm.cmd run build -- --outDir <隔离目录>/dist` | TypeScript 和 Vite 通过，Vite 报告主包体积警告。 |

SQLite 和本地 Docker PostgreSQL 均使用隔离测试数据。浏览器覆盖了真实本地 Workspace API，已存在的 Agent Demo 与个别异常场景沿用 Mock。产物位于 Git 忽略目录 `.local/kb-03-audit-q53twp2/`。

标签模型、API、前端交互及生命周期见 [KB-03 技术设计](../../openspec/changes/archive/2026-11-25-add-kb-tags-and-page-links/design.md)。上表为现有功能的基线，本轮 KB-03 的新功能和迁移由实施任务逐项验证。
