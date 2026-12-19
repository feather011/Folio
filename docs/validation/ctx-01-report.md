# CTX-01 Context Workspace 实施报告

日期：2026-11-29
状态：人工验收通过；离线迁移补充验证、全量回归、OpenSpec Sync / Archive 与严格校验已完成。

## 结果摘要

- 27/27 OpenSpec 实施任务已完成，并逐项核对实现与对应测试。
- 为 Context 提供了持久配置、独立 Focus/Scope、不可变快照、Freshness/Refresh、精确 Revision 读取和安全边界服务。
- 已将 Context 管理面板接入 Workspace；临时资料明确只保存在当前 UI 内存，不会发送给 Agent。
- SQLite 与真实隔离 PostgreSQL 的并发、迁移、删除和授权测试通过；未连接或修改真实业务数据库。
- 发现并修复了多 Context 切换时新 Context 可能跳回旧 Context 的缓存竞态，以及 structured API 错误消息被隐藏的问题。
- 离线迁移工具现兼容 SQLite Alembic 0001–0009；验证从 0008 来源保留 Revision UUID，并完整复制 0009 Context 配置、Snapshot、当前指针和 opaque Page/Revision 引用。
- 恢复锁定 tokenizer fixture 后，Retrieval 专项和后端全量回归均无跳过项；真实 Ollama 与隔离 PostgreSQL/Worker 集成已实际运行。

## 实际架构与模块职责

```mermaid
flowchart TD
  UI[ContextWorkspaceManager\nFocus / Scope / refresh / transient UI]
  API[Context Router\n认证与 HTTP 错误映射]
  APP[ContextApplicationService\nUoW / scope / snapshots / reads]
  DOMAIN[Context Domain\n纯业务契约与校验]
  KB[KnowledgeTreeService / PageRevision\n当前权限与精确 Revision]
  RET[RET-01 Retrieval Boundary\n仅允许当前有效 Revision]
  DB[(同一应用数据库\nSQLite 或 PostgreSQL)]
  UI --> API --> APP
  APP --> DOMAIN
  APP --> KB
  APP --> RET
  APP --> DB
  KB --> DB
```

主要位置：

- [context_domain.py](/<项目目录>/backend/folio/context_domain.py)：不依赖 Pydantic AI/Harness 的 Focus、Scope、Snapshot、Transient、Budget 和 Override 契约。
- [context_models.py](/<项目目录>/backend/folio/context_models.py)：Context 配置与快照映射表。
- [context_service.py](/<项目目录>/backend/folio/context_service.py)：授权 UoW、范围解析、快照发布、变化检测、批量精确读取、预算检查和 Retrieval 边界。
- [context_api.py](/<项目目录>/backend/folio/context_api.py)：认证路由、输入限制、稳定 HTTP 错误语义。
- [knowledge_tree.py](/<项目目录>/backend/folio/knowledge_tree.py)：不可变 Revision UUID 和 Knowledge 精确读取。
- [context-workspaces.tsx](/<项目目录>/frontend/src/context-workspaces.tsx)：Context 管理 UI；创建后立即更新查询缓存，避免切换竞态。
- [context-transients.ts](/<项目目录>/frontend/src/context-transients.ts)：运行级临时来源标识、去空白校验和清理。
- [workspace-api.ts](/<项目目录>/frontend/src/workspace-api.ts)：识别结构化 API 错误中的 `detail.message`，让刷新冲突等提示可读。

## 数据模型与迁移

迁移 `0008_revision_stable_uuid` 给 `page_revisions` 增加唯一 `revision_id`，为既有 SQLite/PostgreSQL 修订回填 UUID；原有 `(page_id, revision)` 整数版本、历史读取 API、恢复行为不变。

迁移 `0009_context_workspace` 新增：

- `contexts`：Workspace 内的持久配置与 `config_version`。
- `context_focus_sources`：正式 Focus Page/Folder 与注入方式。
- `context_search_policies`、`context_scope_sources`：各模式独立的搜索策略和自定义范围。
- `context_snapshots`、`context_current_snapshots`：不可变快照及当前快照指针；相同 fingerprint 复用。
- `context_snapshot_pages`、`context_snapshot_focus`、`context_snapshot_scope_pages`：快照中的 Page/Revision 身份、Focus 成员及每模式范围。

快照保存 Page ID、Revision UUID、版本号和标题快照等必要引用，不复制正式正文。快照对 Page/Revision 使用不带 Knowledge 外键的 opaque ID；永久删除 Page 不会被历史 Snapshot 阻止，也不会级联修改旧快照。读取已删除或失去授权的来源时拒绝返回正文。

## 一致性、授权与调用流程

1. 前端保存 Context 配置时提交 `expected_config_version`；服务端校验 Owner、Workspace、选择器类型和当前可用性。
2. Focus 与每种模式的 Scope 分开解析。Folder 展开为活动 Page 集合，Page ID 去重；显式空范围保持为空。Page 注入模式覆盖 Folder 继承模式；相互冲突的 Folder 继承拒绝发布。
3. 预览在一致性读取中计算配置、Focus 和每模式 Scope 的差异；用户确认时服务端重新解析指纹，资料已经变化则返回 409，要求重新审阅。
4. PostgreSQL 使用 `REPEATABLE READ`，先共享锁 Workspace，再按需锁 Context；SQLite 在读取前执行 `BEGIN IMMEDIATE`。Context 列表、详情、Freshness、Preview 和 Refresh 均在对应一致性边界中运行。序列化/锁冲突使用有限重试，耗尽后安全失败。
5. 批量正文读取必须匹配 Snapshot 中的精确 Revision UUID，并在同一授权事务重新校验 Owner、Workspace、活动 Page 和 Revision；批次全有或全无，不替换为最新正文。
6. Retrieval 边界在调用前将每个有效 Page allowlist Revision 与当前授权 Revision 比对；候选返回后还必须校验候选 Page、Revision 和来源身份。RET-01 不提供历史 Revision 向量检索。

## 框架复用边界

- **已复用**：SQLAlchemy/Alembic、现有 FastAPI Auth 依赖、KnowledgeTreeService/PageRevision 和 Agent Foundation 的类型契约。
- **Folio 自主实现**：Context 数据模型、授权与一致性事务、Scope/Focus Resolver、Snapshot Builder、Change Detector、预算失败关闭、精确读取与 Retrieval 边界适配。
- **仅契约/未来集成**：FrozenRunSnapshot 与 ContextOverrides 的框架无关准备契约、预算输入契约和 Retrieval 调用边界。
- **本阶段未实现**：Session 持久化、Evidence、Proposal、Tool Gateway、研究/编辑/维护 Agent、Agent 运行时的实际 Snapshot 注入或按需读工具。不能把测试契约当作这些能力已上线。

## 性能测量

使用 `backend/tests/measure_context_scale.py` 在隔离数据库中创建 1,000 个合成 Page，单次本地测量如下：

| 指标 | SQLite | PostgreSQL |
|---|---:|---:|
| 首次 Refresh Preview | 78.81 ms | 76.91 ms |
| 首次 Snapshot 发布 | 228.86 ms | 550.86 ms |
| 修改一页后 Preview | 130.04 ms | 176.02 ms |
| 修改一页后 Snapshot 发布 | 279.97 ms | 522.26 ms |
| Snapshot Page 引用行数 | 1,000 | 1,000 |
| 首次发布数据库增长 | 约 1,015,808 B | 约 843,776 B |
| 后续新 Snapshot 增长 | 约 1,024,000 B | 约 688,128 B |

这是本机合成数据的一次测量，不是生产性能承诺，也不报告 P95。当前保守策略不会自动清理历史 Snapshot；重复 fingerprint 会复用记录，但持续变化仍会导致存储增长，需要后续明确保留策略后再实现清理。

## 自动化验证

| 项目 | 命令 | 结果 |
|---|---|---|
| 离线迁移专项 | `uv run pytest tests/test_sqlite_to_postgres.py -q --tb=short`（隔离 PostgreSQL） | **16 passed**；覆盖 0008→0009 快照升级、UUID/Context/Snapshot 引用完整性、目标冲突、事务失败和重跑边界 |
| Retrieval 专项 | `uv run pytest tests/test_retrieval_*.py -q`（锁定 tokenizer、隔离 PostgreSQL、真实 Ollama/Worker opt-in） | **61 passed，0 skipped** |
| Pytest 全量 | `uv run pytest -q -rs --tb=short`（同上隔离环境） | **233 passed，0 skipped**；含 SQLite、真实 PostgreSQL、真实 Ollama 和 Worker |
| Context 专项 | `uv run pytest -q tests/test_context_workspace.py --tb=short`（SQLite + 隔离 PostgreSQL） | **26 passed** |
| Vitest 全量 | `npm test` | **43 passed，13 files** |
| Playwright 全量 | `npm run test:e2e` | **30 passed**，4 个隔离项目：Demo、Workspace、KB 验收、Context Workspace |
| TypeScript + Vite | `npm run build` | 通过；主 JavaScript bundle 约 2.01 MB，仍有 Vite 大包警告 |
| OpenSpec | `openspec validate --all --strict` | 归档后 **6 个主规格 passed，0 failed**；归档前含活动 Change 的全量校验为 **7 passed，0 failed** |
| Apply 任务核对 | `openspec instructions apply --change ctx-01-context-workspace --json` | **27/27 complete** |

锁定 tokenizer fixture 来自批准模型仓库的固定 Revision `fdbdb0320177f59749e02fd66fbdc86082872ef0`，SHA-256 为 `def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a`；仅存放在被忽略的 `.local/test-fixtures/`。真实 Ollama 模型 `qwen3-embedding:0.6b-q8_0` 的本机 digest 为 `ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`，输出维度 1024。测试使用专用 PostgreSQL 容器及隔离 schema；该容器在回归完成后移除。以上只证明当前本机/锁定版本组合，不代表 Supabase 或生产部署已验证。

浏览器回归覆盖 Context 创建和配置、空 Scope、禁用某模式、Folder 展开到嵌套 Page、焦点资料和草稿保留、刷新预览、预览后的并发 Revision 修改及重新确认、临时资料本地清理。测试运行中的 React `flushSync` 控制台提示来自既有 BlockNote 编辑器交互，不导致用例失败。

## 尚未完成或限制

- 不存在正式 Agent Run，因此没有真实模型 Token 估算器/生产模型上下文限制；服务收到可信预算才装配 Full Focus，缺失或超限时拒绝，不能静默截断。
- On-demand 目前仅有配置、显示和范围契约；Agent 主动读取要等 Tool Gateway。
- 临时编辑内容、选区和粘贴文本仅通过当前 UI 内存模拟，不持久化、不发给 Agent，也没有跨刷新恢复。
- 外部上传、URL 和其他外部资料持久化不属于 CTX-01。
- 快照保留当前无限制；大 Workspace 的历史引用存储增长需要后续策略。
- Supabase 兼容性、生产负载、多模型 Profile 升级、实际 Retrieval/Agent 执行尚未验证或实施。

## 归档与 Git 边界

- CTX-01 已 Sync 并归档至 `openspec/changes/archive/2026-11-29-ctx-01-context-workspace/`；严格校验通过。
- 未 Commit、Push、Merge；未改暂存区。工作区有此前 Agent Foundation、RET-01、MVP/KB 等未提交内容，本次没有清理或覆盖。
- 离线迁移演练只使用合成 SQLite 源和专用 PostgreSQL 测试库；没有触碰真实业务库、切换运行配置或写入用户数据。前后端验收预览维持在 `http://127.0.0.1:5196/` 与 `http://127.0.0.1:8022/`。
