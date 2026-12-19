# Folio SQLite → PostgreSQL 离线迁移手册

本手册对应 `backend/folio/sqlite_to_postgres.py` 当前契约：SQLite 来源支持 Alembic `0001`–`0025`，隔离 PostgreSQL 目标必须已升级到 `0025`。它描述的是显式业务数据迁移，不执行运行环境切换，也不回填 Retrieval 投影。

## 1. 隔离演练

演练必须使用可丢弃的专用 PostgreSQL 数据库和合成 SQLite 数据。不要将 `FOLIO_TEST_POSTGRES_URL` 指向个人正式数据库。PostgreSQL 测试每次建立独立 schema，测试结束删除该 schema；目标库需预装 `vector` 和 `pg_trgm`，测试角色还需要创建 schema 和隔离角色的权限。

```powershell
Set-Location backend
uv run --locked pytest tests/test_sqlite_to_postgres.py -q
uv run --locked python -m tests.probe_retrieval_infra --postgres
```

需要验证 Ollama 时，将探针明确指向本机服务，并从已批准的模型清单填写名称和 digest；不要把服务凭证写进仓库。探针实际检查模型身份、1024 维输出、批量输入及输入限制。仅在 `FOLIO_TEST_REAL_RETRIEVAL=1` 等显式 opt-in 已核对后运行对应 Worker 集成测试。

## 2. 迁移边界与前置条件

迁移分成两个独立过程：

1. **业务数据迁移**：复制 Workspace、知识树、Revision、标签、链接、回收站、Session/Turn、Evidence/Citation、Proposal、Research 保存记录、Editing 草稿、文档 Citation 及 Curator 计划等当前业务表。
2. **Retrieval 投影回填**：迁移完成并切换到 PostgreSQL 后，按 [Retrieval 运维手册](retrieval-v1.md) 对活动页面建立索引。SQLite 不保存五张 PostgreSQL Retrieval 投影表。

真实业务迁移必须单独获得授权。开始前需要：

- 确认 SQLite 文件、owner 映射、目标数据库与 schema；保存独立、可恢复的 SQLite 备份。
- 停止所有会写 SQLite 的服务和 Worker，等待事务结束，并阻止旧服务自动恢复写入。
- 确认 PostgreSQL 目标是独立专用库/schema，目标没有未知应用对象或业务数据。
- 目标必须使用当前 Alembic head `0025` 初始化，且五张 Retrieval 投影表为空。
- 配置仅存在于本机环境中的 `FOLIO_MIGRATION_TARGET_URL`。命令行明确传入目标数据库名和 schema；工具会比对实际连接身份。
- 所有 Agent Run 必须为终态；活动的 `created`、`preparing`、`running`、`committing` Run 会导致迁移拒绝。
- 选择尚不存在的受保护快照路径。工具拒绝覆盖已存在文件。

## 3. 生成快照并复制

在 `backend/` 目录执行：

```powershell
uv run --locked python -m folio.sqlite_to_postgres `
  --source '<SQLite 源文件>' `
  --snapshot '<新快照文件>' `
  --target-database '<明确的目标数据库名>' `
  --target-schema '<明确的目标 schema>' `
  --confirm-offline-dedicated-target
```

工具会在 SQLite 上获取 `BEGIN IMMEDIATE` 写锁，再通过 SQLite Backup API 捕获包含已提交 WAL 数据的一致快照。较早版本只在副本上升级到 `0025`；正式 SQLite 源不会因这一步被迁移。`0008` 之后已有的 Revision UUID 会保留，旧版本按迁移规则补齐。复制前会检查关系完整性和所有 Agent Run 终态。

目标仅允许当前 Folio `0025` 的应用 schema。除完全匹配的原始 Demo seed 外，业务表必须为空；已有的五张 Retrieval 投影表必须为空。复制与逐表核验在同一个 PostgreSQL 事务中执行。安全报告只输出状态、版本、行数和摘要，不包含正文或连接凭证。

完成首次 `copied` 或幂等 `already_matches` 后，工具会继续持有 SQLite 写锁并等待操作指令：

- `verify`：只读重核目标数据与仍冻结的源快照。
- `source-offline`：再次执行只读核验后退出。它不自动切换应用配置；操作者仍需保证旧服务离线。
- `cancel`：结束本次流程并释放锁；若之后重试，必须使用新快照重新冻结源。

若进程中断、目标提交结果不明或源锁丢失，不要直接重放旧操作。保留源和快照，重新检查目标；源解冻后如有写入，必须重新取快照。

## 4. 切换和验收

在保持 SQLite 冻结期间，使用只读 PostgreSQL 应用实例核对：

- Workspace、Folder/Page 树及页面当前正文、Revision 历史。
- 标签、链接、回收站及恢复后的状态。
- Session、Turn、消息来源、选择性模型历史、Run 输入快照。
- 内外部 Evidence/Citation、Proposal、Research 报告保存、文档 Citation 和 Curator 记录。
- 正确 owner 可读，错误 owner 请求拒绝；不触发默认 Workspace 创建或写操作。
- 工具 `verify` 状态和逐表摘要与复制结果一致。

只有迁移协调者确认目标只读核验通过、旧服务不会重新接流量并授权切换后，才单独修改服务配置并开放 PostgreSQL 写入。随后执行 Retrieval 回填并观察 Worker 完成状态；回填失败不回滚已验证的业务复制，按 Retrieval 手册重试。

## 5. 失败处理与回退边界

| 情况 | 处理 |
| --- | --- |
| 快照、预检、复制或核验失败 | 保持 PostgreSQL 目标离线，保留 SQLite 与快照。检查根因后用新的快照路径重试；不要删除或重建未知目标数据。 |
| PostgreSQL 尚未开放写入 | 确认目标没有业务写入后可取消本轮，并恢复原 SQLite 配置。SQLite 恢复写入后，下次迁移必须重新冻结和取快照。 |
| PostgreSQL 已开放写入或切换状态不明 | 将 PostgreSQL 视为权威数据源，先冻结并调查。切回 SQLite 需要另行授权、完整反迁或对账和回退验收；不可直接指回旧 SQLite。 |
| Retrieval 未就绪 | 保持业务迁移状态独立处理。检查 PostgreSQL 扩展、Worker、Ollama 和索引任务，再按手册回填；不要复制 SQLite 中不存在的索引数据。 |

本地隔离测试不等于真实业务数据迁移演练，也不证明 Supabase 兼容性、目标环境权限策略、数据规模下的停机时间或灾备恢复能力。真实迁移前需另行验证备份恢复、owner 映射和切换窗口。
