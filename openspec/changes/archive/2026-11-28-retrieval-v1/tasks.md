# Tasks

本文件仅为后续 Apply 的计划，RET-01 规划阶段不执行。以下切片是工程验收顺序，不代表尚未定义的 RET-02～RET-06 编号归属。

## 0. SQLite → PostgreSQL 业务迁移前置切片

本 change 数据库实施者负责 0.1–0.3。运维在另行获准后执行真实切换。目标业务 schema 必须就绪。五表、Worker 和 API 开发可用独立测试库并行。实际迁移既有库时，0.1–0.3 验收及实际业务切换是 1.4 正式投影回填和启用 Retrieval 的硬门槛。空目标仅在确认没有待迁知识时跳过实际复制。

- [x] 0.1 实现离线迁移工具的预检、维护冻结和一致快照。验证 WAL 中已提交但未 checkpoint 的写入被保留、rollback journal、写锁争用、在途写入、失去冻结以及旧 schema 在副本升级。实际操作使用明确的源和专用 PostgreSQL 目标。
- [x] 0.2 实现单一目标事务导入和完整一致性校验。隔离夹具覆盖多 owner、Page/Folder、全量 Revision、标签、回收、原父级缺失、失效链接、Markdown 导入来源和修改过的 Demo。验证 Alembic seed 特例、已有目标资料拒绝、迁移中断回滚、提交结果不明时复验并安全重试、JSONB 不兼容输入安全失败。
- [x] 0.3 交付并演练业务迁移与切换手册。演练源写冻结、目标只读预检、非所有者角色及跨 owner 拒绝、切换前回退、切换后隔离及恢复。记录快照和一致性报告，无真实数据写入授权时仅运行隔离演练。

## 1. 同库投影与兼容迁移

- [x] 1.1 基于已审核设计实现五表 SQLAlchemy 模型和方言分支 Alembic 迁移；在独立 SQLite 验证从现有 head 升级/回退、旧知识和 Demo 完整，SQLite 不要求 pgvector/pg_trgm，现有搜索可用。
- [x] 1.2 在独立 PostgreSQL 使用真实 pgvector、pg_trgm 建表及索引；测试复合归属、每 Profile 的指针和 active 唯一性、Job 执行绑定及唯一当前 Job、Generation/Chunk/source 外键、重复 hash 不合并，并使用非表所有者角色核验权限。使用受控跨 Profile 夹具验证约束和清理隔离，不实现动态追赶。
- [x] 1.3 实现单固定 Profile 配置、模型 digest 和输入配置指纹检查；用配置缺失、错误 digest、维度及 SQLite unsupported 测试确认不会影响已有知识库；记录锁文件和依赖版本。
- [x] 1.4 实现独立于业务迁移的可重放分页回填。依赖 1.2、2.1–2.6，正式运行还依赖 0.1–0.3 及业务切换验收。验证并发新建、编辑、恢复、删除、重复领取、空白 Page、中断重扫与最终覆盖，确认不改业务历史。

## 2. 知识写入与索引意图

- [x] 2.1 接通 Page 创建、普通保存及历史正文恢复共用 Session 的 state/IndexJob；用真实 PostgreSQL 测试失败注入时正文、链接与意图同回滚，V5/V6 竞争不产生错误意图；SQLite 保持既有行为。
- [x] 2.2 接通 Markdown apply 导入中每个新 Page 的初始 state/Job；测试整批回滚、重复导入/跳过项不生成重复工作，SQLite 导入语义不变。
- [x] 2.3 接通 Page 标题修改的输入指纹和任务失效；测试标题改变立即使旧 Generation 不可查询、同名无变化不重复排队，历史正文版本不改变。
- [x] 2.4 验证标签增删改关联、Page 移动及祖先改名只影响实时过滤/路径，不产生 embedding Job；测试关联范围隔离与来源标题最新展示。
- [x] 2.5 接通回收、恢复及整棵子树操作中的生命周期与 intent；测试保留子项和整棵子树分别覆盖正确 Page、回收即不可见、同 revision 恢复必须重建、失败整体回滚。
- [x] 2.6 接通永久删除事务中的 fence 撤销、Job 取消和无 Page FK 的持久 cleanup 意图；测试删除确认、批次回滚、清理 worker 晚到和业务快照级联，确认无其他 Page 被删除。

## 3. 结构分块与来源

- [x] 3.1 实现固定输入模板、标题/Heading 上下文、确定性分块及本地 tokenizer；单元测试重复执行 hash 一致、完整输入 300–500 目标/700 上限、不跨 Page/无关章节、不固定 overlap。
- [x] 3.2 实现列表、长代码和超长表格的安全分段；测试嵌套、表头重用、单行或单 cell 超限、无法安全切分时报明确失败且不能激活部分结果。
- [x] 3.3 实现 occurrence-aware Block/text-slot 路径、原文半开 code-point 范围、hash 校验与 UTF-16 换算；测试重复 Block ID/重复正文、多源映射、中英、Emoji、组合字符和 surrogate 边界。
- [x] 3.4 实现空正文零 Chunk ready、标题关键词检索和 Heading-only 实时字面发现；测试不制造正文范围、无正文 Embedding 请求及首段正文保存后标题进入 Embedding。

## 4. Worker、Embedding 与代次

- [x] 4.1 实现统一 Job 的防抖、合并、数据库租约、心跳和单调 fence；用双 Worker 和真实行锁测试 A 的 G1 租约到期、B 领取同一 Job 并构建 G2、A 晚到写入/心跳/终态/激活被拒。验证等待锁超过租约、崩溃后重领的新 fence 和重试预算。
- [x] 4.2 实现固定 Qwen3-Embedding-0.6B Ollama 窄接口及 Page 内分批；Mock 超时、中断、缺向量、乱序/数量和维度错误，并以独立真实本机 Ollama 校验模型 digest、无截断、1024 维和批次。
- [x] 4.3 实现 building/ready/active 原子激活及完整性校验；测试缺 Chunk、缺来源、错指纹、标题并发变化、V6 先于 V5、两个代次竞争和零 Chunk 页，断言没有半成品或多个 active。
- [x] 4.4 实现有限自动重试、人工重试和重建状态 API。验证唯一非终态任务、快速保存合并、同一失败 Job 的并发重试、同一意图重建并发与成功响应丢失、回执过期与独立主动重建、冲突 409 和跨 Workspace 隔离。
- [x] 4.5 实现精确代次及永久删除范围的幂等清理和失败续跑。验证新 active 不受旧清理影响、另一个 Profile 不会被普通清理误删、旧 Chunk/来源/向量清除、永久删除后的清理重启和晚到写入拒绝。

- [x] 4.6 实现 30/90/7 天元数据策略、重试前后继回执共同保留和墓碑清除门槛。用替代时钟和数据库事务测试期限、当前失败、租约、无 FK 的历史 active、待清理 Job、后继回执和清除墓碑后的迟到 Worker。

## 5. 授权检索与整体降级

- [x] 5.1 实现独立 Retrieval API 的可信身份、Workspace/Page 白名单、标签过滤和输入限额；测试伪造 owner/ID、跨 Workspace、空范围短路、401/404/422/501 和 503；原字面搜索不变。
- [x] 5.2 实现服务端授权范围内的 pg_trgm、单字中文 literal 支路和 pgvector 查询，按固定默认值加权 RRF 与稳定 Page 聚合；用真实 PostgreSQL 验证权限过滤、关键词主导、中文单字符及 title-only 候选。
- [x] 5.3 实现当前标题、路径、标签及授权范围内链接目标当前标题的实时解析；测试目标改名不重建来源 Embedding、不可授权目标不能影响匹配或泄露标题、Page/祖先移动实时展示。
- [x] 5.4 实现同 Page/Generation 的动态相邻 Chunk 扩展及原始 revision source 回读；测试边界、来源校验失败、多来源和跨 Page/Workspace 拒绝，候选不声明证据充分。
- [x] 5.5 实现按有效授权范围的完整覆盖检查及整次字面降级；测试选中范围内缺索引即全部降级、范围外缺索引不影响、空范围、就绪自动恢复、不合并排序、最终一致快照中授权/覆盖/排序/来源相同、模式改变后有界重试。
- [x] 5.6 实现非泄露性 API 反馈和临时模型不可用错误；测试索引失败、模型故障、权限变化、当前标题/路径和逐项来源信息；更新 API 使用说明并检查原知识库界面回归。

## 6. 端到端验证与规格一致性

- [x] 6.1 在独立 SQLite 与 PostgreSQL 运行完整 Pytest，记录真实数据库、Mock 和环境跳过；确保 SQLite 原功能和单中文字符搜索无回归，PostgreSQL 使用真实扩展和向量查询。
- [x] 6.2 用真实本机 Ollama 和独立 PostgreSQL 跑创建→索引→检索→编辑→整体降级→恢复混合→回收/恢复→永久删除；模拟模型中断和 Worker 重启，保存耗时、结果及未验证项。
- [x] 6.3 对授权检索及降级进行 API 与适用的 Vitest/Playwright 回归，验证前端旧搜索与知识编辑不受影响；不实现 Agent/Context。
- [x] 6.4 逐场景核对五表、所有业务写入入口、状态转换、API、来源和清理。核对未来新增 Page 追赶和原子切换兼容约束。收集 0.3、1.4 的独立证据，运行 OpenSpec 严格校验，记录 Supabase NOT VERIFIED 与人工验收。

## 需求与任务对应

下表以[增量规格](specs/knowledge-retrieval/spec.md)中的需求名称为索引。未来 Profile 场景在 V1 以设计检查和数据库兼容夹具验收。

| Requirement | 验证任务 |
| --- | --- |
| Keep Retrieval separate from existing knowledge search | 1.1, 5.1, 5.2, 6.1 |
| Restrict each retrieval to an authorized Page scope | 1.2, 5.1, 6.3 |
| Revalidate sources before returning candidates | 5.4, 5.5, 5.6 |
| Preserve explicit empty scopes | 5.1, 5.5 |
| Build deterministic structure-aware source chunks | 3.1 |
| Preserve structured content during chunking | 3.2 |
| Represent Pages without an ordinary body chunk | 3.4, 4.3, 5.2 |
| Trace every body Chunk to its original revision | 1.2, 3.3, 5.4 |
| Preserve source coordinate semantics | 3.3, 5.4 |
| Keep indexing intent atomic with knowledge mutations | 2.1–2.6, 6.4 |
| Rebuild only for relevant metadata changes | 2.3, 2.4, 5.3 |
| Activate only a complete current generation | 2.1, 2.5, 4.1, 4.3 |
| Process index jobs reliably | 4.1, 4.2, 4.4, 6.2 |
| Remove retired and deleted derived content | 2.6, 4.5, 4.6, 6.2 |
| Use the fixed embedding configuration | 1.3, 3.1, 4.2 |
| Return current scoped retrieval candidates | 5.2, 5.3, 5.4, 5.6 |
| Expand adjacent chunks within their authorized Page | 5.4 |
| Fall back for an incomplete authorized scope | 1.4, 5.5, 6.2 |
| Preserve the future dynamic model catch-up boundary | 1.2, 4.5, 6.4 |
| Migrate SQLite business data before retrieval backfill | 0.1–0.3, 1.4 |
| Gate backfill on verified business cutover | 0.3, 1.4, 6.4 |
| Fence each generation to a job execution | 1.2, 4.1, 4.3, 4.5 |
| Deduplicate jobs and authorized rebuild requests | 1.2, 2.1, 4.1, 4.4, 4.6 |
| Retain only bounded operational metadata | 4.5, 4.6 |

## Workflow follow-up

- 等用户确认本提案并明确授权后才使用 OpenSpec Apply；实际部署、迁移和云项目操作需独立授权。
- 实施和测试完成后等待用户验收，再 Sync 主规格并 Archive；RET-02～RET-06 的职责待用户另定。
