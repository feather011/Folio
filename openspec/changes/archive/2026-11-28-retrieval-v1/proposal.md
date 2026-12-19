# Proposal

## Why

Folio 的正式知识库已经有按 Workspace 授权的字面搜索和不可变正文版本，但尚无可追溯、严格跟随当前版本的混合检索投影。POC-02 证明 PostgreSQL 方案值得进入设计，合成样本并未证明生产质量或部署兼容性。

## What Changes

- 增加独立的 Retrieval API 和统一 PostgreSQL 检索投影，采用 pg_trgm、pgvector、关键词主导的加权 RRF；保留现有知识库字面搜索及单中文字符语义。
- 从指定正文版本、Page 标题和结构上下文生成可追溯 Chunk；将当前标签、路径、权限和回收状态作为业务数据实时使用。新建空白 Page 不产生正文 Chunk，其标题仍可按关键词检索。
- 将索引意图与相关知识库写入放入同一 Session 和事务，独立 Worker 按 Page 批量调用固定的 Qwen3-Embedding-0.6B Ollama 模型，采用防抖、租约、fencing、有限重试及完整 Generation 的原子激活。
- 保证正文、标题、回收和恢复变化立即阻止旧输入被检索；永久删除立即取消可见性并以可保留身份的清理意图异步清理派生数据。
- 对当前请求授权范围逐页检查索引覆盖；存在未就绪活动 Page 时，整次请求采用范围安全的基础字面搜索并报告覆盖状态。
- SQLite 继续提供既有知识库和基础搜索，不提供 Retrieval；保留 PostgreSQL 真实验证与 Supabase 兼容性未验证的区别。
- 本 change 交付可在隔离环境验收的离线 SQLite → PostgreSQL 业务迁移工具和切换手册。对既有 SQLite 数据，迁移验收和业务切换先于 Retrieval 回填与启用。真实迁移与回退须另行授权。
- V1 固定 Qwen3-Embedding-0.6B、1024 维、单 Profile。五表约束、查询和清理按 Profile 隔离，为已确认的未来动态追赶、覆盖核验和原子切换保留边界。
- 每次 Job 领取以 Job ID 和执行 fence 绑定 Generation。索引任务按当前输入去重，重建使用服务端意图版本，人工重试使用失败 Job ID。阶段性清理派生数据并限期保留脱敏元数据。

## Capabilities

### New Capabilities

- `knowledge-retrieval`: 定义隔离授权范围内的混合检索、可追溯来源、版本一致的索引代次、任务恢复及请求级降级。

### Modified Capabilities

- 无。沿用 [knowledge-workspace](../../specs/knowledge-workspace/spec.md) 的正文版本、字面搜索、权限、回收和导入规则；本变更不重述或替换这些主规格。未来若确认现有行为需要改变，须另行更新对应规格。

## Impact

- 预计影响 FastAPI 应用服务、KnowledgeTreeService 的 Page 创建/保存/标题/回收路径、Markdown 导入事务、独立 Worker、Ollama 窄适配、SQLAlchemy/Alembic 和 PostgreSQL；不改 Agent、Context 或既有搜索 API 契约。
- 规划新增独立 Retrieval 和索引任务状态/人工重试接口；服务端身份和授权仍由现有业务边界负责。
- 已确认的模型、清理、授权和降级规则属于 V1；初始权重、限额与超时是可测量的工程默认值。OpenSpec 评审不构成部署、迁移或实现授权。
- RET-01 第二轮交付 [设计](design.md)、[验收规格](specs/knowledge-retrieval/spec.md)和[后续任务](tasks.md)。RET-02～RET-06 的编号含义待另行定义。双 Profile 运行、在线切换与跨 Profile 动态追赶属于未来升级能力。
