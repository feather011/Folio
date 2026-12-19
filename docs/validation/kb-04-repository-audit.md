# Folio KB-04 仓库审计

2026-11-24 基于本地 `main` 的 `aface10`。工作区保留原有未提交实现。本轮完成 KB-02 的验收归档，在 KB-04 只做只读审计、转换能力探查和设计。KB-03 保持待验收。

## 现有实现与复用边界

| 范围 | 仓库现状 | KB-04 切入点 |
| --- | --- | --- |
| Markdown Demo | `frontend/src/workspace.tsx` 调用 BlockNote 的 `blocksToMarkdownLossy` 与 `tryParseMarkdownToBlocks`。界面通过文本框输入输出，导入只替换 Demo 编辑器的内存正文，再由现有手动保存持久化。 | 继续用同一引擎转换，正式知识库另加文件、预览和批量写入入口。 |
| BlockNote schema | Demo 有自定义 Callout。正式 schema 另有 `folioPageLink`，原生外链可用。自定义内链的默认 HTML 导出只有标题文本。 | 转换前生成普通 Markdown 链接能表达的 BlockNote 标准链接，明确自定义块降级。 |
| Workspace 树 | `workspace_nodes` 保存同 Workspace 单父级 Folder/Page。Folder 能包含 Folder 和 Page，Page 只能包含子 Page。允许同级同名。 | 导出路径需要确定性消歧。ZIP 内附路径清单才可在 Folio 中恢复 Page 父子关系与同名标题。 |
| 标签 | `workspace_tags` 和 `page_tags` 已提供 Workspace 级多对多。标签名通过 NFC、空白处理及大小写归一后判重。 | 导入复用该语义，导出以 YAML 字符串列表表达标签显示名。 |
| 内链和反向引用 | 正文以 Page UUID 和标题快照保存目标。服务器从当前保存正文派生去重索引。目标状态、标题和路径按当前树解析。 | 导出用路径替换 UUID，导入先分配新 UUID，再为有效目标建立内链和索引。 |
| 历史和回收站 | 每次保存或恢复增加不可变快照。软删保留身份和历史，清空回收站级联删除。现有节点创建会生成第 1 版空正文。 | 导出只取活动节点的已保存当前版。导入为每个新 Page 直接存导入正文第 1 版，复用事务边界，保留现有快照。 |
| API 和文件 | FastAPI 从可信令牌获取所有者，知识服务校验 Workspace。普通节点写入各自开启事务。现有前端有 Bearer 请求和查询缓存。当前无正式文件上传、ZIP 处理、导入预览、批次事务或幂等记录。 | 新增 Workspace 级迁移接口。使用现有锁、归属校验和数据库，不依赖多次独立的节点写入 API。 |

仓库依据见 [Demo 转换](../../frontend/src/workspace.tsx#L89) · [正式内链 schema](../../frontend/src/page-link-schema.tsx#L14) · [知识服务](../../backend/folio/knowledge_tree.py) · [标签数据模型](../../backend/folio/workspace_tags.py) · [内链数据及索引](../../backend/folio/page_links.py)。

## 转换能力实测

用 Chromium 在现有本机预览加载锁定的 BlockNote 0.57.0 和正式 schema，建立临时内存编辑器。只使用合成内容，未登录、未写入知识库。

| 样例 | 实际观察 |
| --- | --- |
| 二级标题、加粗、任务列表、普通表格、带语言围栏代码 | 转成对应内存块，再导出为 Markdown。表格和列表空白样式可能被重排。 |
| 带百分号编码和锚点的普通相对链接 | 样例保留了相对路径、编码和锚点。Folio 从 Markdown 导入后如何重新映射到新 Page ID 仍待实现。 |
| 自定义 Callout、`folioPageLink` 和非列表子段 | 直接导出后内链只剩标题，Callout 的样式和子段层级丢失，样例中的文本合并成一行。 |
| 顶部 YAML `title` / `tags` | 被解析成普通内容块，未识别为标题或标签元数据。 |

官方文档也说明 Markdown 往返有内容降级，转换器覆盖 CommonMark 和一部分 GFM，原生 BlockNote JSON 继续负责无损持久化。 [BlockNote 格式互操作](https://www.blocknotejs.org/docs/foundations/supported-formats) · [BlockNote Markdown 导出](https://www.blocknotejs.org/docs/features/export/markdown) · [CommonMark](https://spec.commonmark.org/current/) · [GFM](https://github.github.com/gfm/)

## 测试与依赖现状

- Demo 已有 Playwright 用例验证标题和粗体的文本框转换。知识库已有测试覆盖 Workspace 权限、树、标签、回收、版本及引用索引，可作为 KB-04 回归基线。文件迁移、冲突预览、ZIP 安全和批次原子性没有现成覆盖。 [Demo 浏览器测试](../../frontend/tests/workspace.spec.ts) · [KB-03 回归报告](kb-03-classification-report.md)
- Python 3.12 已提供 `zipfile`，可用于有界读取 ZIP 条目。仓库当前没有直接 YAML 解析器或浏览器 ZIP 打包依赖。方案需要确认最小依赖，再在 Apply 阶段验证具体版本、锁文件和产物。 [Python ZIP 文档](https://docs.python.org/3.12/library/zipfile.html)
- 本审计的 Chromium 探查验证了转换边界。KB-04 的迁移端点、E2E、解包防护和容量尚未实现或验证。
