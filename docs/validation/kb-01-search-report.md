# Folio KB-01 搜索验收

## 交付

2026-11-24 用户人工验收通过。搜索规则已同步到知识库主规格，Change 已归档。 [主规格](../../openspec/specs/knowledge-workspace/spec.md) · [KB-01 归档](../../openspec/changes/archive/2026-11-24-add-kb-page-search/tasks.md)

搜索在当前 Workspace 内匹配活动页面的标题和最新已保存正文。FastAPI 先核验归属，再通过 SQLAlchemy 读取活动节点和当前正文快照。应用层提取 BlockNote 的可见文本，返回命中摘要和当前路径。React 对输入防抖，点选结果使用现有的编辑器和切页保护。

搜索直接读取迁移 `0004` 的既有数据。数据库结构与依赖版本沿用现有基线。原 5194 预览使用回收站阶段的数据库，以原令牌实测进入同一个 Workspace，搜索接口返回 `200` 并呈现结果。测试跑在独立数据库。

## 自动化结果

| 检查 | 执行命令 | 结果 |
| --- | --- | --- |
| 后端全量 | `uv run --locked pytest -q --tb=short --basetemp <临时目录>` | 57 项通过，SQLite 与本地 PostgreSQL 18.7 |
| 前端单测 | `npm.cmd run test` | 11 项通过 |
| Chromium 全量 | `npm.cmd run test:e2e -- --trace on --output <临时目录>` | 10 项通过 |
| TypeScript 和 Vite | `npm.cmd run build -- --outDir <临时目录>` | 通过，保留现有大包警告 |
| OpenSpec | `openspec.cmd validate --all --strict` | 7 项通过 |

- 后端覆盖中英文标题、正文、嵌套块、表格、空结果、排序和条数上限，以及移动、回收、恢复与新正文版本对搜索的影响。验证缺少或无效令牌返回 `401`，跨所有者返回 `404`，同一所有者的结果也限定在选定 Workspace。
- 浏览器覆盖有草稿时取消切页、确认后展开路径并定位、保存后更新搜索结果、快速输入防抖、清空输入及失败重试。失败分支注入一次 `503`，重试和其余检索使用真实本机 API。Demo Agent 流沿用 Mock。
- 大规模 Workspace 搜索性能和其他浏览器仍待验证。首版使用字面子串匹配，最多返回 50 条。

## 人工验收

1. 打开 [原本机预览](http://127.0.0.1:5194/) 并沿用原令牌。在左栏分别输入已知页面标题和一段已保存正文。
2. 检查搜索结果的标题、摘要与路径，点击嵌套页面，确认知识树展开且中间打开正确的页面。
3. 保留一段未保存草稿，再点击另一个结果。取消后草稿仍在原页。用临时词搜索，保存包含该词的正文后检查结果刷新。
4. 输入不存在的词确认空态，清空输入后恢复常规树浏览。

## KB-00 / KB-01 文件清单

| 类型 | 新增 | 修改 |
| --- | --- | --- |
| 后端 | `backend/folio/page_search.py`、`backend/tests/test_page_search.py` | `backend/folio/knowledge_tree.py` |
| 前端 | `frontend/src/workspace-search.tsx`、`frontend/src/search-state.ts`、`frontend/src/search-state.test.ts` | `frontend/src/knowledge-workspace.tsx`、`frontend/src/page-editor.tsx`、`frontend/src/workspace-trash.tsx`、`frontend/src/workspace-api.ts`、`frontend/src/styles.css`、`frontend/tests/workspace-entry.spec.ts` |
| 说明与规格 | `docs/validation/kb-00-audit.md`、本报告、`openspec/changes/archive/2026-11-24-add-kb-page-search/`（配置、提案、设计、规格和任务） | `README.md`、`openspec/specs/knowledge-workspace/spec.md` |
