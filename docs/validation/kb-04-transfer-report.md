# Folio KB-04 · Markdown 迁移验证报告

KB-04A 至 KB-04D 已完成，全量验证通过。2026-11-25 阶段交接确认人工验收通过，增量规格已同步并归档。

[仓库审计](kb-04-repository-audit.md) · [实施设计](../../openspec/changes/archive/2026-11-25-add-kb-markdown-transfer/design.md) · [OpenSpec 任务](../../openspec/changes/archive/2026-11-25-add-kb-markdown-transfer/tasks.md)

## 交付与约束核对

| 阶段 | 结果 |
| --- | --- |
| KB-04A 导出 | 正式页面下载当前已保存版本。标题和标签写入 YAML。完整 Workspace ZIP 包含活动文件夹和页面，清单逐项记录节点类型、路径和父路径。不同目录间的引用使用相对 Markdown 链接。单页下载里范围外的目标保留可读标题及「未随此文件导出」提示。 |
| KB-04B 导入预览 | 可选单篇或多篇 UTF-8 Markdown、或带目录的 ZIP。预览目标、计划创建数量、重复来源、重名、未解析引用与格式降级，取消时没有知识写入。 |
| KB-04C 安全写入 | 服务在 Workspace 写锁内重新校验身份、目录和冲突集合。只创建新节点、正文首版、标签关联及内链索引。来源去重以 Workspace、目的位置、规范化路径和服务端内容摘要为准，保留既有知识。写入失败回滚。 |
| KB-04D 往返 | 真实 Chromium 下载 ZIP，再导入独立测试目录。核对空目录、Page 的子页面、标签、跨目录内链和反向引用，确认导入节点使用新 ID。再次导入同一个 ZIP 时新增计数为零。 |

ZIP 读取会核对归档数量、实际解压量、路径碰撞、穿越和特殊条目。被忽略的附件也参与条目和字节核算，读取不把 ZIP 条目写成机器文件。预览和确认走已有本机身份校验。

## 验证与证据

2026-11-25 复核 OpenSpec Apply 时，既有工作区已具备五项补充约束的实现。复验产物写入 Git 忽略目录 `.local/kb-04-review-87d5ca89/`。下表的 `<复验目录>` 指该目录的绝对路径。

| 检查 | 实际命令 | 结果 |
| --- | --- | --- |
| Pytest | `uv run --locked pytest -q --tb=short --basetemp <复验目录>/pytest --junitxml <复验目录>/pytest.xml` | 111 通过，SQLite 43、PostgreSQL 43，其他 25 |
| Vitest | `npm.cmd run test` | 31 通过 |
| Playwright Chromium | `npm.cmd run test:e2e -- --trace on --output <复验目录>/playwright-verified --reporter=line,html` | 18 通过，含 Demo、KB-01 至 KB-03 回归 |
| TypeScript / Vite | `npm.cmd run build -- --outDir <复验目录>/build-verified` | 通过，Vite 报告主包体积警告 |
| OpenSpec | `openspec validate --all --strict` | 8 项通过，旧 MVP-01 变更仍有已存在的重复条款归档提示 |

使用独立 SQLite 文件、一次性 PostgreSQL 18 测试容器及 Playwright 自己的 Workspace 服务。覆盖权限隔离、旧预览冲突、批次回滚、并发重复提交、无效 UTF-8 与 YAML、ZIP 特殊文件和声明字节数异常。迁移浏览器用例调用真实本机 API。Demo 使用 Mock Agent，搜索失败用例注入首次 503，回滚用例在写入引用索引时注入失败。

初次实施时已把侧栏改为整体滚动，解决标签区挤压知识树的问题。本次复验的两轮全量浏览器测试分别在搜索重试的状态渲染和按钮交互超时，KB-04 用例均通过。最终将搜索回归拆为使用模拟时钟的 250 毫秒防抖测试和使用真实浏览器时钟的错误恢复测试，保留请求次数、用户输入、错误反馈和重试结果断言。

本次复验目录含 `pytest.xml`、`playwright-report-verified/index.html`、`playwright-verified/` 下的 Trace 及 `markdown-round-trip.png`。旧证据仍位于 `.local/kb-04-jngigg1/`。这一轮的 OpenSpec Apply 为 7/7。

### 导入弹窗验收反馈

选取或拖入文件后自动生成预览。计数合并到文件列表，目录只在选择器中展示。更改目录或重名策略会刷新计划。点击页面条目打开复用 BlockNote 的只读正文小窗，附件和链接在小窗中以静态文本呈现。

2026-11-25 复测 Vitest 31 项、Playwright Chromium 18 项、TypeScript、Vite 构建、OpenSpec 严格校验均通过。Playwright 验证拖放、目的地变化、鼠标与键盘打开正文、Escape 恢复焦点、预览静态呈现和确认前零知识写入。原预览地址 `5194` 也通过 390 × 640 窄屏检查，含长正文滚动和取消后的知识树核对。此次复测产物位于 `.local/kb-04-import-ui-polish/`，OpenSpec Apply 为 8/8。

## 迁移与兼容性

新增 Alembic `0006_markdown_import_sources`。从 `0005` 升级仅增加来源记录表与去重约束。SQLite 和 PostgreSQL 均验证旧页面、标签、链接及历史保留。实际本机预览使用 `0005` 的只读备份副本，经 `0006` 升级后按表对比原 Workspace、树、正文、标签、引用、回收站和 Demo 记录，结果一致。Chromium 实测可打开现有页面、看到两种导出入口、生成并取消预览。 [迁移脚本](../../backend/migrations/versions/0006_markdown_import_sources.py)

浏览器复用 BlockNote 0.57.0，新增异步 ZIP 打包依赖 fflate 0.8.3。FastAPI 使用 Python 3.12 标准库读取 ZIP，新增 PyYAML 6.0.4 解析受限 YAML，两份锁文件已核验。 [Python ZIP 文档](https://docs.python.org/3.12/library/zipfile.html) · [PyYAML](https://pypi.org/project/PyYAML/) · [fflate](https://www.npmjs.com/package/fflate)

## 人工验收

打开 [KB-04 本机预览](http://127.0.0.1:5197/)，使用 `.local/kb-04-jngigg1/preview-access.txt` 中的本机预览令牌。

本轮已在该预览实际下载 ZIP、核对 v1 清单，并生成和取消导入预览。完整写入及重复导入使用独立测试数据。

1. 在两级目录里准备两篇测试页，从一页链接到另一目录的目标，并保存正文和标签。写一段未保存文字后下载单页，确认文件包含保存版和范围外引用标记。
2. 通过 Workspace 下载 ZIP。在副本中创建独立的空测试目录，选择或拖入 ZIP。预览自动出现，可点页面条目查看正文，然后关闭小窗并确认导入。刷新后核对子页面类型、标签、链接跳转和反向引用。
3. 对同一目录再次导入同一个 ZIP，确认新增为零。也可以另选同名的外部 Markdown，分别预览跳过和自动改名。先取消预览，再核对树和原笔记。

## 已知限制

- 首版接受单篇不超过 1 MiB、ZIP 不超过 16 MiB、合计展开不超过 32 MiB、最多 256 篇 Markdown、1,024 个 ZIP 条目及 24 层路径。临时预览在当前服务中保留 15 分钟。
- 导出使用当前已保存正文。历史版本和回收站继续留在 Folio。二进制附件以名称、说明或安全外链表示。Wiki 链接、标题级定位和部分自定义格式会按迁移规则降级。第三方 Markdown 工具、其他浏览器、超大 Workspace 和多进程共享预览待验证。

## 文件清单

| 范围 | 新增 | 修改 |
| --- | --- | --- |
| 后端 | `backend/folio/markdown_paths.py`、`markdown_sources.py`、`markdown_import.py`、`markdown_transfer.py`、迁移 `0006_markdown_import_sources.py` | `backend/folio/main.py`、`knowledge_tree.py`、`backend/migrations/env.py`、Python 依赖和锁文件 |
| 前端 | `frontend/src/markdown-export.tsx`、`markdown-import.tsx`、`markdown-import-preview.tsx` | `frontend/src/knowledge-workspace.tsx`、`workspace-api.ts`、`styles.css`、npm 依赖和锁文件 |
| 测试 | `backend/tests/test_markdown_sources.py`、`test_markdown_transfer.py`、`frontend/src/markdown-export.test.ts`、`markdown-import.test.ts` | `frontend/tests/workspace-entry.spec.ts` |
| 规格和文档 | 本报告 | `README.md`、Knowledge Base 进度及 `add-kb-markdown-transfer` 提案、设计、规格与任务 |

`main` 仍在 `aface10`，原有未提交改动与本次变更均在工作区，暂存区为空。
