# RES-01 执行韧性实施与离线验收

日期：2026-12-14
结论：本地离线恢复、部分产物持久化、订阅重连、工程回归及隔离部署/本地向量索引冒烟已完成。没有发起付费模型、账户或 Token 计数请求；仅使用本机 Ollama embedding 模型验证索引。该结论不证明真实 Provider 质量，也不改变历史 AQ 质量结果。

## 已交付行为

- 资源账本、可配置预算、每 Run `$1` 费用硬上限及预发送连接失败的有限恢复沿用现有实现。价格或套餐计费无法可靠核验时，付费 Provider 请求仍拒绝出站；本轮未启用或绕过该门禁。
- 明确可判定为请求发送前失败的连接异常，最多进行两次额外尝试。每次物理请求重新核验取消、deadline、授权/fence 和原 Run 预算，SDK 重试关闭。429、额度、认证、读写超时和未知送达结果不会盲目重试。
- SSE 断开只解除订阅，执行状态由数据库及进程内执行者管理；可重新读取状态和订阅。用户取消、lease/fence 丢失、权限撤销、CAS 冲突及未知副作用仍然停止执行。
- Editing 的单个合法 Proposal/新页草稿，或 Curator 的合法整理方案，在完整最终回答失败时，可按已冻结模式和运行输入进行独立校验，再与来源、证据、Turn、候选及 `partial` 终态在同一受 fence 保护的事务中提交。报告回执由服务端固定生成，明确运行未完成、产物待审核、知识库未修改。
- 候选验证、来源授权、冻结版本、Proposal/计划契约或事务任一检查失败时，不持久化候选，Run 仍失败。取消中的 Run、临时运行、多类冲突候选及不可保留来源不进入部分提交。
- `partial` 是明确的非成功终态，不能通过普通状态转换伪造；HTTP 状态、SSE 重连、聊天流与前端均读取实际终态并显示“部分完成/待审核”。Review 仍需用户显式确认后才改变知识库。
- SQLite 迁移 0025 重建 Run 表后会恢复历史 0017 的 Session/Run 输入快照触发器；PostgreSQL 导入工具的目标版本更新至 0025。降级遇到已提交 partial Run 会拒绝移除其关联记录。

核心调用链：

```text
Pydantic AI / CoreRun
  -> 有界模型请求和工具执行
  -> 完整回答成功：commit_successful_run
  -> 最终阶段失败：独立验证候选
  -> COMMITTING + 同一 Run fence
  -> commit_partial_run
       -> 重新核验输入快照、权限、来源、证据、CAS、幂等与 Artifact
       -> 同事务写入 Turn、Artifact 和 partial 终态
  -> run-partial / 数据库状态回读
  -> UI 显示非成功的待审核产物
```

关键事务入口为 [run_service.py](../../backend/folio/run_service.py) 的 `commit_partial_run` / `_commit_run_turn`；执行期候选独立校验位于 [runtime_service.py](../../backend/folio/agent_runtime/runtime_service.py)；终态约束位于 [run_domain.py](../../backend/folio/agent_runtime/run_domain.py)；重连状态位于 [runtime_api.py](../../backend/folio/agent_runtime/runtime_api.py)；迁移位于 [0025_partial_agent_runs.py](../../backend/migrations/versions/0025_partial_agent_runs.py)。

## 验证证据

- 最新全仓 Pytest：`1034 passed, 41 skipped`，使用隔离 PostgreSQL 18/pgvector 容器；全程未使用付费 Provider。该全量覆盖 SQLite 和 PostgreSQL 测试分支。
- 最初全量出现的 15 个失败已定位并修复：数据库时钟比较改为同一 DB 时钟；SQLite 0025 重建表后恢复旧快照触发器；迁移导入工具和测试同步目标版本；最终输出失败但候选通过独立契约时改测为合法 `partial`。
- 定向此前失败集：`31 passed`；涵盖最终 Schema 失败保留候选、迁移触发器与 PostgreSQL 导入等。
- Vitest：`26 files / 106 tests passed`。
- TypeScript 与 Vite Production Build 通过；现有大入口 bundle 告警仍在。
- Playwright（均为本地 API + TestModel，非真实模型质量测试）：失败工具流程 `1 passed`；Research/Editing 闭环 `1 passed`；取消/刷新/重连 `2 passed`；Curator 方案及确认 `2 passed`。
- OpenSpec 严格校验：`26 passed, 0 failed`；`git diff --check` 通过。
- OpenSpec 4.2 已完成：三个模式均有真实本地 API/领域服务路径与 SQLite/PostgreSQL 测试；测试模型用于确定性离线验证，不代表真实模型验收。
- 使用独立 Compose 项目、禁用付费 Provider、随机本地凭证和临时数据库完成部署冒烟：当前源码构建 API/Web 镜像、数据库迁移、DB/API/Web/Worker 健康检查均通过；通过本地 API 创建文件夹后重启 API，读取确认数据仍在。
- Worker 通过受限的 nginx loopback Ollama bridge 连接本机 Ollama `0.40.16`。在独立 Workspace 创建合成 Page 后，状态由 `pending` 转为 `ready`，正文更新至 Revision 2 后完成重新索引，限定 Page 的检索返回 1 条候选。实际 embedding 模型为本机 `qwen3-embedding:0.6b-q8_0`，digest 与部署固定值相符。
- 冒烟地址 `http://127.0.0.1:5289/` 仅在测试期间开放；随后只清理本次 Compose 项目及其临时卷、随机凭证文件。已有用户 Compose 项目、容器和数据卷未触碰。
- 本轮没有向付费 Provider 发起请求，没有查询账户余额或 Token 计数，新增模型费用为零。

41 项跳过保留原测试条件；包括需 PostgreSQL 锁语义的 SQLite 分支，以及显式 opt-in 的 Ollama/Worker/真实集成检查。PostgreSQL 对应参数分支已在本次全量通过。未把跳过项改成通过，也未降低断言。

## 尚未完成及安全边界

1. 真实付费 Provider 质量、真实联网研究及真实模型故障恢复未验证；本轮 Agent 浏览器工作流均为确定性测试。
2. 不支持任意执行节点的崩溃恢复或模型调用 exactly-once。未知发送/计费结果不会重试。进程重启后的执行恢复遵循数据库 lease/终态，不承诺任意 checkpoint 继续。
3. 候选仅在已满足现有 Proposal/Curator Artifact 契约时可部分保存；任意内存候选不会升级成可审核产物。正式知识写入仍要求用户确认。
4. bundle 体积告警及历史 Agent 质量问题不属于本次范围，历史 AQ 结论保持原样。

## OpenSpec

- 完成：1.1–1.2、2.1–2.4、3.1–3.3、4.1–4.3。
- 未完成：无。
- 当前进度：`13/13`。
- `openspec validate --all --strict`：26 项通过，0 项失败。

## Git 与环境

- 核心实现提交：`eddfc8d feat(runtime): persist validated partial agent artifacts`。最终部署证据与报告校订作为独立文档提交。
- 回归运行时使用的集成工作树包含原有 README、AGENTS、Research 策略、前端文件、AQ 文档和本地证据；这些改动未混入 RES 实现提交，仍原样保留。另有少量混合文件中的非 RES hunks 保持未提交。
- 没有执行 Push、Merge、Sync 或 Archive。
- 测试使用的临时 PostgreSQL 容器名为 `folio-resilience-pg-test`，镜像自动附带了一个匿名临时数据卷。测试后仅停止并移除了该临时容器及其临时卷。隔离 Compose 冒烟另创建唯一项目卷并在验证后移除。用户已有容器和数据卷未被操作。
- 付费请求门禁保持关闭，费用无法核验时不会发送请求。
