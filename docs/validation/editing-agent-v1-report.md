# Editing Agent V1 最终验收记录

日期：2026-12-07。本文记录本轮实际执行结果；自动化、真实基础设施、真实 Provider 与人工验收分别标注。未 Sync、未 Archive、未 Push、未 Merge。

## 结果概览

Editing Agent 的富内容生成、冻结资料阅读、研究工具、可审核候选、显式创建与 Revision 引用链已接入现有 Runtime。此前已通过真实 Chromium 浏览器从 Folio 工作台启动 DeepSeek 复杂文档 Run：可见计划、研究进度和工具活动，Run 实际调用分章节构建并生成两章技术文档；预览候选包含 LaTeX、Mermaid、表格、代码与 Citation。用户确认后，创建接口返回 201；刷新、展开目标文件夹并打开页面后，前端重新渲染全部格式，两个 Citation 分别解析为内部和外部来源。隔离 PostgreSQL 首次恢复时的一次提交连接超时也保留在运行记录中；数据库探针恢复后，后续真实浏览器 Run 成功。

本次完成的是 INTEGRATION-2 的真实浏览器复杂文档旅程。Proposal 接受/拒绝、草稿取消与创建幂等重放仍分别由已有真实 API/浏览器用例及后端事务测试覆盖；不把这些测试描述成真实模型生成。人工验收和 OpenSpec Sync/Archive 仍待用户授权。

## 归档前体验打磨（2026-12-07）

- Editing 计划现在以折叠的章节清单呈现；默认显示目标、章节数、交付形式和 Run 状态，内部维度 ID 不暴露为主要内容。研究活动同样折叠并限高，Agent 消息区保留独立滚动空间。
- 计划、研究活动、工具活动和持久 Run 状态统一显示本地化状态；成功、失败、取消及连接中断都会结束“执行中”状态。Vitest 覆盖终态映射和失败路径。
- `refresh-verification.json` 的 Run ID 与成功记录 `run-record.json` 一致（`573240ea-3bb9-4734-8408-cbd4573cd6f6`），旧失败 Run ID 仍只留在成功记录中的历史故障说明。
- 新增一轮真实自然语言浏览器验收尝试，使用隔离 PostgreSQL、真实 DeepSeek 和普通用户中文指令，不包含内部工具名、JSON Schema、来源 ID 或 Block 数量。自动规划显示了三节用户可读计划；该计划 Run 随后触发 Runtime 12 次模型请求硬上限（`UsageLimitExceeded`），没有完成章节生成。缩短为直接文档请求后，浏览器流以 `disconnected` 结束，也未形成候选。因此本轮不能把这次自然语言生成标记为通过。保留的脱敏失败记录和计划截图在忽略目录 `.local/editing-agent-v1-live/natural-language-browser/` 及 `.local/editing-agent-v1-live/natural-language-direct-browser/`；未放宽 Runtime 预算或调整断言。
- 定向前端验证：`research-review.test.tsx` 与 `agent-stream.test.ts` 共 **16 passed**；TypeScript 检查及 Vite Production Build 通过。Build 仍报告主 JS chunk 约 2.96 MB 的既有警告。

## 架构与调用链

```mermaid
flowchart LR
  UI[React 工作台\nBlockNote + Agent 面板]
  API[FastAPI Session / Run API]
  RUN[Run Manager\n准入、预算、Fence、取消]
  CTX[Context Engineering\n冻结输入 + SourceLedger]
  CORE[Pydantic AI Core\n模型与工具循环]
  GW[Tool Gateway\n授权与来源校验]
  SRC[Retrieval / Knowledge / Web Read]
  EDIT[Editing Operations / Section Build]
  DOC[Staged Page Draft]
  PRP[Proposal]
  KNOW[Knowledge Revision]
  CIT[Document Citation]
  PG[(隔离 PostgreSQL)]

  UI --> API --> RUN --> CTX --> CORE --> GW
  GW --> SRC
  CORE --> EDIT --> DOC
  UI -->|用户确认| API --> DOC --> KNOW
  EDIT --> PRP -->|用户接受| KNOW
  KNOW --> CIT --> PG
  SRC --> PG
```

Run 从 Session/Workspace API 进入 Run Manager；服务端冻结输入与可编辑目标，Core 负责模型和工具循环。只读资料工具经 Gateway 当前授权；Editing 工具仅产生内存候选或有时限草稿。Proposal 接受和新 Page 创建是用户明确操作，才调用 Knowledge 写入服务并持久化 Citation/索引意图。实现地图见 [架构概览](../architecture/overview.md)。

值得关注的业务实现：

- [editing_operations.py](../../backend/folio/agent_runtime/editing_operations.py)：按被冻结的 Page/Revision、Block 路径、Unicode code point 范围、Hash 与原文前置条件应用有界操作，正式正文不在生成时变更。
- [editing_build.py](../../backend/folio/agent_runtime/editing_build.py)：将计划章节聚合成一个完整候选并在全篇层面验证；本轮真实浏览器 Run 已验证分章节工具调用、整篇组装和新页面候选。
- [tool_adapter.py](../../backend/folio/agent_runtime/tool_adapter.py)：把授权后的读取、选区操作和候选创建接入 Core 工具，不让模型直接写数据库。
- [document_citation_service.py](../../backend/folio/document_citation_service.py)：Citation 锚点随目标 Revision 持久化；解析时重验来源有效性与权限。

## 验收数据

### 自动化与真实基础设施

| 检查 | 结果 |
| --- | --- |
| 后端完整 Pytest，隔离 SQLite + PostgreSQL，锁定 Qwen tokenizer、真实 Ollama 与 Retrieval 集成启用 | **656 passed, 11 skipped**，447.43s |
| Vitest | **81 passed**，22 个测试文件 |
| Playwright 全部 12 个配置项目 | **40 passed**，按项目串行执行；端口固定的 RSA-02 evidence 测试在原端口单独重跑后通过 |
| Playwright Agent Runtime 真实 API + 确定性 TestModel | **1 passed** |
| Playwright 富内容编辑/Revision 回读 | Mermaid 标签缺陷修复后 **1 passed** |
| Playwright EVD/PRP 新版页面 + 真实隔离 API | V2 Session Fixture 迁移后 **1 passed**；包含草稿阻止 Editing Run 与 Proposal 接受 |
| Playwright Runtime 失败与刷新恢复 | 新版状态/历史断言迁移后 **1 passed** |
| Playwright + 真实 DeepSeek：计划、研究、分章节候选、确认创建、刷新回读 | **1 次成功真实 Run**；后续 UI 刷新验证通过，Run `573240ea-3bb9-4734-8408-cbd4573cd6f6` |
| TypeScript / Vite production build | 通过 |
| OpenSpec strict | 报告更新后最终重跑通过，12/12 |

此前全量 Pytest 为 **656 passed、11 skipped**。其中 9 项是 SQLite 参数分支上的 PostgreSQL 专属语义/行锁场景；另 2 项是默认全量命令中的语义 Retrieval SQLite 分支。真实 PostgreSQL 和 Retrieval/Ollama 对应专项另行执行：Worker 专项 **6 passed、2 skipped**，跳过项仅为 SQLite 分支。另有 1 条 Pydantic `UnsupportedFieldAttributeWarning`，与本次改动无关，未影响测试。

上一次完整 Playwright 回归为 **40 passed**；富内容、EVD/PRP 和 `agent-runtime-closed-loop` 三个独立专项各 **1 passed**。本轮没有产品代码变更，因此没有重跑完整套件；新增的是下述真实 DeepSeek 浏览器旅程及刷新回读。早前冷 Vite `load` 等待导致的空白页问题只属于旧测试配置，已通过配置修正关闭，不再作为当前未解决问题。

全量 Retrieval/Ollama 专项在正确本地 Qwen tokenizer 上为 **36 passed、2 skipped**。两项跳过是语义工具的 SQLite 分支（功能只在 PostgreSQL 可用），其 PostgreSQL 分支通过。此前误用 DeepSeek tokenizer 的一次尝试出现 `tokenizer_digest_mismatch`，未计入通过结果；没有放宽哈希校验。

### DeepSeek + PostgreSQL + Ollama 一次真实闭环

运行记录在忽略目录 `.local/editing-agent-v1-live/live-editing-results.json`；数据库使用一次性随机 schema，结束后删除该 schema，不触碰业务数据库或卷。记录只保留结构化结果，不保留凭证或整段模型正文。它是通过真实 Runtime API 驱动的真实 Provider 验收，不是浏览器截图验收。

- DeepSeek `deepseek-flash` 的真实请求返回 HTTP 200 并发出 `run-completed`。
- 工具顺序涵盖 `search_keywords`、`browse_knowledge_tree`、`read_page`、`web_search`、`web_read`、研究评估/结束和 `create_page_draft_candidate`；没有工具验证错误。
- 隔离 Ollama Worker 完成索引（`succeeded`）。
- 创建文档包含 `heading`、`paragraph`、`mathBlock`、`folioMermaid`、`table`、`codeBlock`。
- 真实 `folioCitation` 锚点随用户确认创建新 Page 持久化；页面属于指定 Folder，API 刷新式回读成功；Citation 回读解析到 internal 与 external 两类来源。
- 此次从零生成未触发 `add_editing_document_section`；本轮另行运行并通过了真实多章节模型验收（见下文）。

### 后续真实 DeepSeek 编辑场景

另用独立随机 PostgreSQL schema 和真实 Runtime API 对已有文档执行了三种任务，运行结果只保存非敏感结构化元数据于忽略目录 `.local/editing-agent-v1-live/`：

- **选区编辑通过**：模型调用冻结选区工具产生待审 Proposal；接受前正式正文未变，显式接受后写入新 Revision。
- **光标续写通过**：模型使用 `insert_blocks` 形成待审候选；接受前正文未变，接受后产生新 Revision。
- **整页改写通过**：模型读取冻结目标并生成完整候选；真实 API 接受后只新增一个 Revision，正文更新。
- 三个场景使用了真实 DeepSeek；数据库和页面仍是隔离合成数据。Proposal 拒绝、过期版本冲突与长期 Citation 生命周期由确定性真实 API/Playwright 用例覆盖，未冒充真实模型闭环。

### 复杂文档预算耗尽：根因与修复

初始真实 DeepSeek Run 在调用章节工具前耗尽模型请求预算。Research 评估工具对模型提交的无效状态、来源身份或维度不一致返回了可重试反馈，但错误评估没有独立次数上限；每轮纠错继续消耗同一个 Run 的请求预算，挤掉章节生成与最终审查。后续一次真实章节调用还表明，模型会同时提交兼容字段 `source_id` 和 `source_ids`，旧适配器将其判为冲突，导致不必要的工具重试。

修复沿用单个 Pydantic AI Core Run 和已有硬预算，没有提高全局请求数上限：

- Research assessment 最多拒绝两次；之后以 `exploration_budget` 进入 partial synthesis。
- 计划式 Editing 根据必需章节数预留章节生成、候选组装、最终审查和有限修正的请求空间；探索阶段仍受原全局请求、Token、时间和取消限制。
- 合成阶段按当前状态限制工具选择：只生成当前章节，章节齐备后才允许整篇组装；候选已暂存后，过期章节写入安全返回，不继续重试。
- `source_id` 被规范化并合并到 `source_ids`，来源身份仍由 SourceLedger 校验；没有放宽 Citation 或权限契约。

核心实现位于 [research_strategy.py](../../backend/folio/agent_runtime/research_strategy.py)、[research_tools.py](../../backend/folio/agent_runtime/research_tools.py)、[tool_adapter.py](../../backend/folio/agent_runtime/tool_adapter.py)、[request_budget.py](../../backend/folio/agent_runtime/request_budget.py) 和 [runtime_service.py](../../backend/folio/agent_runtime/runtime_service.py)。

### 真实 DeepSeek 分章节及停止验收

运行证据在忽略目录 `.local/editing-agent-v1-live/live-sections-results.json`，使用真实 `deepseek-flash`、隔离 PostgreSQL 和真实 Retrieval/Ollama 来源：

- 资料充分路径：主 Run 9 次 Provider 请求，真实调用 `add_editing_document_section` 两次，随后整篇组装和创建 Page 草稿。正文包含数学公式、Mermaid、表格、代码块、段落与 Citation；两个 Revision Citation 锚点均可解析。创建 API 返回 201，刷新式回读返回 200，目标 Folder 正确。
- 资料不足路径：联网关闭，4 次 Provider 请求后以 `run-completed` 部分结果安全停止，未创建草稿、未生成伪 Citation。
- 计划生成另用 1 次 Provider 请求。锁定 tokenizer 的完整输入估算峰值为 10,079/30,000 tokens；输出预留 6,144，安全余量 512。DeepSeek 未返回实际输入/输出 Token，因此不能给出供应商计费 Token 数。

本轮另完成浏览器直接驱动 DeepSeek 的旅程，证据在忽略目录 `.local/editing-agent-v1-live/integration2-real-browser/`：计划/完成状态见 `03-complete-candidate-review.png`，研究及工具进度见 `02-research-and-build-progress.png`，保存刷新后的页面见 `04-saved-document-after-refresh.png`；真实浏览器 Trace 为 `trace-real-run-redacted.zip` 与 `trace-refresh-redacted.zip`，运行记录为 `run-record.json`。生成候选在创建前由页面 DOM 实测：KaTeX 1、Mermaid 1、表格 1、代码 3、Citation 2；确认创建返回 HTTP 201。刷新后重新打开目标 Page 的 DOM 实测同样为 1/1/1/3/2，Citation Resolver 确认 `internal` 与 `external` 两类来源均可用。刷新定位首次未展开目标文件夹，修正验收步骤后页面显示正常；这不是保存故障。

### 本轮真实浏览器截图

![真实 DeepSeek 生成页面：刷新后正文、公式、代码、表格、Mermaid 与 Citation](../../.local/editing-agent-v1-live/integration2-real-browser/04-saved-document-after-refresh.png)

![真实 DeepSeek Run：研究进度与工具活动](../../.local/editing-agent-v1-live/integration2-real-browser/02-research-and-build-progress.png)

候选预览在确认创建前通过浏览器 DOM 断言检查；截图在确认后展示保存页面。需要查看完整交互过程时，使用上述经本地令牌扫描的 Trace 文件。

测试新增了 Mermaid 节点文字断言，发现旧配置在禁止 `foreignObject` 后只保留节点外框、不显示 Read/Review 标签。现已在 Mermaid 根配置和 Flowchart 配置都关闭 HTML 标签，并复跑专项 Playwright：1 passed。BlockNote 运行期间仍输出 `flushSync was called from inside a lifecycle method` 和缺少 `interactive-widget=resizes-content` 的 viewport 警告；它们没有导致测试失败，但 Console 尚非干净。

## 人工验收与本轮边界

本轮仍等待用户对 Editing Agent V1 做最终人工验收。已有真实浏览器旅程以隔离 Workspace、PostgreSQL 测试 Schema 和 DeepSeek 完成复杂文档创建、刷新及 Citation 回读；本轮新增自然语言尝试未通过，需在收口该真实模型请求预算/流中断问题后重新验收。此前的全量回归数字沿用 2026-12-06 已保存的测试日志，本轮只运行了本次改动相关的前端定向测试和构建，没有重跑全量套件。

用户可从本报告截图查看生成结果，也可在本机隔离验收 Workspace 中打开标题为“PostgreSQL 版本与检索索引一致性”的 Page。独立预览端口已停止作为验收入口，不在本报告中提供过期 URL。

### 已知限制

- 真实 DeepSeek 已覆盖从零生成、分章节构建、资料充分/不足停止、选区修改、光标续写、整页改写及提案接受；本轮另完成真实模型从浏览器计划到创建、刷新回读的旅程。完整拒绝/冲突矩阵、长期来源生命周期仍由确定性 API/浏览器测试覆盖，而非真实模型端到端。
- 浏览器主套件使用本地真实 FastAPI、真实数据库 API 和隔离测试数据，但 Agent 模型为确定性 TestModel。真实 Provider 运行单独通过 Runtime API 执行。
- 运行期间没有真实用户数据；隔离预览数据库服务和 Ollama 保持运行，原有卷未删除。
- Build 仍提示主 JS chunk 较大（约 2.96 MB）；拆包不属于本轮范围。
- 本轮不执行 Sync/Archive/Push/Merge；归档授权仍待用户确认。

## 2026-12-07 最新补充：Markdown 生成协议优化

本节为本次 Markdown 协议切片的最新实现和验证记录，覆盖前文中“自然语言尝试未通过”“本轮未重跑全量套件”等较早状态描述。旧记录保留作历史背景，不代表当前协议实现的验收结果。

### 实现与调用链

```mermaid
flowchart LR
  M[DeepSeek / Core 生成 Markdown 与 Citation manifest] --> T[Tool Adapter 校验可见标记、SourceLedger 身份及精确摘录]
  T --> C[document_markdown.py / Mistune AST]
  C --> B[服务端生成 BlockNote blocks 与 Citation UUID]
  B --> S[章节暂存 / 候选预览]
  S -->|用户确认| K[现有 Knowledge 写入、Revision CAS 与 Citation 事务]
```

新增 [document_markdown.py](../../backend/folio/agent_runtime/document_markdown.py)，固定使用 `mistune==3.4.0`（BSD-3-Clause）。转换器只消费 Markdown AST，不渲染 HTML；不支持的构造、原始 HTML、危险链接、超限文档和错误 Citation 均拒绝，不尝试静默猜测。Markdown 是模型生成协议，BlockNote JSON 仍是数据库规范格式。转换器仅用于新候选生成，不会扫描或隐式转换既有 Revision。

工具协议变化：

| 场景 | 原模型输入 | 现在的模型输入 |
| --- | --- | --- |
| 分章节构建 | BlockNote block JSON、Block ID、Citation 持久 ID、来源映射等 | 当前冻结计划对应的 Markdown 章节、可选标题、Citation manifest |
| 新 Page / 全文候选 | 完整 BlockNote blocks、来源 ID、Citation UUID/映射 | 标题（新 Page）、Markdown 正文、Citation manifest；Proposal 保留 rationale |
| 局部编辑 | 既有受限操作 Schema | 不变，仍由服务端按冻结编辑范围应用 |

模型只提供可见标记（例如 `[[cite:source-a]]`）及 manifest 中的来源身份/精确网页摘录。服务端要求正文标记与 manifest 一一匹配，再从当前 Run SourceLedger 校验来源、可保留性及外部摘录；持久 Citation 身份和 Block ID 都由服务端生成。失败时不写入半个章节或候选。现有 Proposal、Revision CAS、Knowledge 写入事务及权限校验保持原路径。

核心安全边界见 [tool_adapter.py](../../backend/folio/agent_runtime/tool_adapter.py) 的 `_prepare_model_markdown`、`stage_markdown_section`、`stage_markdown_page_draft` 和 `stage_markdown_page_proposal`；AST 到 BlockNote 的确定性映射在 `markdown_to_blocknote`。前端夹具位于 `fixtures/editing-generation-rich.md`，并由 `rich-content-schema.test.ts`、`rich-markdown.test.tsx` 检查转换后节点契约。

### 真实自然语言对照

在相同隔离 PostgreSQL、真实 DeepSeek Provider、真实浏览器流程和相同自然语言复杂任务下：

| 指标 | 旧 BlockNote 协议失败 Run | 新 Markdown 协议相同复杂任务 | 新 Markdown 协议不同主题 |
| --- | ---: | ---: | ---: |
| Provider 请求数 | 18 | 14 | 13 |
| Provider 输入 Token | 102,882 | 89,760 | 52,592 |
| Provider 输出 Token | 8,511 | 10,426 | 7,352 |
| 章节工具尝试 / 成功暂存 | 11 / 3 | 4 / 3 | 3 / 3 |
| 章节有效产出率 | 27.3% | 75.0% | 100% |
| 章节纠错/拒绝 | 4 次结构拒绝及额外无产出调用 | 1 次工具重试、0 次拒绝 | 0 次重试、0 次拒绝 |
| 完成结果 | 在候选前失败 | 完成并创建 | 完成并创建 |

相同任务请求数减少 22.2%，输入 Token 减少 12.8%；输出 Token 增加 22.5%，因为模型这次成功产出了完整章节内容。不同主题任务也完成，说明结果并非只对单个提示词有效。样本只有各一次，不能据此声称稳定的总体性能提升或统计显著性。

相同任务真实浏览器 Run `30f1b719-8d5a-43b8-acc0-260e42662490`：14 个 DeepSeek 请求；产生 64 个顶层 Block、15 个标题、4 个表格、1 个代码块、1 个数学块、34 处 Citation 标记；13 个唯一 Citation 均通过 Resolver（HTTP 200），覆盖内部及外部来源。用户确认创建返回 HTTP 201；刷新后页面读取成功；浏览器记录 0 Console error、0 失败请求。不同主题 Run `096bccb0-2717-4750-b5c4-54ebb9818c7c`：3/3 章节暂存、10 个标题、1 个表格、28 处 Citation、10 个唯一引用均解析 HTTP 200；确认创建 HTTP 201，刷新回读成功，同样无 Console error 或失败请求。

真实运行记录、截图和 Trace 位于忽略目录，不纳入 Git：

- 同一复杂任务：`.local/editing-agent-v1-live/markdown-protocol-acceptance-v1/same-complex-task-v3/`
- 不同主题：`.local/editing-agent-v1-live/markdown-protocol-acceptance-v1/different-topic-v2/`
- 改造前失败 Run 诊断：`.local/editing-agent-v1-live/editing-diagnostics-real-run.jsonl`，失败摘要 `.local/editing-agent-v1-live/natural-language-complex-document-diagnostic-v44/last-failure.json`

截图包括计划/研究、候选预览、确认后刷新、Citation 来源对话框和内部 Citation 定位。生成的 BlockNote 候选涵盖标题、表格、代码、数学公式及 Citation；不同主题还验证引用、列表、引用块和表格。Mermaid 节点标签缺陷的前端回归测试也通过。真实浏览器运行记录中的正文不会写入追踪说明，受控本机 Trace 和图片仍留在 `.local`。

### 回归结果

- Pytest 全量（隔离 SQLite + PostgreSQL）：**709 passed, 34 skipped**，338.08 秒。运行日志：`.local/editing-agent-v1-live/pytest-postgres-full-corrected.log`。该数字来自修正连接地址后的本轮完整测试；此前使用过期 `18788` 地址的卡住尝试已中止，不计入结果。
- Retrieval / Ollama / 锁定 tokenizer / Worker 定向真实集成：**36 passed, 2 skipped**。两项仅为 SQLite 参数分支，因为语义 Retrieval 需要 PostgreSQL；对应 PostgreSQL 分支通过。
- Vitest：**87 passed**，22 个测试文件。
- Playwright：12 个配置项目 **40 passed**，另一个 Runtime failure 配置 **1 passed**；修正后失败用例各自隔离复跑通过。测试更新保留业务断言，主要对齐新版中文运行状态、可展开研究活动区域和动态 API 端口。RSA-02 Web Evidence 用例允许多次有效搜索，但仍核验实际来源读取、Citation 解析及删除后的不可用状态。
- TypeScript + Vite production build：通过；Vite 仍提示约 2.96 MB 主 JS chunk 的拆包建议。
- `openspec validate --all --strict`：最终重跑 **12/12 通过**。
- `git diff --check`：通过；仅有 Git 在 Windows 换行格式方面的 LF/CRLF 提示。

全量测试的 34 个跳过项不是单一原因：21 项要求显式配置锁定 tokenizer（Retrieval API 10、Chunker 8、Agent Retrieval 2、Worker 心跳 1）；5 项真实 Ollama / Retrieval Worker 用例默认 opt-in，未在该全量命令启用；其余 8 项是 SQLite 上无法验证 PostgreSQL 锁或语义检索的分支（Agent Retrieval 1、Run Admission 1、Proposal 2、Research Save 4）。真实 PostgreSQL + 锁定 tokenizer + Ollama 的定向集成另行运行，结果为 36 passed、2 skipped；两项跳过仅为 SQLite 的语义 Retrieval 分支。没有使用 SQLite 或 TestModel 冒充真实 DeepSeek/数据库验收。

### 限制与交付状态

转换器提供的是明确、受限的 Folio Markdown 子集，不是任意 CommonMark/GFM 内容的无损往返实现。当前不支持的语法会安全拒绝；若未来扩大模型生成内容类型，需同时扩展共享格式夹具及前后端测试。真实模型对照样本量较小，只能证明本次两个真实任务的行为和结果。外部 Provider 没有返回可用的供应商 Token 用量时，诊断依赖其成功响应中实际提供的 token 计数；目前两次新 Run 均有真实输入/输出 Token 数。

本次 OpenSpec Change 仍未 Sync/Archive。无 Push/Merge。提交只包含本协议切片、对应测试、规格与本报告；用户修改的 `AGENTS.md`、`.vite/`、`frontend/.local-evidence-proposal-results/` 及 `frontend/pnpm-lock.yaml` 保持未暂存。
