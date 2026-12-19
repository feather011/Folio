# RSA-02 联网 Research Agent 最终验证报告

日期：2026-12-05（Asia/Shanghai）
OpenSpec Change：`rsa-02-research-agent-web`
实现边界：仅公开 HTML、Tavily Keyless → Exa Keyless MCP 免费搜索链；复用 Folio Research Runtime、SourceLedger、Evidence/Citation 与 Knowledge 写入服务。

## 架构与业务调用链

```mermaid
flowchart LR
  UI[Research 面板] --> API[Session / Run API]
  API --> RT[Agent Runtime 与冻结能力]
  RT --> G[RunToolGateway]
  G --> WS[Web Search: Tavily → Exa]
  G --> WR[SafeHtmlReader]
  WS --> L[Run SourceLedger: 临时候选]
  WR --> L
  RT --> R[ResearchState / 充分性评估]
  L --> C[成功 Turn: 外部 Evidence + Citation]
  C --> UI
  UI --> P[报告预览、标题、目标 Folder、确认]
  P --> K[ResearchReportApplicationService]
  K --> DB[(单一 Knowledge 事务: Page + Revision + 链接 + Retrieval 意图 + 幂等绑定)]
```

关键边界：搜索摘要始终只是线索；只有 SafeHtmlReader 实际读取并被 Research 采用的有限原文片段才可形成外部 Citation。网页正文不进入原生模型历史、NDJSON 事件或日志。报告保存是用户单独确认的 Knowledge 写入，不启动 Editing Run、不创建 Proposal。来源删除后，Session Citation 保留非内容 tombstone；已保存 Page 是独立正文，不会被 Session 来源删除改写。

## 真实联网及模型验收

### 免费搜索与网页读取探针

真实无凭证探针记录见 [`rsa-02-live-probes.json`](rsa-02-live-probes.json)，详细配置、时间和限制见 [`rsa-02-web-research-validation.md`](rsa-02-web-research-validation.md)。本次固定英文 OWASP SSRF 和中文 PostgreSQL 18 查询中，Tavily Keyless 与 Exa Hosted MCP 均返回成功；实际列表中包含 OWASP 与 PostgreSQL 来源。此前真实 SafeHtmlReader 探针读取 OWASP 页面成功，并确认本机 SSRF fixture 在连接前被拒绝。少量样本只证明调用可行，不构成搜索质量或稳定性能基准；匿名服务的免费额度和可用性会变化。

### DeepSeek 端到端

真实验收使用隔离 PostgreSQL schema、真实 DeepSeek `deepseek-flash`、真实 Tavily Keyless / Exa MCP 与真实 SafeHtmlReader。去敏证据保存在忽略路径 `.local/rsa02-live/real-run-evidence.json`（未提交）。实际链路如下：

1. Research Run 调用 `web_search`，得到四条候选。
2. 对 OWASP SSRF Cheat Sheet 与 OWASP Top 10 A10 进行 `web_read`；运行中检查研究维度并以 `sufficient_evidence` 停止。
3. 成功 Turn 保存 5 个 Citation 锚点，指向两个实际读取的外部页面，包含可核验的短引文。
4. UI 报告预览保存为独立 Page，位于用户选定的 `RSA-02 live reports` Folder，正文末尾含来源链接。
5. 去敏事件记录显示 Turn `run-completed`、报告 Page 保存成功；隔离 schema 在结束时清理。

该真实场景验证的是“证据充分后停止”。证据缺口驱动补搜、冲突观点并列和 Citation 真实性另由确定性策略/数据库/浏览器覆盖；本次不把真实模型的一次运行描述为穷尽所有研究策略分支。

实测研究运行采用隔离验收 Run 配置 `max_total_tokens=32000`、输出预留 `4096`、安全余量 `768`，以容纳被读取页面的实际输入；产品默认预算未因这次验收而修改。之前较小预算运行因长网页而正确触发预算限制，较小的预留配置也曾遇到模型工具参数不完整。最终的真实验收在较大隔离预算下成功。模型供应商、页面长度和输入 token 估算仍会影响可用容量。

## PostgreSQL 竞争与事务验收

新增的 PostgreSQL 并发用例在 [`backend/tests/test_research_save.py`](../../backend/tests/test_research_save.py) 验证：

- 外部来源删除先于报告保存：保存观察 tombstone 并拒绝；报告保存先提交：之后来源删除不改写已保存 Page。
- Folder 移动与报告保存在 Workspace 锁下序列化，Page 留在经验证的目标 Folder 中。
- Folder subtree 回收先后竞争：保存进入树后旧确认失效，必须重新预览；已回收 Folder 不能作为目标。
- 清空回收站的永久删除先取得 Workspace 锁时，竞争保存等待后看到目标已不存在并失败。
- 测试查询 `pg_stat_activity` 的锁等待状态后才释放暂停事务，避免用定时延迟假装竞争。
- 此次定向双数据库运行：**8 passed, 2 skipped**。2 个 skip 是 SQLite 参数化变体，这两类行锁竞争只在 PostgreSQL 分支验证；PostgreSQL 分支均实际执行通过。

相同请求 ID 并发重放只创建一个 Page，失败注入会回滚 Page、Revision、Retrieval 意图及请求绑定。数据库 migration 与 SQLite→PostgreSQL 迁移的真实 PostgreSQL 证据见 `test_sqlite_to_postgres.py` 和全量报告结果。

## 自动化测试结果

| 验证 | 结果 | 环境/说明 |
|---|---:|---|
| Pytest 全量 | **546 passed, 11 skipped** | 隔离 PostgreSQL + 锁定 tokenizer + 真实 Ollama Qwen Embedding。11 项包含 SQLite/PG 不适用的参数分支，以及全量命令默认跳过的两个 opt-in 实时检索测试；这些实时测试随后单独启用执行，结果见下行 |
| 真实 PostgreSQL + Ollama 检索专项 | **4 passed, 1 skipped** | 覆盖真实 Worker 建索引、编辑后降级再恢复、中文语义与关键词来源验证、真实 Ollama 1024 维向量；唯一 skip 是 PostgreSQL 专用参数化用例的 SQLite 分支 |
| 报告保存专项 | **14 passed, 4 skipped** | 全量 Pytest 已含新增来源依赖、并发请求绑定和永久删除重放用例；跳过的是对应数据库不适用分支 |
| Vitest | **61 passed / 18 files** | 前端单元及状态逻辑 |
| Playwright | **40 passed** | 真实 Folio API、隔离测试数据；含联网开关、外部 Citation 删除、报告预览/创建/刷新及既有 KB/Session/Research 回归 |
| TypeScript + Vite build | **通过** | 当前主 bundle 约 2.04 MB，Vite 发出 >500 KB chunk 提示；未引入新依赖 |
| OpenSpec strict | **11 passed, 0 failed** | `openspec validate --all --strict`；包含全部主规格与 RSA-02 活动 Change |

Pytest 全量的 11 个跳过项原因：两项语义检索的 SQLite 参数变体要求 PostgreSQL；Run admission 进程竞争和 Proposal 行锁测试要求 PostgreSQL；四项报告保存 SQLite/PG 专用竞争分支；两项真实检索场景需 `FOLIO_TEST_REAL_RETRIEVAL=1` 显式 opt-in。真实检索 opt-in 已补跑；其一个 SQLite 变体按设计跳过，其余全部通过。真实 Ollama Embedding 本身未跳过。

Playwright 过程中 Vite 有 `flushSync was called from inside a lifecycle method` React 警告，但没有 Console 级测试失败或未处理网络失败；该警告仍作为 UI 技术债记录。完整浏览器 run 的 Playwright 报告和截图由测试目录保存，未把生成产物纳入 Git。

## 人工验收入口

已启动并验证隔离预览：[http://127.0.0.1:5196/](http://127.0.0.1:5196/)，后端 `http://127.0.0.1:8022/`。前端返回 HTTP 200，Workspace API 健康检查返回 `app_mode=workspace`、`database=sqlite`；经 Vite 代理创建隔离 Workspace/Session 并检查 `/runs/availability` 成功，Runtime 可用。数据库位于后端进程的临时目录，重启服务会重置预览资料；不连接生产数据库。进入页面时使用 `.local/rsa02-preview/local-token.txt` 中的本机令牌。手动操作：

1. 新建 Research Session，保持联网开启，提问“OWASP 对 SSRF URL 校验有什么建议？”；确认显示真实搜索/阅读活动和带来源的报告。
2. 展开引用，检查 OWASP 真实 URL 与短引文；先选择“保存报告”，查看预览并选择目标 Folder 确认。刷新后检查新 Page 和文末来源链接。
3. 再次打开报告预览并取消，确认知识树没有新增 Page。
4. 删除一个外部来源，确认对应历史引用显示 unavailable，且不再展示来源正文；已保存的独立报告 Page 保持不变。
5. 关闭联网后发送问题，确认运行状态说明联网已关闭且不发出 Tavily / Exa 请求。

## 已知限制

- Tavily Keyless 与 Exa Hosted MCP 的公开免费策略、限额和可用性可能变化；当前无付费 fallback，也不宣称匿名额度稳定。
- Web Reader 只支持公开 HTTP(S) HTML，不支持 JavaScript 页面、登录墙、PDF 或任意文档。
- 查询敏感信息检测采用有界规则以减少外发内容，不构成绝对 DLP。
- 真实 DeepSeek 闭环仅证明当前环境下一条证据充分的成功流程；不代表所有模型输出或复杂网页都能在默认 Runtime 预算内成功。
- Vite bundle 超过建议体积；React `flushSync` 生命周期告警未在本 Change 中扩展修复。
- Supabase/托管 PostgreSQL 兼容性、生产环境网络策略、匿名搜索长期稳定性及真实业务迁移仍未验证。

## OpenSpec 收口状态

RSA-02 的 **27/27 项任务均有实现或对应验证证据**。用户人工验收已通过并授权 Sync/Archive；最终主规格同步与归档状态见下方“最终收口回归”。

## 最终验收缺陷修复：不可持久化候选的可恢复反馈（2026-12-05）

### 根因与边界

默认 Workspace Research 会先浏览知识树。该工具返回的 Page 身份只用于定位，`SourceLedger` 将其标记为不可持久化或缺少可持久定位符（例如 Block/正文片段）。当模型把这类搜索候选直接传给 `create_evidence_candidate` 时，适配器只拦截外部/临时来源和未知来源；随后 `SourceLedger.evidence_candidate()` 按既有契约抛出 `ValueError`，预期的业务拒绝因此升级成整个 Run 的内部错误。

这与未知 `source_id`、非法定位等内部不变量错误不同：后者仍须失败，不能被包装成可恢复提示。外部来源路径已经把非 Folio 来源反馈为 `ModelRetry`，本修复不改变它；也没有放宽 Evidence 的保留资格、来源授权或 Citation 校验。

### 修复与调用链

在 [tool_adapter.py](../../backend/folio/agent_runtime/tool_adapter.py) 中，正式来源进入 SourceLedger 持久化前先检查 `retainable` 和 `evidence_eligible`。不满足时抛出有明确原因及下一步建议的 `ModelRetry`：模型应改为读取完整页面或使用有准确定位的来源，不要重试同一个 Page-only ID。SourceLedger 继续保留严格拒绝语义。

```python
if not entry.retainable or not entry.evidence_eligible:
    # 搜索命中可能只有 Page 身份、没有可持久化的 Block/片段定位；这是业务拒绝，
    # 应反馈给模型改用精确读取或其他可定位来源。SourceLedger 的 ValueError 仍保留
    # 给未知身份、非法定位等内部不变量，不能用宽泛捕获把它们伪装成可恢复错误。
    raise ModelRetry(
        "This Folio source has no eligible durable locator for Evidence. "
        "Read the full Page or use a locatable source returned by a tool; do not retry this source_id."
    )
```

调用链：默认无 `@` 且关闭联网的 Research Run → 浏览知识树取得 Page-only 来源 → 模型错误尝试创建 Evidence → Tool Adapter 将明确的不可持久化拒绝转换成结构化可恢复工具反馈 → 模型遵循反馈调用 `read_page` → 使用其正式来源身份创建 Evidence/Citation → Run 成功提交。最终 Citation 仍由既有来源身份、Revision 和权限规则验证。

### TDD 与真实模型证据

- 回归测试先红：在 [test_agent_tool_adapter.py](../../backend/tests/test_agent_tool_adapter.py) 增加 `evidence_eligible=False` 的正式来源；修复前得到原始 `ValueError: Source is not eligible for durable Evidence.`，稳定复现 Run 失败。
- 修复后单测：`pytest backend/tests/test_agent_tool_adapter.py -q`：**7 passed, 5 skipped**。新增断言验证模型收到可恢复反馈；现有用例继续验证外部/临时来源拒绝，以及 SourceLedger 对不合格来源仍严格抛错。
- 真实 DeepSeek 浏览器复验：在隔离 SQLite 预览 `http://127.0.0.1:5197/`、后端 `8023`，Research、联网关闭、无 `@` 范围下运行。模型先提交了不可持久化的浏览候选，收到反馈后读取页面、改用真实来源并完成运行。Run `39a6a43a-a285-4d23-ae90-800c13e878bc` 状态为 `succeeded`，`terminal_code=null`；流式 API 两个请求均 HTTP 200；活动记录包含知识树浏览、引用准备及页面读取；最终三条 Citation 均为 `available`，引用正式 Page/Revision，`external_sources=0`。唯一标记 `CANDIDATE_FEEDBACK_RECOVERY_20261205` 在最终回答中找到。无 Console/Page 错误，联网活动为空。去敏原始证据、截图和 Trace 保存在忽略目录 `.local/rsa02-preview/`。

### 最终收口回归（2026-12-05）

| 验证 | 最终结果 | 环境/范围 |
|---|---:|---|
| 后端全量 Pytest | **548 passed, 9 skipped** | SQLite + PostgreSQL 18.7；`vector`、`pg_trgm`；锁定 Qwen tokenizer；真实 Ollama 和 Retrieval Worker 用例已启用 |
| Playwright 全项目 | **40 passed** | 12 个项目逐一串行运行；覆盖 Knowledge、Workspace、Session、Runtime、Research、RSA-02 联网开关与外部 Citation 生命周期 |
| 前端 Vitest | **61 passed / 18 files** | 前端完整单元测试 |
| TypeScript + Vite build | **通过** | Vite 保留既有大 Bundle 提示 |
| OpenSpec strict | **11 passed, 0 failed** | 本轮同步与归档后复验 |

双数据库回归使用 `.local/rtm01-final-test/postgres.dsn` 指向专用测试 PostgreSQL；夹具为每项 PostgreSQL 用例建立独立 schema 并在结束时删除。Qwen tokenizer 文件 SHA-256 与锁定版本一致；Ollama 模型 `qwen3-embedding:0.6b-q8_0` 的实际 digest 为 `ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`。这些设置消除了此前未配置 `FOLIO_TEST_POSTGRES_URL`、tokenizer 和 Ollama opt-in 导致的大部分跳过。

最终 9 个 skip 均为预期数据库分支：7 项是 SQLite 参数化变体（SQLite 不提供 PostgreSQL 专属向量或行锁竞争语义；对应 PostgreSQL 测试执行），另 2 项是 SQLite 下不支持的语义 Retrieval。没有 PostgreSQL、锁定 tokenizer 或真实 Ollama 测试因环境变量缺失而跳过。逐项原因由 `pytest -rs` 输出保留在本轮验收记录中。

针对此前 **350 passed, 207 skipped** 的基线，已在移除外部测试环境变量后重新运行 `pytest -rs` 核对：跳过来自未设置 `FOLIO_TEST_POSTGRES_URL` 的 PostgreSQL 用例、未设置 `FOLIO_RETRIEVAL_TOKENIZER_JSON` 的锁定 tokenizer/Retrieval 场景、未开启 `FOLIO_TEST_REAL_OLLAMA` 与 `FOLIO_TEST_REAL_RETRIEVAL` 的真实服务 opt-in，以及 SQLite 不支持的 PostgreSQL 专属能力。恢复隔离 PostgreSQL DSN、校验通过的 tokenizer 文件并启用 Ollama/Retrieval opt-in 后，上述环境缺口全部补跑；只剩前述 9 个 SQLite 适用性分支。

完整 Playwright 配置同时启动所有 12 组前后端时有一个 Windows 服务进程异常退出（退出码 `3221226505`），测试尚未开始。没有把它记作测试结果；随后按同一配置和断言逐项目串行运行，**12/12 项目、40/40 测试通过**。日志与 Playwright artifacts 位于忽略目录 `.local/rsa02-preview/full-playwright-results/`。测试期间只暂停了本地隔离预览 `5197/8023` 以释放端口，测试后已恢复；原 `5196/8022` 预览未中断。浏览器日志仍有既有 React `flushSync` 警告，但没有对应测试失败，本轮不扩大为 UI 技术债修复。

本轮真实 DeepSeek Run 使用隔离 SQLite，证明缺陷修复下模型能从不可持久化候选错误中恢复并生成有效 Citation；它不是 PostgreSQL 测试。PostgreSQL/Ollama/Worker 能力由上述真实双数据库与 Ollama 集成测试验证，外部 Citation 生命周期由真实 API Playwright 项目验证。两个隔离预览 `5196/8022`、`5197/8023` 均已恢复并运行。
