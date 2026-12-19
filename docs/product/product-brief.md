# Folio 产品简报

Folio V1 是面向本机个人使用的 AI 知识工作台。用户在一个 Workspace 中整理页面、文件夹、标签和链接，并在同一工作台中使用 Research、Editing、Curator 三种 Agent 模式。V1 不面向在线多用户 SaaS，也不提供成员共享产品。

## 已确认的产品边界

| 领域 | 当前行为 |
| --- | --- |
| 知识组织 | Folder 与 Page 位于同一棵树；Folder 可嵌套，Page 可有子 Page。双向链接是独立关系。 |
| Agent 资料范围 | 不指定 `@` 资料时，Run 冻结当前 Workspace 中用户可访问的范围；指定 Page 或 Folder 后，将范围收窄到所选资料及 Folder 子树。服务端在读取和写入时重新验证权限与版本。 |
| Context | Context Workspace 已退出用户界面和产品流程。Runtime 仍会组装冻结的运行输入、资料版本和授权信息；这是内部一致性机制，不是用户要创建或管理的第二种 Workspace。 |
| 正式资料写入 | 用户确认前不修改 Knowledge。Editing 修改已有 Page 使用单页 Proposal 审核；新文档与 Research 报告在预览、选择位置并确认后创建独立 Page；Curator 整理动作必须审核并确认执行。 |
| Research 联网 | Research 默认允许联网，可逐次关闭。首版限公开 HTML，搜索查询最小化外发；外部来源由真实链接和受控引用片段表示。 |
| Agent 模式 | Research、Editing、Curator 在同一 Agent 面板切换。知识正文读取与树浏览是基础工具，检索能力按模式策略注册。 |

## 本机个人版与数据库能力

- 应用以本机 React 前端和 FastAPI 服务运行，默认通过本机身份配置保护个人数据；不代表已实现生产级账号体系或远程共享。
- SQLite 支持 Knowledge 基础读写、版本、标签、链接、回收站、字面搜索及 Agent 业务记录。它不承载 Retrieval 向量投影、pgvector/pg_trgm 混合检索或 Retrieval Worker。
- PostgreSQL 加 `vector`、`pg_trgm` 扩展及本机 Ollama Embedding 后，启用完整 Retrieval 索引与语义/混合检索。二者共享同一个业务数据库事务。
- SQLite → PostgreSQL 业务迁移是显式离线操作；迁移业务数据不等于 Retrieval 索引回填。不要将本机隔离测试、生产级运维或 Supabase 兼容性验证混为一谈。

## 当前核心能力

- Workspace 知识树、BlockNote 富文档、Markdown 导入导出、标签、双向链接、版本历史和全文/字面搜索。
- Session 线性历史与运行配置；每次 Run 使用冻结的范围、模式和授权输入。
- Research 支持知识库与公开网页研究、真实 Citation、研究简报以及用户确认后保存为独立笔记。
- Editing 支持对话式局部编辑、续写、完整文档候选和分章节生成；用户可审核 Proposal 或确认创建新页面。
- Curator 支持范围巡检、知识关系比较、整理建议和审核后执行；不会自动删除或合并页面。

## 明确不属于当前 V1 承诺

- 在线多用户、成员共享、组织角色、云端身份认证和托管数据库部署。
- 移动端专属三栏体验、生产级灾备与自动云同步。
- 对模型事实判断的绝对保证；Citation 与确定性校验能验证来源身份和格式，不能保证所有生成结论正确。
- Supabase 托管拓扑、真实私人数据库迁移及生产负载容量的已验证支持。

阶段进度、验收证据与当前债务分别见 [阶段进度](agent-progress.md)、[FINAL-01 报告](../validation/final-01-baseline-report.md) 和 [技术债务清单](../operations/known-technical-debt.md)。
