# Proposal

## Why

Folio 已有 Context、Session、Evidence、Proposal 和 Retrieval 领域服务，也有通过 Pydantic AI Core 验证过的样例适配器，但用户还不能在真实 Session 中运行一个受权限约束、可取消、可追溯并能安全提交结果的 Agent。现在需要把这些能力接成完整产品运行闭环，同时保留 Folio 对身份、资料授权、历史留存和知识修改审核的控制。

## What Changes

- 新增 Folio-owned Agent Runtime：进程内 Run Manager、数据库单 Session 活动 Run 保护、取消/超时/遗留 Run 处理、Tool Gateway、Context Engineering 和 Pydantic AI Core 执行适配。
- 将真实 Session 消息发送接入已存在的 NDJSON v1 前后端流协议；按服务端模式与显式搜索开关注册工具，接通精确 Page 读取、知识树浏览、关键词/语义检索、Evidence 候选和单 Page Proposal 候选。
- 以当前冻结的 Context/Session 资料版本和配置构造每次 Run；执行期间不持有数据库事务，成功时由单一短事务提交 Run、Turn、获准的 Evidence/Citation/Proposal 与 Session 历史，失败或取消不提交本轮正式 Turn。
- 为历史筛选、完整模型请求预算、Run Source Ledger、动态来源授权、工具结果分类与工具调用预算建立明确契约；不静默截断 Focus，不把临时资料及不合规派生内容持久化。
- 为 Agent 关键词与语义搜索提供互不隐式调用的 Retrieval 执行路径；现有混合搜索入口和用户 Knowledge 搜索语义保持不变。
- 遵循 Agent Foundation 既有框架边界，并扩展 Context Workspace 与 Session Domain 契约，明确真实 Runtime 的资料和生命周期边界；Agent Loop、模型协议及流式事件适配仍由锁定的 Pydantic AI Core 提供。
- 不引入独立 Agent Worker、任务队列、断点续跑、历史摘要压缩、Research 专属研究策略或直接知识库修改；不提供虚假的模型执行结果。

Context configuration freeze is part of this Apply: published Snapshots capture Goal and Instructions with the existing policy and source manifest. Legacy Snapshots without provable values remain immutable and require explicit Refresh before Run admission.

## Capabilities

### New Capabilities
- `agent-runtime`: 管理 Folio Agent Run 生命周期、受限工具调用、上下文装配、流式执行和成功结果联合提交。

### Modified Capabilities
- `context-workspace`: 将 Full Focus、On-demand Focus 和冻结来源授权从配置/服务契约接入实际运行上下文，继续禁止静默截断及历史版本检索替换。
- `session-domain`: 将未来 Run Manager 的活动运行约束、冻结运行依据、取消/失败语义及成功提交接入 Session 生命周期，不改变线性、成功 Turn 和选择性历史持久化规则。
- `knowledge-retrieval`: 增加受授权、可显式选择的单模式关键词/语义检索服务契约，保持现有混合检索及其字面降级 API 的默认行为。

## Impact

- 主要影响 `backend/folio/agent_runtime/`、Context/Session/Evidence/Proposal/Knowledge/Retrieval 应用服务，FastAPI 路由、SQLAlchemy 模型及 Alembic/SQLite→PostgreSQL 迁移工具；前端影响 Session 面板、现有 assistant-ui/NDJSON 适配及运行状态。
- 依赖保持锁定的 Pydantic AI Core 2.77.0 与 Harness 0.77.0；不升级或替换 Agent 框架。Tool Gateway 只调用 Folio 服务，不拥有数据库写权限。
- 新增真实 Run API、Run 持久化与执行生命周期；不修改现有 Knowledge API 语义，不接入付费模型作为自动化测试前提。
- Apply 前置条件：EVD-01 与 PRP-01 完成用户验收及经授权的 Sync/Archive；PostgreSQL、锁定 tokenizer、Ollama 与 Retrieval Worker 的真实集成环境可用。Propose 不替代这些验收或归档授权。
