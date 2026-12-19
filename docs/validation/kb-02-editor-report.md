# Folio KB-02 编辑可靠性与历史版本

2026-11-24 用户确认依据自动化验证结果验收通过。草稿恢复、历史对比和恢复规则已同步到知识库主规格，KB-02 Change 已归档。 [阶段进度](../product/knowledge-base-progress.md) · [知识库主规格](../../openspec/specs/knowledge-workspace/spec.md) · [KB-02 归档](../../openspec/changes/archive/2026-11-24-add-kb-editor-reliability/tasks.md)

## 交付和数据流

- BlockNote 编辑事件将正文和基准版本同步写入浏览器。存储按经认证的账户、Workspace、Page 和编辑实例隔离。打开页面时先显示服务器正文。用户选择恢复后，前端重新读取服务器版本再加载草稿。如果基准已过期，用户可以复制草稿、加载最新正文或明确采用最新基准后手动保存。
- 保存成功只清理已保存的草稿内容。请求发出后继续编辑时，仍未提交的输入会以新基准保存到本机。保存失败或返回冲突时保留草稿。存储写入失败时编辑器提示用户保存或复制当前内容。
- 历史版本面板使用列表和详情 API，显示时间并以只读 BlockNote 完整预览。对比模式并排显示选中快照与当前已保存正文。面板打开时，编辑器里的草稿继续独立保留。
- 确认恢复后，React 将所选快照和预期当前版本送到 FastAPI。知识服务验证所有者、Workspace、活动页面及源快照，再用与保存相同的条件更新和追加事务写入新快照。成功后前端更新正文、版本、历史列表和搜索缓存。页面标题和父级沿用现有值。

数据库沿用 Alembic `0004` 和既有正文版本表。无需新增迁移或依赖。

## 自动化验证

| 检查 | 实际命令 | 结果 |
| --- | --- | --- |
| 后端全量 | `uv run --locked pytest -q --tb=short --basetemp <隔离目录>/pytest-final --junitxml <隔离目录>/pytest.xml` | 63 通过，0 失败，0 跳过。SQLite 29，PostgreSQL 29，其他 5 |
| 前端单测 | `npm.cmd run test` | 19 通过，0 失败，0 跳过 |
| Chromium 全量 | `npm.cmd run test:e2e -- --trace on --output <隔离目录>/playwright-final --reporter=line,html` | 12 通过，0 失败，0 跳过 |
| TypeScript 和 Vite | `npm.cmd run build -- --outDir <隔离目录>/dist-verified` | 通过。Vite 报告主包体积警告 |
| OpenSpec | `openspec.cmd validate --all --strict` | 7 项通过 |

Pytest 使用临时 SQLite 文件和独立 Docker PostgreSQL 18 容器内的临时 schema。测试覆盖旧快照不变、恢复后的搜索结果、越权请求，以及同一版本上保存与恢复只能有一个成功。

Playwright 在独立 SQLite 和真实本机 Workspace API 上验证刷新、关闭重开、保存期间继续编辑、过期草稿、历史对比、恢复后的刷新和搜索回归。保存失败分支注入一次 `503`，保存期间继续输入的测试只延迟请求，随后仍由真实 API 写入。Demo Agent 流和已有搜索错误场景继续使用各自的 Mock。本机验收预览已用真实 Chromium 确认进入原 Workspace、显示搜索入口并可打开历史列表及对比。该预览检查只读取现有笔记。

验证产物位于 Git 忽略目录 `.local/kb-02-9r3fy96/`。HTML 报告为 `playwright-report/index.html`，对应截图附在历史对比用例，Trace 在 `playwright-final/` 各用例目录。草稿的可用性取决于同一浏览器配置和站点存储。尚未实测浏览器进程强制终止及其他浏览器。

## 人工验收

1. 打开 [本机预览](http://127.0.0.1:5194/)，沿用原开发令牌，选择一篇测试笔记。编辑后不保存，刷新并重新打开该页。确认服务器正文先显示，再点「恢复草稿」，确认出现未保存提示。
2. 点「保存正文」，刷新后确认正文保留，原草稿恢复入口消失。
3. 为测试笔记再保存一版不同的正文。打开「历史版本」，选择上一版并勾选「对比当前版本」。确认两侧正文都只读。点「恢复为新版本」并确认，核对版本号递增、旧版本仍可查看、刷新后正文一致。
4. 在两个标签页打开同一篇测试笔记。在一处留下未保存草稿，在另一处先保存。刷新并恢复第一处的草稿，核对冲突提示、保存按钮状态及保留的草稿内容。

## 文件清单

| 范围 | 新增 | 修改 |
| --- | --- | --- |
| 后端 | `backend/tests/test_revision_restore.py` | `backend/folio/workspaces.py`、`backend/folio/knowledge_tree.py` |
| 前端草稿 | `frontend/src/local-page-drafts.ts`、`frontend/src/local-page-drafts.test.ts` | `frontend/src/page-draft.ts`、`frontend/src/page-draft.test.ts`、`frontend/src/page-editor.tsx` |
| 前端历史和入口 | `frontend/src/page-history.tsx`、`frontend/src/page-history-state.ts`、`frontend/src/page-history-state.test.ts` | `frontend/src/workspace-api.ts`、`frontend/src/workspace-entry.tsx`、`frontend/src/knowledge-workspace.tsx`、`frontend/src/structure-dialog.tsx`、`frontend/src/styles.css`、`frontend/tests/workspace-entry.spec.ts` |
| 文档及 OpenSpec | `docs/product/knowledge-base-progress.md`、本报告、`openspec/changes/archive/2026-11-24-add-kb-editor-reliability/`（配置、提案、设计、规格和任务） | `README.md`、`docs/validation/kb-01-search-report.md`、`openspec/specs/knowledge-workspace/spec.md`。KB-01 Change 移至 `openspec/changes/archive/2026-11-24-add-kb-page-search/` |
