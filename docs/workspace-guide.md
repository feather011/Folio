# Folio

Folio 是面向本机个人使用的知识工作台，支持笔记、检索及 Research、Editing、Curator。Agent 的实际能力与使用限制见[最终交付报告](validation/agent-quality-final-delivery.md)；Agent 质量验收尚未通过。

推荐从 [Docker 本地安装、配置和备份指南](operations/local-delivery.md)开始。以下为开发模式说明。

## V1 本机交付

使用 Docker Compose、本机 Ollama 和固定的 Qwen3-Embedding 模型启动。完整安装、迁移、备份与恢复见[本机交付手册](operations/local-delivery.md)。默认工作台地址为 http://127.0.0.1:5280/。当前独立体验实例的启动方式见 [V1 交付说明](operations/folio-v1-delivery.md)。本机访问令牌保存在私有配置中。

本地知识管理、版本、检索和审核流程可独立使用。Agent 使用本机配置的模型供应商，费用由用户在供应商侧管理；Agent 质量验收尚未通过，使用时须核对结论、引用及候选修改。已知限制见 [RQE-02 收口记录](reports/research-claim-grounding/RQE-02-CLOSEOUT.md) 和[质量交付报告](validation/agent-quality-final-delivery.md)。

三个 Agent 的示例、当前实例状态与验收范围见 [V1 体验和验收记录](validation/v1-delivery-acceptance.md)。

## 本地运行

需要 Node.js 24、Python 3.12、npm 和 uv。以下命令从项目根目录运行，默认使用本地 SQLite。

### 进入 Workspace

后端 PowerShell

```powershell
$env:FOLIO_APP_MODE = 'workspace'
$env:FOLIO_AUTH_MODE = 'local-development'
if (-not $env:FOLIO_LOCAL_OWNER_ID) { $env:FOLIO_LOCAL_OWNER_ID = [guid]::NewGuid().ToString() }
if (-not $env:FOLIO_LOCAL_ACCESS_TOKEN) { $env:FOLIO_LOCAL_ACCESS_TOKEN = [guid]::NewGuid().ToString('N') }
Set-Clipboard -Value $env:FOLIO_LOCAL_ACCESS_TOKEN
Set-Location backend
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked uvicorn folio.main:app --host 127.0.0.1 --port 8000
```

前端 PowerShell

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

打开 [本地工作空间](http://127.0.0.1:5173/)，粘贴开发令牌。首次进入会创建一个空 Workspace。刷新当前标签页会恢复同一 Workspace，退出会清空该标签页的令牌和 Workspace 缓存。重新启动后端时沿用原 `FOLIO_LOCAL_OWNER_ID` 即可访问原 Workspace，更换令牌不影响所有者。两端使用回环地址，本机令牌仅用于本地开发。

前端提交 `POST /api/workspaces/default`。FastAPI 从已验证的令牌取得所有者 ID，SQLAlchemy 按所有者查找或创建默认 Workspace。读取指定 Workspace 时，`GET /api/workspaces/{workspace_id}` 同时校验其所有者。健康接口仅用于查看进程状态和模式。 [GET /api/health](http://127.0.0.1:8000/api/health)

### 组织笔记

用左栏的「文件夹」和「页面」入口在 Workspace 根目录创建节点。选中文件夹或页面后，使用工作区右上角「更多操作」菜单创建子节点、重命名、移动或移入回收站；页面下可创建子页面。点击知识树旁的箭头展开或折叠子项。

以下路径均位于 `/api/workspaces/{workspace_id}` 下，并校验调用者的 Workspace 归属。

| 方法及路径 | 行为 |
| --- | --- |
| `GET /nodes` | 列出树节点。每项返回 `id`、`kind`、`title`、`parent_id`。`parent_id` 为 `null` 表示根节点。 |
| `POST /nodes` | 接收 `kind`、`title` 和可选的 `parent_id`。文件夹可包含两类节点，页面只可包含子页面。 |
| `PATCH /nodes/{node_id}` | 按节点 ID 提交 `title` 重命名，或提交 `parent_id` 移动。省略 `parent_id` 保持原位置，显式传 `null` 移到根目录。成功时返回更新后的节点。 |
| `DELETE /nodes/{node_id}` | 使用删除方式和影响范围确认标识，将选中的节点或整棵子树移入回收站，成功返回 `204`。旧客户端省略参数时可删除叶子节点。 |
| `GET /pages/{page_id}` | 返回对应页面的 ID、标题、当前 BlockNote `blocks` 和 `version`。新页的初始正文为第 1 版空白页。 |

### 搜索知识库

「快速定位」支持 Ctrl+K／Command+K，按当前 Workspace 的文件夹或页面标题匹配。用方向键选择，Enter 定位，Esc 关闭。正文中的链接编辑快捷键仍由编辑器处理。显示的类型和路径有助于区分同名节点，选择页面会打开正文，选择文件夹会展开树。

在左栏输入标题或正文中的关键词。搜索支持中文单字和英文大小写匹配，结果显示标题、摘要和所属路径。点选后在中间打开对应页面，并展开知识树中的祖先。当前页有未保存内容时会沿用切页确认。清空搜索框即可收起结果。

`GET /api/workspaces/{workspace_id}/search?q=…` 只读取当前 Workspace 内的活动页面及其最新已保存正文。关键词长度为 1 至 120 个字符。最多返回 50 条，标题命中优先。每条包括 `page_id`、`title`、`excerpt` 和 `path`。无匹配返回空数组，无效凭证返回 `401`，越权 Workspace 返回 `404`。沿用迁移 `0004`。

### 标签分类

在左栏打开「标签管理」创建或重命名标签。删除标签需要确认，并会移除页面上的对应关联。在页面标题下用「页面标签」添加或移除多个标签。搜索框下方可以选择一个标签，单独使用或与关键词一起筛选。

标签名归属于当前 Workspace。回收中的页面不出现在搜索结果里，恢复后可以继续使用原有标签。永久删除页面会清理它的标签关联。

标签接口位于 `/api/workspaces/{workspace_id}/tags`，单个标签按 `/{tag_id}` 重命名或删除。页面标签位于 `/pages/{page_id}/tags`，对 `/{tag_id}` 发出 `PUT` 或 `DELETE` 可添加或移除。搜索接受可选的 `tag_id`；同时提供关键词时只返回满足两个条件的活动页面。

### 页面内部链接

将光标放到正文中的目标位置，点击「插入页面链接」，按标题搜索并核对目录。选择后，点击「保存正文」让这条引用进入目标页面的「反向引用」。多处链接到同一目标时，反向引用只显示一个来源。正文链接和来源条目都可跳转并展开对应树路径。

重命名和移动保留链接。目标进入回收站后暂不可跳转，恢复后重新可用，永久删除后用插入时的标题显示「链接失效」。现有正文、草稿和历史快照可以保留失效链接。历史恢复会按恢复后的当前正文更新反向引用。

已有数据库可运行 `uv run --locked alembic upgrade head` 升级到 `0005`。该迁移添加标签、关联和引用索引，保留已有正文和版本记录。

### 移动和删除

选中 Folder 或 Page，在工作区右上角「更多操作」菜单点击「移动」，按路径选择目标或选择「Workspace 根目录」，再确认移动。路径重名时附上节点 ID 前缀。移动保留节点 ID、子树、正文历史和当前编辑草稿。刷新后展开目标路径，可以核对已保存的层级。

选中节点后，在工作区右上角「更多操作」菜单点击「移入回收站」。有子项时默认保留直接子项，将它们提升到父节点所在的层级。也可选择「连同所有子项移入回收站」，一次处理整棵子树。确认框显示影响范围，点击「取消」或按 Esc 会保留当前内容。

从左侧打开「回收站」，点击条目旁的「恢复」。原父级可用时回到原位，否则回到 Workspace 根目录。整棵子树和已保存的正文历史会一同恢复。删除时保留下来的子项留在当前位置。

「清空回收站」会展示影响范围。再次确认后才永久删除当前回收站中的节点及其所有正文历史。若加载确认后范围有变化，界面会重新显示范围，供你再次确认。

| 方法及路径（相对 `/api/workspaces/{workspace_id}`） | 行为 |
| --- | --- |
| `GET /nodes/{node_id}/trash-preview?mode=keep-children` | 查看保留子项的影响范围。整棵移入回收站使用 `mode=subtree`。结果含确认标识 `confirmation`。 |
| `DELETE /nodes/{node_id}?mode=subtree&confirmation=…` | 以相同模式与确认标识执行。范围变化时返回 `409`。 |
| `GET /trash`、`POST /trash/{entry_id}/restore` | 列出回收站条目，或恢复一个条目并返回恢复后的根节点。 |
| `GET /trash/empty-preview`、`POST /trash/empty` | 查看清空范围，然后提交 `{"confirmation":"…"}`。成功返回 `204`。 |

无效令牌返回 `401`。普通节点和正文接口对回收站中、越权或不存在的资源返回 `404`。移动目标变为源节点的后代时返回 `409`。

### 编辑和保存正文

在知识树打开 Page，在中间编辑正文，点击「保存正文」。成功后版本号递增。刷新并重新打开同一页面可以读回已保存的版本。切换页面或刷新时，界面会提醒你处理未保存的草稿。

未保存的内容会随编辑写入当前浏览器的 IndexedDB。看到「草稿已保存在本机」后，可以刷新或重新打开同一页并选择「恢复草稿」。草稿按账户、Workspace、Page 和编辑会话隔离。打开有旧草稿的页面时，迁移校验成功后清理对应旧记录。浏览器关闭前还在等待写入或写入失败时，先复制正文或重试本机保存。清除站点数据会移除浏览器副本。

如果另一个会话抢先保存，或者恢复的草稿基于旧版本，编辑器会保留草稿并提示冲突。可复制草稿、加载最新版本，或在核对后选择「采用最新基准」并再次手动保存。

在编辑器点「历史版本」可以查看完整快照、保存时间和「当前版本」标识。「对比当前版本」并排显示所选快照与当前已保存正文。「恢复为新版本」需要确认，有草稿时会说明恢复成功将替换当前编辑内容。如果服务器已有新版，核对更新后的当前版本再确认。成功恢复会追加一份正文快照。

打开页面后，可以点击上方路径中的 Workspace 或祖先节点。侧栏的「最近打开」列出当前浏览器和 Workspace 中的近期页面，按当前标题和路径展示。

| 方法及路径（相对 `/api/workspaces/{workspace_id}`） | 行为 |
| --- | --- |
| `PUT /pages/{page_id}` | 提交 BlockNote `blocks` 及其基准 `version`。成功时返回最新页面，旧基准返回 `409`。 |
| `GET /pages/{page_id}/revisions` | 按版本从新到旧返回 `version` 和 `created_at`。 |
| `GET /pages/{page_id}/revisions/{revision}` | 返回指定版本的 `page_id`、`version`、`created_at` 和 `blocks`。 |
| `POST /pages/{page_id}/revisions/{revision}/restore` | 提交预期的当前 `version`，将所选快照作为新的当前版本。基准过期返回 `409`。 |

每次成功保存或恢复都会追加一份不可变正文快照。标题和父级由知识树管理，重命名保持原正文版本。所有正文接口均验证令牌和 Workspace 归属。越权、目标为 Folder 或找不到指定页面和快照时返回 `404`，无效令牌返回 `401`。

### Markdown 文件导入与导出

正式页面使用「导出 Markdown」下载当前已保存版本。在 Workspace 顶栏点「导出 Workspace」可下载 ZIP，包含目录、笔记和 Folio 清单。标题和标签用 YAML 表达，包内引用转换为相对链接。单页下载中未随文件导出的目标以带提示的文本保留。

点「导入 Markdown」，选择或拖入一篇或多篇 Markdown，或一个 ZIP。选好文件后自动显示导入预览，点页面条目可查看只读正文。修改目标文件夹或重名策略会刷新计划。点「确认导入」后才创建新 ID 和正文第 1 版。同一目的位置的相同来源会跳过。附件文件只保留文字说明或安全外链。

已有数据库运行 `uv run --locked alembic upgrade head` 升级到 `0006`。迁移新增导入来源记录，不改写已有笔记和历史。 [KB-04 审计](validation/kb-04-repository-audit.md) · [KB-04 验证报告](validation/kb-04-transfer-report.md)

### 运行技术验证 Demo

在后端 PowerShell 将 `FOLIO_APP_MODE` 设为 `demo`，然后执行同样的迁移和启动命令。前端使用同一启动方式，会按健康接口返回的模式显示 Demo。编辑示例笔记并保存后刷新，点击「读取示例笔记」可查看工具读取的版本和分段回复。工作区迁移保留原 Demo 数据。

如要验证 PostgreSQL，在自己的临时数据库上将 `FOLIO_DATABASE_URL` 设置为 `postgresql+psycopg://...`，然后运行同一组 Alembic 与 FastAPI 命令。SQLite 文件由默认迁移创建在 `backend/folio.sqlite3`。

真实 OpenAI 模式需要在后端的环境中显式配置 `FOLIO_AGENT_MODE=openai`、`FOLIO_OPENAI_MODEL` 与 `OPENAI_API_KEY`。该模式会把所读的示例笔记发送给所选模型，请使用适合验证的样例数据。本阶段实测使用 `mock`，界面有模式标记。Demo 只绑定本机，示例 API 为单用户无登录模式。

## 测试

在后端目录运行 `uv run --locked pytest -q`。设置 `FOLIO_TEST_POSTGRES_URL` 后，也会用 PostgreSQL 临时 schema 测试迁移、版本冲突和读写。使用专供测试的数据库，数据库角色需要创建 schema 的权限。

在前端目录运行以下命令。Playwright 分别启动 Demo（`8011` 和 `5179`）与 Workspace（`8013` 和 `5191`）的本机测试服务，并为各自创建独立的 SQLite 数据库。

```powershell
npm.cmd run build
npm.cmd run test
npm.cmd exec -- playwright install chromium --only-shell
npm.cmd run test:e2e
```

## OpenSpec 2.x

项目使用 OpenSpec 2.1.1、core profile 及 Codex 生成的 `.agents/skills/`。可以从项目根目录调用固定版本的 CLI。

```powershell
npm.cmd exec --yes --package=@fission-ai/openspec@2.1.1 -- openspec list --specs
npm.cmd exec --yes --package=@fission-ai/openspec@2.1.1 -- openspec validate --all --strict
npm.cmd exec --yes --package=@fission-ai/openspec@2.1.1 -- openspec list
```

产品主规格位于 [`openspec/specs/`](openspec/specs/)。重要功能先执行 `openspec-propose` 再执行 `openspec-apply-change`，设计有变更时使用 `openspec-update-change`。测试和规格核查通过后提交用户验收，通过后用 `openspec-sync-specs` 和 `openspec-archive-change` 收尾。小型修复可直接实施，规格随对应行为维护。

技术验证已验收归档，Demo 的行为合同位于 [foundation-demo 主规格](openspec/specs/foundation-demo/spec.md)。见[技术验证归档](openspec/changes/archive/2026-11-23-validate-technical-foundation/proposal.md)。

## 项目文档

- [产品简报与 MVP 建议](product/product-brief.md)
- [服务架构与授权边界](architecture/overview.md)
- [技术决策、版本和参考文档](architecture/technology-decisions.md)
- [集成验证报告](validation/integration-report.md)
- [MVP-01 自动化验证报告](validation/mvp-01-report.md)
- [Workspace 回收站验证](validation/workspace-trash-report.md)
- [KB-00 能力审计](validation/kb-00-audit.md)
- [KB-01 搜索验收](validation/kb-01-search-report.md)
- [Knowledge Base 阶段进度](product/knowledge-base-progress.md)
- [KB-02 草稿与历史验证](validation/kb-02-editor-report.md)
- [KB-03 仓库审计](validation/kb-03-repository-audit.md)
- [KB-03 实施与验证](validation/kb-03-classification-report.md)
- [MVP-01.5 实施与验收](validation/mvp-01-5-report.md)
- [工程约定](AGENTS.md)
