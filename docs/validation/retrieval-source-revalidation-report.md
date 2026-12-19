# RET-01 来源一致性修复与 PostgreSQL 诊断报告

日期：2026-11-28

## 结论

- RET-01 的来源一致性缺陷已在独立 OpenSpec Change `revalidate-retrieval-source-consistency` 中实现。检索候选只从 provider 调用完成后的新鲜 PostgreSQL 一致性快照构建；并发撤权、回收和删除时不返回旧候选，未索引的新正文使用当前字面降级。
- 本次修复没有新增依赖、表或迁移，也没有修改 Retrieval 混合排序和 Page 级索引行为。
- 另一个此前偶发的 `test_activation_rollback_and_exact_cleanup_preserve_other_profile` Job 领取失败未能复现，且失败现场未能捕获。暂不能认定其根因已查明或已修复；对应 OpenSpec 诊断任务仍待完成。
- 用户确认的 Agent 检索能力开关决策已记录于 `docs/product/product-brief.md`，只作为未来 Tool Gateway/UI 的约束；本次没有实现 Gateway、工具注册开关或 UI。

## 实际架构

```mermaid
flowchart TD
    A[FastAPI Retrieval API] --> B[Preflight REPEATABLE READ]
    B -->|授权范围与索引覆盖| C{是否需要向量}
    C -->|需要| D[Ollama Embedding Provider]
    C -->|不需要或范围为空| E[跳过 Provider]
    D --> F[Fresh Final REPEATABLE READ Snapshot]
    E --> F
    F --> G[重新验证 Owner / Workspace / Page 白名单 / Tag / 当前代次]
    G --> H{范围内所有活动 Page 均已索引当前输入?}
    H -->|否| I[同一快照执行整请求字面降级]
    H -->|是| J[pg_trgm + pgvector 混合检索]
    I --> K[同快照解析 Revision / Block Source / 标题 / 路径]
    J --> K
    K --> L[提交快照并返回候选]
```

查询向量不是授权或候选数据；只有最后快照中的业务行、索引覆盖和来源解析会进入响应。空授权范围短路，不调用 Embedding。

## 并发处理时序

```mermaid
sequenceDiagram
    participant API as Retrieval API
    participant DB as PostgreSQL
    participant Model as Ollama Embedding
    participant Writer as KB 写入服务
    API->>DB: Preflight：验证 Owner/范围/覆盖
    DB-->>API: 仅返回是否需要向量，不携带候选
    API->>Model: 事务外生成查询向量
    Model-->>API: 查询向量
    Note over Writer,DB: 期间可提交编辑、回收、删除或所有者变更
    API->>DB: 新 REPEATABLE READ；锁 Workspace 与授权 Page
    API->>DB: 重验权限、活动范围、最新索引覆盖
    alt 输入版本已变化但 Page 仍可访问
        API->>DB: 丢弃旧代次候选，同快照做当前正文字面降级
    else Page 已回收/删除或 Workspace 已撤权
        DB-->>API: 非披露 404，不返回候选
    else 最终组装期间发生写竞争
        DB-->>API: SQLSTATE 40001
        API->>DB: 新快照重试一次（复用查询向量）
        alt 再次冲突
            DB-->>API: 409 scope_changed，无候选
        end
    end
    API->>DB: 在共享锁保护下完成来源解析并提交
    DB-->>API: 当前快照响应数据
```

共享锁只覆盖最终短事务，不覆盖 Ollama 调用。KnowledgeTree 的正文/元数据/树移动/回收恢复/永久删除、标签 CRUD 和 Page-Tag 关联写入都先对同一个 Workspace 行取 `FOR UPDATE`；响应先取其 `FOR SHARE`，再按排序后的 ID 对活动授权 Page 取 `FOR SHARE`。因此这些服务写入无法越过候选组装。标签关联行不额外逐行加锁，但过滤集合与响应内容来自同一个 `REPEATABLE READ` 快照，表达该快照时刻的标签关系。节点祖先路径、Revision、IndexState、Generation、Chunk 与 Source 映射也从同一快照读取；Worker 不能激活过期输入，且 MVCC 保证并发清理不删除当前快照可见的数据。快照提交是响应授权与来源的一致性线性化点；如果 PostgreSQL 在 `REPEATABLE READ` 下遇到已修改的锁定行，使用新 Session 有界重试一次，再失败则 `409 scope_changed`。

该保证的线性化点是最终数据库事务提交：在这个点之前已提交的授权撤销或内容变化会被重验、降级、拒绝或重试；在这个点之后提交的撤权不能撤回已经组装并提交的响应数据。系统不跨越 HTTP 网络发送持有数据库锁。

## 代码与规格

- `backend/folio/retrieval_api.py`：将请求拆分为 Preflight、事务外 Query Embedding、最终快照三个阶段；最终阶段再次解析 scope 和 coverage，锁 Workspace 与授权 Page，选用当前输入的混合检索或全请求字面降级。
- `backend/tests/test_retrieval_api.py`：真实 PostgreSQL 并发测试覆盖 Embedding 期间 Page 编辑、回收、永久删除、Workspace 所有者变化；也覆盖最终快照的一次冲突重试、重试耗尽、空范围短路和既有状态码契约。使用确定性 Embedding Provider，不调用付费模型。
- `openspec/changes/revalidate-retrieval-source-consistency/`：新增独立 Change；无 DB schema 变更。
- `docs/product/product-brief.md`：记录 Research、Editing、Curator 的关键词/语义工具默认开关，关闭即不注册工具，正文读取和知识树浏览保持为独立基础工具，后台索引不受工具开关影响。

## PostgreSQL 偶发 Job 领取失败诊断

### 证据

- 曾有一次完整后端运行中，`test_activation_rollback_and_exact_cleanup_preserve_other_profile` 在领取 Profile B 的 Job 时观察到 `claim()` 返回 `None`。该轮没有保存失败时的 Job 行、数据库时间或锁等待信息，因此当时没有足以定位根因的现场证据。
- 精简后针对该测试连续运行 100 次，100/100 通过（此前诊断记录）。
- 本轮在隔离 PostgreSQL 18 的完整 `backend/tests` 顺序运行，203 passed，3 skipped；该用例再次通过。
- PostgreSQL fixture 为每个用例生成随机 schema，测试前迁移，teardown `DROP SCHEMA ... CASCADE`；知识和 Retrieval 表均处于该 schema，扩展留在公共 schema。未发现跨用例共享业务行的证据。
- 针对该用例新增了仅在 `claim()` 返回 None 时执行的诊断失败信息，采集排队 Job 的 profile/status/not_before/Workspace/Page/kind、数据库当前时间、阻塞 PID 和 `search_path`。当前重复和全量运行均未触发该诊断分支。

### 当前判断

数据污染、schema 复用及测试顺序依赖尚无证据支持；随机 schema 和全量顺序复跑降低了这些假设的可能性。Job due-time/数据库时钟边界或短暂锁竞争仍不能被排除，但因无法在失败时取得诊断数据，不能把它们写成根因，也没有据此修改生产领取逻辑。若复现，新增诊断会直接给出 queued/retry_wait 行是否存在、`not_before` 与 DB 时钟关系及锁状态。

## 测试记录

测试使用每次新建的临时 PostgreSQL 容器及随机 schema，安装 `vector`、`pg_trgm`。未连接或写入既有 Folio 数据库；测试结束已删除临时容器。真实 Ollama 端到端测试未开启，新增并发行为使用确定性向量 Provider。

| 项目 | 实际命令 | 结果 |
|---|---|---|
| Retrieval API PostgreSQL 专项 | `uv run --python 3.12 pytest tests/test_retrieval_api.py -q` | 14 passed |
| 后端全量（SQLite + 隔离 PostgreSQL） | `uv run --python 3.12 pytest tests -q --tb=short` | 203 passed, 3 skipped, 94.91s |
| 三项真实 Ollama 集成 | `uv run --python 3.12 pytest tests/test_retrieval_embedding.py::test_real_ollama_provider_identity_and_vector tests/test_retrieval_worker_integration.py::test_real_index_retrieve_and_edit_falls_back_then_recovers tests/test_retrieval_worker_integration.py::test_real_chinese_semantic_and_keyword_retrieval_with_verified_sources -q -rs --tb=short` | 3 passed in 17.85s；真实本机 Ollama + 隔离 PostgreSQL 18 + `vector` / `pg_trgm` |
| OpenSpec 严格校验（变更归档前） | `openspec validate --all --strict` | 8 passed, 0 failed |
| OpenSpec 严格校验（变更归档后） | `openspec validate --all --strict` | 6 specs passed, 0 failed |
| 工作区空白检查 | `git diff --check` | 通过；仅有既有 LF/CRLF 提示 |

默认全量命令中 3 个 opt-in 项跳过；它们随后由上面的定向真实集成命令全部补跑通过：

- `test_real_ollama_provider_identity_and_vector`：需显式设置 `FOLIO_TEST_REAL_OLLAMA=1`。
- `test_real_index_retrieve_and_edit_falls_back_then_recovers`：需显式设置 `FOLIO_TEST_REAL_RETRIEVAL=1`。
- `test_real_chinese_semantic_and_keyword_retrieval_with_verified_sources`：需显式设置 `FOLIO_TEST_REAL_RETRIEVAL=1`。

Supabase、生产工作负载及真实业务数据没有验证。

## OpenSpec 状态

- 来源一致性实现任务 1.1–1.4 有测试证据并已标记完成。
- Job 偶发领取失败没有复现，也没有确认根因；该未解决缺陷与原始诊断任务已迁移至 [`postgresql-index-job-claim-intermittent.md`](../defects/postgresql-index-job-claim-intermittent.md)，未标记为已修复。
- RET Change 已同步并归档至 `openspec/changes/archive/2026-11-28-revalidate-retrieval-source-consistency/`。Agent Foundation 已同步并归档至 `openspec/changes/archive/2026-11-28-agent-foundation/`。

## Git 与资源

- 当前分支仍为 `main`；工作区包含本项目此前已存在的大量 Agent Foundation、Retrieval、KB 和 MVP-01.5 未提交内容。本轮未执行暂存、提交、切换分支、清理既有文件或任何远端操作。
- 新增本次报告和 RET 来源修复 Change 文件，且修改 Retrieval API 测试。没有修改数据库迁移或正式业务数据库。
- 本次临时 PostgreSQL 容器已清理；先前 Folio/RAGFlow 容器未停止或更改。
- 最终 `openspec list --json` 中无活动 Change；`openspec validate --all --strict` 对全部 6 份主规格通过。
