# Folio MVP-01.5 · 实施与验收

本轮以 `ee49589` 为基线，实现快速定位、IndexedDB 本机草稿、历史版本反馈和基础导航。回收站和正文历史沿用已验收的服务及事务。 [归档任务](../../openspec/changes/archive/2026-11-26-improve-knowledge-experience/tasks.md) · [归档增量规格](../../openspec/changes/archive/2026-11-26-improve-knowledge-experience/specs/knowledge-workspace/spec.md)

## 1. 标题快速定位

通过侧栏「快速定位」或 Ctrl+K／Command+K 打开，输入 Folder 或 Page 标题。结果显示类型和从 Workspace 根到父节点的完整路径。方向键选择，Enter 打开页面或展开文件夹，Esc 关闭并返回焦点。

- `QuickLocate` 提供可见入口、键盘操作及反馈。匹配基于 Workspace 已授权的活动树元数据。
- `navigateToNode` 重新获取节点列表并按 ID 核对目标，再沿用现有离开确认和祖先展开。目标移入回收站、访问失效或用户取消时保留原选择。
- 标题定位和全文及标签搜索各有入口，共享现有权限规则。 [定位面板](../../frontend/src/quick-locate.tsx) · [导航与授权状态](../../frontend/src/knowledge-workspace.tsx) · [标题匹配](../../frontend/src/knowledge-navigation.ts)

## 2. IndexedDB 草稿

输入正文后等待「草稿已保存在本机」。刷新或重开同一页，从「发现本机草稿」选择恢复。旧基准会显示冲突并阻止普通保存，可以复制、查看最新正文或明确采用最新基准。

- `local-page-drafts.ts` 采用 `idb` 8.0.3。草稿以 owner、Workspace、Page 和独立编辑实例为作用域。每个 writer 的写入按顺序执行，事务完成并回读同一正文后释放对应内存副本。
- 旧草稿在事务内与迁移凭据一起写入。独立回读核对内容后才清理仍等于原值的旧记录。并发打开使用相同来源标识，失败时保留旧候选。显式恢复只在新副本持久化后接管所选快照，其他 writer 的独立编辑继续保留。
- `PageEditor` 向原正文接口提交基准版本。保存回调只处理当前 writer，后续输入接续到新版本。权限失效、临时不可用、回收站和存储失败沿用 KB-05 的可见性及复制语义。 [事务与迁移](../../frontend/src/local-page-drafts.ts) · [编辑器保存和冲突](../../frontend/src/page-editor.tsx) · [idb 事务](https://github.com/jakearchibald/idb#txdone)

## 3. 历史版本

从编辑器打开「历史版本」，按时间和版本选择只读快照，勾选「对比当前版本」并排核对正文。列表标记当前版。恢复前确认，有未保存正文时会明确告知成功后替换编辑内容，可以取消保留草稿。

- 历史面板复用原快照 API。恢复请求带当前版本，FastAPI 和 SQLAlchemy 在既有事务内校验权限和版本，追加正文快照并同步引用索引。
- `409` 时保留选中的历史预览和未保存正文，重新读取当前版本，再由用户确认重试。历史正文、页面 ID、标题与位置各自沿用现有兼容规则。 [历史面板](../../frontend/src/page-history.tsx) · [恢复交互](../../frontend/src/page-editor.tsx) · [后端事务回归](../../backend/tests/test_revision_restore.py)

## 4. 面包屑与最近页面

页面顶部按当前树路径显示可点击的祖先。侧栏「最近打开」支持回到最近成功读取正文的页面，替换标题或移动后显示当前路径。

- 最近页在本机按 owner 和 Workspace 保存最多 10 个 Page ID，显示时通过活动树解析。回收页面和无权访问的页面不可选，取消或失败的打开操作不记录访问。
- 页面路径、最近页和快速定位复用同一按 ID 校验和切页保护。 [导航组件](../../frontend/src/page-navigation.tsx) · [最近页面状态](../../frontend/src/knowledge-navigation.ts) · [Workspace 统一导航](../../frontend/src/knowledge-workspace.tsx)

## 自动化验收

2026-11-26 执行隔离回归，使用 Node 24.13.1、Vitest 5.1.1、Playwright 1.65.1 和 OpenSpec 2.1.1。

| 检查 | 实际命令 | 结果 |
| --- | --- | --- |
| Pytest | `.venv/Scripts/python.exe -m pytest -q --tb=short --basetemp <运行目录>/pytest --junitxml <运行目录>/pytest.xml` | 119 通过，0 失败、0 跳过。SQLite 47、PostgreSQL 18 47、其他 25。 [JUnit 结果](../../.local/mvp-015-apply-mwwh60m5/pytest.xml) |
| Vitest | `npm.cmd run test` | 39 通过。用 `fake-indexeddb` 6.2.4 覆盖事务撤销、回读校验、迁移去重和异步写入。 |
| Playwright | `npm.cmd run test:e2e -- --trace on --output <运行目录>/playwright-acceptance --reporter=line,html` | Chromium 27 通过，0 失败。覆盖快速定位和草稿确认、两标签页迁移及并发保存、历史回滚语义、最近页和面包屑。 [HTML、截图和 Trace](../../.local/mvp-015-apply-mwwh60m5/html-acceptance/index.html) |
| TypeScript 与生产构建 | `tsc --noEmit` 和 `npm.cmd run build -- --outDir <运行目录>/build-final` | 通过。Vite 报告既有主包大小提示。 |
| OpenSpec | `openspec validate --all --strict` | 4 份主规格及本 Change 通过。 |

PostgreSQL 使用本机现有的 18 镜像和一次性测试容器。Playwright 正式 Workspace 使用真实 FastAPI 和独立 SQLite，Demo 的 Agent 使用 Mock。IndexedDB 失败、授权失效及请求失败使用故障注入。历史恢复的后端用例注入引用索引写入失败，验证当前正文、版本历史和引用索引均回滚。

导航用例首轮把重命名和移动合并成一个 PATCH，触发现有 API 的 422。拆分后测试定位同时匹配了父页面标题和子页面路径。修正为按标题定位后，全量连续运行结束并返回成功。

## 人工验收

2026-11-26 用户确认四项人工验收全部通过。12 项实施任务均已完成，增量规格已同步至 `knowledge-workspace`，变更已归档。 [阶段进度](../product/knowledge-base-progress.md) · [知识库主规格](../../openspec/specs/knowledge-workspace/spec.md)

人工验收前另行运行了四项 Chromium 专项检查，覆盖双标签页保存冲突与刷新恢复、历史恢复前后正文核对和回收站即时过滤。4 项通过，0 失败。 [专项报告、截图和 Trace](../../.local/mvp-015-browser-check-mwx0bgqp/html/index.html)

按 [本地运行说明](../../README.md#本地运行) 进入 Workspace，以下步骤可在测试页面上完成。

1. 在两个目录创建同名页面。用快速定位查标题，按路径和类型区分结果，再用方向键、Enter 和 Esc 完成选择与关闭。测试正文独有词时，用原搜索入口查找。
2. 在同一浏览器的两个标签页打开同一测试页，分别输入并等待本机保存提示。先保存一页，另一页应提示冲突并保留草稿。刷新后恢复另一份草稿，核对它带有过期版本提示。
3. 存两版正文后打开历史。选择早期版本，验证有草稿时取消恢复会保留内容。确认后检查新增版本、旧快照、页面名称和位置。
4. 将一个有子页面的父页面重命名并移动。用最近页面重新打开子页面，确认面包屑显示新位置，点击祖先准确跳转。再把子页面移入回收站，确认最近页面不再显示它。

## 已知限制

- IndexedDB 草稿和最近打开记录属于当前浏览器站点。浏览器在事务完成前异常退出、用户清除站点数据、浏览器禁用存储时，恢复取决于最后成功持久化的内容。应用仍打开时可以复制或重试。回退到旧客户端前应先保存或导出仅驻于 IndexedDB 的草稿。
- 标题定位使用已授权的活动树，最多展示 50 项。最近打开保存最多 10 个 ID。原有正文及标签搜索继续提供，KB-05 的大库性能和托管环境验证边界继续适用。
- 本次真实浏览器验证使用 Chromium。SQLite 和 PostgreSQL 18 均在本机隔离测试，浏览器存储失败和 HTTP 失败路径含受控故障注入。
