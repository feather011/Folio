# Folio KB-03 标签与双向链接

2026-11-24 完成实施与自动化验证。6 项 OpenSpec 任务已完成，2026-11-25 在 KB-05 交接中确认验收并同步归档。 [仓库审计](kb-03-repository-audit.md) · [技术设计与接口](../../openspec/changes/archive/2026-11-25-add-kb-tags-and-page-links/design.md) · [OpenSpec 任务](../../openspec/changes/archive/2026-11-25-add-kb-tags-and-page-links/tasks.md)

## 交付

- Workspace 标签可创建、列表、重命名及确认删除。页面可添加或移除多个标签。重名检查会归一化 Unicode、空白和大小写，显示名保留原大小写。侧栏既可只选标签，也可与关键词组合。
- BlockNote 正文及历史版本能渲染内部页面链接。选择器用当前活动知识树显示目标标题及路径，点击链接复用按 ID 导航和草稿保护。活动链接显示实时标题，回收时暂不可用，永久删除后显示插入时的标题和失效状态。
- 反向引用查询按当前已保存正文和当前活动状态展示来源、目录和唯一来源计数。新链接目标在写入前验证身份、Workspace 和活动 Page 类型。条件更新正文版本、追加快照、刷新关系索引在同一事务中执行。恢复正文快照复用该事务。

## 迁移和本机预览

`0005_workspace_classification.py` 从 Alembic `0004` 添加 `workspace_tags`、`page_tags`、`page_links`。复合外键及唯一约束隔离 Workspace。清空回收站时级联删除被永久删除来源的标签和出站关系。目标永久删除后，引用状态和标题快照留在来源正文中。

在专用库运行 `uv run --locked alembic upgrade head`。使用 SQLite 在线备份创建本机预览副本，再运行迁移。以只读方式核对原库仍是 `0004`，副本为 `0005`，两份库的 Workspace、节点、快照、回收站和 Demo 记录一致。Chromium 已实测打开副本中的既有页面、标签入口、内链选择器、历史和反向引用。 [KB-03 预览](http://127.0.0.1:5196/)

预览使用独立本机令牌，保存在 Git 忽略目录 `.local/kb-03-8x0p6y7/preview-access.txt`。

## 自动化结果

| 检查 | 实际命令 | 结果 |
| --- | --- | --- |
| Pytest 全量 | `uv run --locked pytest -q --tb=short --basetemp <隔离目录>/pytest-full --junitxml <隔离目录>/pytest.xml` | 79 通过，SQLite 37、PostgreSQL 37、其他 5 |
| Vitest 全量 | `npm.cmd run test` | 26 通过 |
| Playwright 全量 | `npm.cmd run test:e2e -- --trace on --output <隔离目录>/playwright --reporter=line,html` | Chromium 14 通过 |
| TypeScript / Vite | `npm.cmd run build -- --outDir <隔离目录>/dist` | 通过，Vite 保留主包体积警告 |
| OpenSpec | `openspec.cmd validate --all --strict` | 8 项通过 |

后端用了独立 SQLite 文件和本地 Docker PostgreSQL 18。覆盖从 0004 升级、重名并发、组合筛选路径、跨所有者与 Workspace 拒绝、失效引用、恢复快照和索引失败回滚。Playwright 新增场景走真实本机 API 和独立 SQLite，覆盖标签管理、内链导航、草稿保护、去重、改名、移动、回收、恢复和永久删除。原有 Demo Agent 流和个别错误用例沿用 Mock。KB-01 搜索、KB-02 草稿及历史的原有浏览器回归均通过。

产物在 Git 忽略目录 `.local/kb-03-8x0p6y7/`。Pytest XML 为 `pytest.xml`，浏览器报告为 `playwright-report/index.html`，各用例 Trace 位于 `playwright/`。

## 文件清单

| 范围 | 新增 | 修改 |
| --- | --- | --- |
| 迁移与后端 | `backend/migrations/versions/0005_workspace_classification.py`、`backend/folio/workspace_tags.py`、`backend/folio/page_links.py` | `backend/folio/knowledge_tree.py`、`backend/folio/page_search.py` |
| 前端 | `workspace-tags.tsx`、`tag-state.ts`、`page-link-schema.tsx`、`page-link-state.ts`、`page-links.tsx` | `knowledge-workspace.tsx`、`workspace-api.ts`、`workspace-search.tsx`、`search-state.ts`、`page-editor.tsx`、`page-history.tsx`、`local-page-drafts.ts`、`workspace-trash.tsx`、`styles.css` |
| 测试 | `backend/tests/test_workspace_tags.py`、`backend/tests/test_page_links.py`、`frontend/src/tag-state.test.ts`、`frontend/src/page-link-state.test.ts` | `frontend/tests/workspace-entry.spec.ts` |
| 文档及规格 | 本报告、`docs/validation/kb-03-repository-audit.md`、`openspec/changes/archive/2026-11-25-add-kb-tags-and-page-links/` | `README.md`、`docs/product/knowledge-base-progress.md` |

## 人工验收

1. 打开 [本机预览](http://127.0.0.1:5196/)。在「标签管理」创建并重命名一个测试标签，到任意测试页面添加。仅用标签筛选，再加关键词确认取交集。
2. 在测试页正文中点「插入页面链接」，按标题和路径选另一篇测试页。同页插入两处后保存，点击进入目标页，确认反向引用只显示一个来源并可返回。
3. 重命名或移动目标，检查原链接显示新标题且跳到新位置。把临时目标移入回收站、恢复，再用另一份临时数据检查清空后的失效占位。

## 已知限制和工作区状态

搜索一次可选一个标签，沿用最多 50 条结果的规则。历史和草稿保存内部链接的 BlockNote JSON，跨应用的 Markdown 或 HTML 互操作留待后续。未实测超大知识库性能和 Chromium 之外的浏览器。

本地 `main` 仍在 `aface10`，先前的未提交改动与 KB-03 均在工作区，暂存区为空。KB-03 等待人工验收后同步及归档。
