# KB-03 技术设计

## Context

Folder 与 Page 共用 `workspace_nodes`。当前 Page 行指向 `page_revisions` 中的不可变正文快照。应用通过 `trash_entry_id` 划分活动节点和回收站节点。KB-01 已提供当前正文搜索，KB-02 已实现草稿和快照恢复，其 Change 仍待人工验收。

## Goals / Non-Goals

- 共享树导航、未保存正文保护、正文提交事务和搜索结果模型。
- 用服务器授权和数据库约束保护 Workspace 及标签关联，提高反向引用查询的效率。
- 范围限于正式知识库。导入导出、Markdown 内链互操作、Properties、知识图谱及 Agent 场景另行处理。

## Decisions

### 标签模型

| 表 | 字段与约束 |
| --- | --- |
| `workspace_tags` | `id`、`workspace_id`、`name`、`name_key`。同一 Workspace 内 `name_key` 唯一。 |
| `page_tags` | `workspace_id`、`page_id`、`tag_id`。组合主键防止重复关联，两个 Workspace 复合外键分别约束 Page 和 Tag，永久删除任一端时级联清理。 |

复用节点表上的 `(workspace_id, id)` 唯一约束。应用层验证活动 Page，因为节点表也允许 Folder。输入按 NFC 归一化、去首尾空白并折叠连续空白，保留显示大小写，唯一键使用 Unicode casefold。首版名称长度限制为归一化后的 1–64 个字符。数据库唯一约束兜底并发重名。添加和移除关联使用幂等资源操作，标签变更独立于正文版本。

回收暂存保留关联。搜索只返回活动 Page，恢复可见后使原关联重新生效。删除 Workspace 标签会同时清理所有关联，包括回收站页面使用的关联。

### 内部链接与反向引用

正式编辑器在现有 BlockNote schema 基础上新增 `folioPageLink` 行内节点，`props` 持有字符串 `pageId` 和 `titleSnapshot`。编辑器与 KB-02 只读历史统一渲染已有段落、表格和新链接类型。技术验证 Demo 继续使用原 schema。原生外部链接继续按原方式工作，旧快照也可在新 schema 下直接读取。

`page_links(workspace_id, source_page_id, target_page_id)` 是从当前保存正文派生的有向关系。组合主键对相同来源和目标去重，另建 `(workspace_id, target_page_id, source_page_id)` 反查索引。来源用 Workspace 复合外键保证归属并在永久删除时清理。正文中的目标 ID 和标题快照负责保留失效引用。目标永久删除后保留索引边，直到源正文移除引用或源 Page 永久删除，使索引和正文保持一致。

正文保存先核验身份和当前版本，再从 BlockNote 行内结构提取已保存与提交正文的引用。对增加的链接出现次数，只接受当前 Workspace 的活动 Page。保留原有失效引用仍可编辑其他内容。历史恢复使用已保存且经归属验证的快照，允许恢复其中原有的失效链接。保存和历史恢复沿用版本条件写入，并在同一事务内更新当前关系。涉及引用验证的写入使用现有 Workspace 写锁与回收操作排序。

反向引用查询联接同 Workspace 的活动来源 Page，按来源去重并使用当前树路径。出站链接解析用授权 Workspace 内的实时标题和状态。未知、其他 Workspace 与永久删除 ID 统一返回缺失状态，避免暴露归属。失败的网络查询显示暂不可用，重新查询后才区分回收或缺失。

### API

下表的路径均相对于 `/api/workspaces/{workspace_id}`。所有读写使用现有认证依赖和服务层校验。

| 请求 | 契约 |
| --- | --- |
| `GET /tags`、`POST /tags` | 列表，或提交 `{name}` 创建。成功创建返回 `201`，重名返回 `409`。 |
| `PATCH /tags/{tag_id}`、`DELETE /tags/{tag_id}` | 以 ID 重命名，或删除并返回 `204`。 |
| `GET /pages/{page_id}/tags` | 返回活动 Page 的标签。 |
| `PUT /pages/{page_id}/tags/{tag_id}`、`DELETE /pages/{page_id}/tags/{tag_id}` | 幂等添加或移除同 Workspace 的单个关联，返回 `204`。 |
| `GET /search?q=…&tag_id=…` | 向原搜索增加可选标签。仅提供标签时列出活动关联页，同时提供时取交集。外部 Workspace 标签视为不存在。保留排序、摘要、路径和 50 条上限。 |
| `PUT /pages/{page_id}`、`POST /pages/{page_id}/revisions/{revision}/restore` | 复用现有正文与版本契约。新增链接目标无法在当前 Workspace 解析时返回 `404`，形状不合法返回 `422`，版本冲突仍返回 `409`。 |
| `POST /link-targets/resolve` | 批量输入目标 `ids`，返回同 Workspace 目标的标题与状态，其他 ID 与缺失状态一致。按可控上限分批查询。 |
| `GET /pages/{page_id}/backlinks` | 返回按来源去重的当前引用列表及 `source_count`，每项含 `page_id`、`title`、`path`。 |

搜索先用标签关联限制候选正文，再从作用域内元数据计算完整祖先路径。关键词保留原字面子串匹配。行内链接在摘要和匹配中使用当前可见标题或原始回退文本。仅标签查询复用相同结果结构。

### React 交互

- 左侧「标签」入口打开精简管理区，支持添加、重命名及确认删除。正文上方用标签列表和选择器管理关联。侧栏搜索区选择一个标签即可看结果，关键词沿用防抖。请求失败保留筛选并可重试。
- 正式编辑器工具栏提供「插入页面链接」，使用已授权活动树过滤标题并显示路径。选择后在保留的光标或选区插入链接，继续走现有草稿和显式保存流程。标题、路径都相同的候选沿用树节点的 ID 区分提示。目标选择之后仍由后端验证。
- 点击正文链接和页面下方反向引用统一使用已有的按 ID 导航，检查未保存草稿并展开祖先。回收或失效链接展示状态和标题。有效链接可以用键盘访问。
- 节点重命名、移动、回收和恢复会刷新树、链接解析、搜索及反向引用缓存。标签变更刷新标签及搜索。正文保存或恢复成功后刷新历史、搜索及反向引用。

### 回收与永久删除

| 事件 | 链接及标签表现 |
| --- | --- |
| 目标改名或移动 | 用目标最新标题，跳转按 ID 找到新位置。 |
| 目标进入回收站或恢复 | 切换可用状态，源正文和历史保持原样。 |
| 目标永久删除 | 显示原始标题快照和失效状态。源正文、历史及现有失效引用保留。 |
| 来源进入回收站或恢复 | 按活动状态隐藏或重现反向引用。恢复保留现有标签关联。 |
| 来源永久删除 | 同一删除事务级联清理其标签关联及出站索引，其他来源的快照保持可读。 |

## Migration Plan

- 增加 Alembic `0005`，从 `0004` 创建三张新表和索引。已有受支持的原生正文无需改写，原生外链维持既有语义。以真实 SQLite 和 PostgreSQL 验证空库和带历史、树及回收站的 `0004 → 0005` 升级。
- 预览使用数据副本做迁移验收，保留原本机工作区数据。迁移后保存早期无链接文档及打开既有历史快照是回归验收的一部分。
- 已产生标签或自定义内链后，回滚需要备份及显式的数据处置方案。迁移应防止静默丢弃标签数据或让旧编辑器读取不认识的正文。

## Risks / Trade-offs

- 反向关系是派生数据。用保存与恢复的同一事务维护，可避开后台任务和独立状态服务。
- Workspace 写锁会串行化需要协调的正文和回收写入。现阶段优先保持权限、生命周期及并发语义一致。
- 首版使用现有 SQL 数据和查询范围。大规模性能、多个标签的组合筛选以及 Markdown 链接互操作留待后续。

自定义行内节点及插入 API 已对照已安装的 BlockNote 0.57.0 类型声明。 [BlockNote 自定义行内内容](https://www.blocknotejs.org/docs/features/custom-schemas/custom-inline-content) · [BlockNote 编辑器内容操作](https://www.blocknotejs.org/docs/reference/editor/manipulating-content)
