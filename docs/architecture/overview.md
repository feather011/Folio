# Folio V1 架构概览

Folio V1 面向本机个人使用，是 React + FastAPI 模块化单体；耗时 Retrieval 索引由独立 Worker 执行。Agent Runtime 复用 Pydantic AI Core 的模型与工具循环，Folio 自己负责 Run 生命周期、授权、来源追踪和领域事务。知识正文只有在用户保存、接受 Proposal、确认创建报告/文档或确认 Curator 计划后才写入。Context Workspace 已不是用户产品入口；运行输入冻结仍是后台一致性机制。

本地数据库有两种运行能力：SQLite 提供 Knowledge 与基础字面搜索；PostgreSQL + `vector`/`pg_trgm` + Ollama + Retrieval Worker 提供完整向量/混合检索。业务数据迁移是离线操作，迁移后需另行回填 Retrieval 投影。当前 Supabase 与真实业务迁移均未验证。

```mermaid
flowchart LR
  UI[React 工作台\n知识树 · BlockNote · Agent 面板]
  API[FastAPI\nWorkspace / Session / Run API]
  RM[Run Manager\n准入 · Fence · 流事件]
  CORE[Pydantic AI Core\n模型请求 · 工具循环]
  TG[Tool Gateway\n冻结范围 · 当前授权]
  CTX[Context Engineering\nRun 输入 · 预算 · SourceLedger]
  RET[Retrieval Service\n关键词 / 语义]
  WEB[Web Research\n公开搜索 / HTML 阅读]
  CUR[Curator Domain\n巡检 · 比较 · 审核计划]
  EDIT[Editing Domain\n编辑操作 · 分章节构建 · 草稿]
  EVD[Evidence / Citation]
  PRP[Proposal Domain]
  KNOW[Knowledge Services\nPage · Revision · Tree]
  PG[(PostgreSQL)]
  W[Retrieval Worker]
  O[Ollama Embedding]

  UI -->|REST + NDJSON| API
  API --> RM
  RM --> CTX
  RM --> CORE
  CORE -->|仅经批准的 Folio Tools| TG
  TG --> RET
  TG --> WEB
  TG --> CUR
  TG --> KNOW
  CTX --> PG
  TG --> EDIT
  CORE -->|候选来源与引用| EVD
  CORE -->|候选文档变更| PRP
  EDIT --> PRP
  EDIT --> KNOW
  EVD --> PG
  PRP -->|用户审核后| KNOW
  CUR -->|用户确认并重新校验| KNOW
  KNOW --> PG
  PG --> W
  W --> O
  W --> PG
  UI -->|显式保存 / 接受 / 创建| API
```

## 模块职责与真实入口

| 模块 | 职责 | 主要代码 |
| --- | --- | --- |
| 工作台 | 知识树、阅读/编辑、Session 对话、研究与审核 UI | `frontend/src/workspace.tsx`, `frontend/src/knowledge-workspace.tsx`, `frontend/src/page-editor.tsx`, `frontend/src/session-panel.tsx` |
| Run 管理 | Run 准入、单 Session 并发、取消/租约/Fence、最终提交 | `backend/folio/run_service.py`, `backend/folio/agent_runtime/runtime_api.py`, `backend/folio/agent_runtime/runtime_service.py` |
| Agent 核心适配 | Pydantic AI Core Agent、工具循环及事件转换 | `backend/folio/agent_runtime/core_adapter.py`, `backend/folio/agent_runtime/product_stream.py` |
| Context Engineering | 冻结资料输入、Token/请求预算、检索策略及来源账本 | `backend/folio/agent_runtime/research_preparation.py`, `backend/folio/agent_runtime/research_tools.py`, `backend/folio/agent_runtime/source_ledger.py` |
| Tool Gateway | 校验 Workspace、Page、Revision 和当前授权后访问服务 | `backend/folio/run_tool_gateway.py`, `backend/folio/agent_runtime/tool_adapter.py` |
| Retrieval | Postgres 关键词/语义查询和版本过滤；Worker 构建索引 | `backend/folio/retrieval_store.py`, `backend/folio/retrieval_worker.py`, `backend/folio/retrieval_chunker.py` |
| Web Research | 免费搜索提供方、公开 HTML 安全读取、外部 Evidence 与来源删除状态 | `backend/folio/agent_runtime/web_research.py`, `backend/folio/evidence_service.py` |
| Evidence / Citation | 正式证据、消息引用、文档 Revision 引用解析 | `backend/folio/evidence_service.py`, `backend/folio/document_citation_service.py` |
| Editing | 冻结选区操作、完整页面候选、长文分节草稿、新 Page 暂存 | `backend/folio/agent_runtime/editing_operations.py`, `backend/folio/agent_runtime/editing_build.py`, `backend/folio/editing_draft_service.py` |
| Proposal | 基础 Revision CAS、来源复核、接受/拒绝和原子保存 | `backend/folio/proposal_service.py`, `backend/folio/proposal_domain.py` |
| Curator | 有界确定性巡检、精确版本比较、关系概览、候选整理计划及确认后执行 | `backend/folio/curator_inspection.py`, `backend/folio/curation_service.py`, `backend/folio/curator_relationships.py` |
| Knowledge | Page/Folder、不可变 Revision、移动、回收站及正式写入 | `backend/folio/knowledge_tree.py`, `backend/folio/knowledge.py` |

## 关键调用与写入边界

```mermaid
sequenceDiagram
  participant U as 用户 / 工作台
  participant A as FastAPI
  participant R as Run Manager
  participant C as Context Engineering
  participant M as Pydantic AI Core
  participant G as Tool Gateway
  participant D as Editing / Proposal
  participant K as Knowledge + PostgreSQL

  U->>A: 创建 Run（Mode、可编辑目标、选区）
  A->>R: 身份校验、幂等准入、Fence
  R->>C: 冻结 Context 与资料版本
  C-->>R: 输入、策略、预算、来源账本
  R->>M: 执行模型/工具循环
  M->>G: 只读资料或创建候选工具调用
  G->>K: 重新授权后读取 Page/Revision
  G->>D: 选区操作 / 分章节候选
  D-->>M: 临时、可审查候选
  M-->>U: NDJSON 进度与候选展示
  U->>A: 明确接受 / 拒绝 / 确认创建
  A->>D: 事务内检查版本与来源
  D->>K: 创建新 Revision、引用和索引意图
  K-->>U: 保存结果，之后可重新读取
```

编辑候选生成期间不改动正式 Knowledge。接受 Proposal 或确认新 Page 创建时，服务端重新检查目标、基础 Revision、引用来源与请求幂等性，并复用 Knowledge 写入事务。单次模型调用的语义审查是辅助判断，不保证事实正确；确定性校验负责格式、权限、引用身份及版本冲突。

## 验证入口

- 后端：`backend/tests/`；PostgreSQL/SQLite 契约由 `tests/db.py` 提供隔离 schema/数据库。
- 前端单元：`frontend/src/*.test.ts(x)`。
- 工作台 Playwright：`frontend/playwright.config.ts`。
- Editing 富内容浏览器往返：`frontend/playwright.editing-content.config.ts`。
- 真实 Provider 隔离验收脚本与结果：忽略路径 `.local/editing-agent-v1-live/`；真实结果不属于自动化 TestModel 覆盖。
