# FINAL-03.2D Research 执行可靠性诊断

日期：2026-12-10。结论：两个确定性缺陷与维度提示已修复；六项任务尚未稳定通过，完整 24 项评测未运行。数据、题目、权限、来源校验和 24,000 输入预算保持原样。

## 修复与证据

1. **Research Citation 预校验遗漏子类**：`CoreRun` 原本使用类型相等判断，`ResearchAnswer` 继承自 `StructuredAnswer`，因此无效 Citation 会直接进入提交并导致事务失败。`daab065` 将其改为子类检查。使用真实 Pydantic AI Core 和确定性 FunctionModel 的测试先失败、修复后通过；服务端最终引用校验仍保留。
2. **合成阶段输出耗尽**：03.2C 的 R02 在 synthesis 请求用满 4,096 输出 tokens，锁定 Core 的 `OutputTokenLimitExceeded` 分支对应没有可执行输出；R08 同样达到输出上限并发生截断的工具调用。Research 路径没有使用已有的阶段推理设置。`fb13820` 只对 DeepSeek Research 的 synthesis 显式设定 `openai_reasoning_effort=none`，输出上限仍为 4,096、完整请求上限仍为 24,000；真实效果因模型输出而异。
3. **内部来源被误填外部摘录**：合成数据日志记录模型对 formal 来源填写 `external_quotes`，导致 `quote_identity_mismatch`。`05c693f` 针对此固定错误提供可操作、无资料内容的重试反馈，不改变来源身份和摘录验证。
4. **跨维度来源混用**：真实 R08 仍多次将未检索维度标为 covered，或使用其他维度的 source ID；严格校验拒绝并耗尽有限重试。`0ea605b` 在 synthesis 提供按维度分组的、最多每维 8 个可信来源 ID，缺少来源时要求 partial 和 gap；没有移除维度来源检查。真实复验仍失败，需要继续研究，不能声称该问题已解决。

`70a2e60`、`23ddd3c` 增加 03.2C 一致性场景：真实 Core 工具调用在历史结果省略后仍配对，可重新读取同一 Page/Revision；来源和授权仍由 Ledger 和服务校验。`openspec validate --all --strict`：15 passed。03.2C 的自动绑定来源在运行中动态撤权并发场景没有单独验证，见 03.2C 报告。

## 真实模型复验与质量核查

所有结果在隔离 PostgreSQL、Ollama、真实 DeepSeek 上完成，未使用 TestModel 替代。结果按独立目录保留，路径以 `.local/final03/` 为根：

| 顺序 / 目录 | R02 | R06 | R08 | 说明 |
|---|---|---|---|---|
| `diag03d-fixed-bafdb96d518445d99ed29c467a58ab06` | 失败，输出校正耗尽 | 完成，9 请求 | 失败，输出校正耗尽 | 引用预校验与 synthesis 推理设置后 |
| `diag03d-feedback-f134c1ccbd08475d835f348a9b14934a` | 完成，7 请求 | 失败，9 请求 | 失败，8 请求 | 增强内部/外部摘录反馈后 |
| `diag03d-validation-22a34abe84484cafa108f983ea978c9e` | 未运行 | 完成，7 请求 | 失败，9 请求 | 保留失败尝试 |
| `diag03d-r08-guidance-69084765b194495fb10289cdb7fa9d5a` | 未运行 | 未运行 | 失败，10 请求 | 维度来源提示后，仍出现跨维度来源及未检索维度的 unsupported 校验错误 |

`diag03d-regression-6d2bc61a350a44d7b829f9a9c30c4aee`：R01 完成（8 请求）、E01 完成（6 请求）、C01 达到工具调用限制失败（11 个模型请求、19 个已开始工具调用）。之前 03.2C 的 C01 完成，说明至少存在运行结果波动；未扩大工具上限。

- R02：该次成功回答的表格数字 3/45 与 8/20 与 `p-options` 一致；Citation 的 Page、Revision 和表格单元格与源记录匹配。但“并发数 × 超时”被解释为算力占用缺少依据，不能评价为完全通过。
- R06：一次成功回答的 Citation 指向预期 `p-agent` 的冻结 Revision，Evidence 包含 `a-resume-body` 及运行回执相关片段，核心恢复结论有来源支持。另一次成功报告将同一页面的不同 source ID 差异描述为“资料冲突”，不能当作真实观点冲突；整体质量未稳定通过。
- E01：候选指向预期 Page 和 Revision，资料检查正文被简化，Proposal 状态为 pending，没有应用到知识库。原代码块末尾换行在候选中被移除，应记录为格式细节差异。
- R01：回归成功并返回三条 Citation 与缺口说明；尚未完成逐条结论支持度核查。C01 失败没有可验收的整理产物。

## 自动化验证

- 修复后的 `test_research_strategy.py`、`test_agent_final_output.py`、`test_agent_request_budget.py`：90 passed。
- 配置隔离 PostgreSQL 后，结合 Proposal API/领域测试：99 passed、2 skipped。两项跳过是 SQLite 参数下不具备 PostgreSQL 行锁语义；相应 PostgreSQL 参数已执行。
- 工具和来源的代表性测试使用确定性模型，不计为真实模型任务成功。
- `openspec validate --all --strict`：15 passed、0 failed。未执行全仓回归与全部 24 项质量评测。

## 剩余工作

R08 反复不能正确形成逐维度评估；需要检查模型是否实际遵循动态来源索引及对应输出 Schema，而不是增加重试或放宽来源约束。C01 工具调用预算耗尽与资料质量判断需独立分析。R02 的无依据算力推断与 R06 的伪冲突是内容质量风险，应通过独立来源和事实评分处理，不应将 Run 终态视为验收。所有模型调用预算文件只表示压力预留，不是实际账单。

## 2026-12-10 后续复验

`6033091` 明确告知模型：无法验证的维度评估可以省略，由服务端自动记录缺口；没有改变来源校验或预算。真实 R08（`.local/final03/diag03e-r08-7069e5cfea57498299df03c4742c1700/`）以 7 次模型请求正常结束，报告明确写有来源绑定缺口，但没有任何 Citation，不能通过资料关系与引用质量验收；此前多次失败仍保留。下一步需在不放宽引用真实性的前提下分析为什么已经读取的资料未形成可用的维度证据。

只读 Retrieval 开发集探索：在隔离 PostgreSQL 中按 Page 聚合 `word_similarity(query, chunk.body)`，不设相关性阈值且不改产品代码，16 道有答案开发题的 Page Recall@5 为 0.875；此前完整关键词路径为 0.0625。该探针不是完整 Retrieval API、没有测来源、授权负例、无答案误召回或延迟，不能作为可上线参数；冻结开发集中无无答案题，留出集不得用于调参。

## 引用锚点与真实模型失败（后续）

R08 曾正常完成但五条引用均定位在消息开头，正文则使用了不关联真实 Citation 身份的编号；运行结束不等于引用质量通过。`715fc7a` 要求研究回答携带临时标记，服务端计算 Unicode 码点位置，并保留来源与授权校验。隔离真实模型复验 `diag03f-123380d4af634158907cca93383d41fc` 的 R08 和 `diag03g-bde55ce21e204b0f9056a24ed57ce147` 的 R06、R08 全部失败，未计为质量通过。

合成环境脱敏结构记录显示：R06 两次输出 6 条 Citation 但正文没有对应标记；R08 多次在正文重复使用同一标记（例如 35 个位置对应 4 个来源清单项）。因此后续修订允许同一来源清单标签对应多个正文位置，由服务端为每个位置分配独立锚点；仍拒绝无对应来源、代码内标记、无标记的清单项和超过数量限制的输出。修订后的真实结果另行记录，不能用此前结果推测成功。

评测预算以所有 FINAL-03 隔离运行的压力预留总和执行上限，而非每个新目录重置上限。`920a0f1` 为评测脚本增加累计核验；压力预留并非供应商账单。评测必须串行执行，该检查不提供多进程并发预算锁。

### 检索探索的精确率代价

另设 8 道仅供开发诊断的无答案题，不使用冻结留出集调参。只读 SQL 的 `word_similarity` 按 Page 排序时，16 道有答案开发题 Recall@5 为 0.875；阈值为 0.10 或 0.15 时，8 道无答案题仍有 3 道返回候选；阈值 0.20 时有答案 Recall@5 降至 0.7188，仍有 3/8 无答案题返回候选。候选非空不是最终误答率。这是小样本、非完整 API 的探索，不具备替换生产查询的证据；实际权限过滤、索引性能、完整排序与独立语料仍需验证。

当前检索对授权范围内任何未就绪索引执行整体字面降级，是已确认的严格一致性契约；不能为了避免单页失败影响混合检索而悄悄排除该页、拼接不完整索引结果或返回旧版本。需要先区分索引失败恢复能力与改变覆盖完整性语义，两者不能混为一次排序优化。

### Retrieval API 开发集对照

`eval/final03/api_keyword_experiment.py` 仅在隔离进程中替换排序函数，调用真实 FastAPI 与 RunToolGateway，使用 PostgreSQL、已就绪索引和 Ollama；正式生产代码与 RRF 配置未修改。16 道冻结有答案开发题和另外 8 道开发用无答案题，对原方案与 `word_similarity >= 0.15` 试验方案分别执行关键词和混合路径，共 96 次，所有请求覆盖完整且未降级。原始 API 响应和来源记录：`.local/final03/keyword-api-dev-8347526c9a984de899bf5d43cd03a7c7.json`。

| 路径 | Page Recall@5 | Block Recall@5 | MRR@5 | Page Recall@10 | nDCG@10 | 无答案候选 | P50 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 原关键词 | 0.0625 | 0.0625 | 0.0625 | 0.0625 | 0.0625 | 0/8 | 124 ms |
| 试验关键词 | 0.875 | 0.875 | 0.7656 | 0.875 | 0.7972 | 3/8 | 157 ms |
| 原混合 | 1.0 | 0.9375 | 1.0 | 1.0 | 1.0 | 8/8 | 384 ms |
| 试验混合 | 1.0 | 1.0 | 0.8906 | 1.0 | 0.9133 | 8/8 | 481 ms |

两方案的跨 Workspace、伪造 Page、空范围负例均分别返回 404、404、200 空；脚本还检查返回来源的 Page、Revision 和码点范围一致。此试验复用产品来源解析，但试验排序按页面重排、以所选 Chunk 的精确片段再次解析来源，并不是生产 SQL 的完整实现；延迟包括额外试验查询，不能直接视作上线性能。该方案提升关键词召回，却增加无答案候选并降低混合排序 MRR，因此不推广为生产参数。候选非空也不能单独证明最终答案错误。未使用留出题调参。

### 动态来源不可用并发验证

`tests/test_research_runtime.py::test_postgresql_research_revocation_during_model_call_denies_commit` 在真实隔离 PostgreSQL 上暂停模型调用，在模型返回前分别回收和永久删除本次真实读取的合成 Page；两例均以失败终态收口，正式 Session 历史为空。另有两个 SQLite 参数按 PostgreSQL 行锁条件跳过。模拟直接更改 Workspace 所有者的初次测试被 `fk_sessions_owner_workspace` 外键拒绝；本机个人版没有逐 Page 撤权入口，不能将上述生命周期测试称为真实逐 Page 权限撤销测试。此结论不覆盖模型已收到资料后的外部 Provider 行为。

### 独立语料准备

新增 `eval/final03/independent-v1/`，独立编写社区园艺主题的 15 篇合成 Page、16 道检索题（含 4 道无答案题）和 Research、Editing、Curator 各 8 项任务。全部为 holdout，数据、生成器与既有评分规程 Hash 在查询前冻结，没有使用此前 POC 语料；`REVIEW-GUIDE.md` 补充人工逐条核查方法，不替换原始 0–2 分标准。真实 PostgreSQL/Ollama 隔离环境完成 15/15 Page 索引，但尚未执行该留出集的正式查询或 Agent 评测。

数据、评分说明和脚本 Hash 在 `manifest.json` 与 `review-guide.lock.json` 固定；`.gitattributes` 保持已冻结文件跨平台字节一致。评测入口校验隔离 schema 的数据版本及完整 Hash，原始数据集与独立数据集各自验证通过。独立集元数据与预算工具定向测试 15 passed；检索工具/API 试验和撤权并发测试使用的合成数据均与个人业务数据库隔离。

### 研究协议中剩余的身份映射

模型仍需在各研究维度评估中选择本 Run 返回的 source ID，并在最终引用清单再次关联支持结论的 ID；`ResearchState.validate_output` 检查 covered/conflicted 维度的来源与引用覆盖。服务端已经负责可复用阅读来源的资格筛选、正式来源与外链摘录验证、Citation 稳定身份和正文 Unicode 锚点，不再要求模型计算真实锚点。R08 的真实记录中仍观察到维度和来源对应错误；当前尚无新模型复验能证明它已稳定消除。

可以进一步探索由服务端为同一 Run 的已验证来源分配短别名，再确定性映射回 Ledger ID，减少模型复制 UUID 的负担；但服务端不能仅因为某来源被读过就推断其支持某条具体主张，也不能自动把无关来源绑定为论据。别名协议需要实际运行证据、预算对照、撤权与伪造身份测试后再决定；在当前 Provider 不可用时不预先变更生产协议。

### 未完成验收追踪

| 对象 | 已有证据 | 仍需完成 |
|---|---|---|
| R02 输出限制 | 收敛阶段关闭额外推理后出现过成功，但也有失败；不得判为稳定 | 恢复真实 Provider 后重复运行，核对实际输出、资料支持及 Token 消耗 |
| R06 引用 | 已有来源正确的成功结果，也有错误冲突和无标记输出的失败 | 真实模型重新验证引用位置、冲突与事实支持 |
| R08 不完整调用/引用 | 曾出现成功终态但引用定位错误；重复标记的服务端处理有确定性测试 | 用真实模型复验，核对正文每个引用及维度证据，不以无 Citation 的部分回答计为完整通过 |
| R01/E01/C01 共享回归 | 上次分别完成、完成、失败；当前引用改动后未完成真实回归 | 恢复 Provider 后重复并按原规程评分 |
| `reuse-read-research-evidence` | 共享实际阅读来源的本地契约和受限验证已实现 | 任务 2.1–2.2 的真实质量复验与最终记录仍待完成 |
| `research-inline-citation-anchors` | 代码、确定性、SQLite/PostgreSQL 和浏览器契约已验证 | 任务 2.1–2.2 的真实模型复验与最终记录仍待完成 |
| 全 24 任务与独立留出集 | 冻结数据、隔离索引和评分材料已准备 | 在预算内执行真实 DeepSeek、PostgreSQL、Ollama 与浏览器，逐项人工核验；保留所有失败和未执行项 |

### 真实 Provider 当前状态

后续 `diag03h-217c18d6f98d4dcba6698f1eaecffe29` 中 R06、R08 的计划准备 Provider 调用失败，未进入 Agent Run；评测工具原先未处理产品返回的显式选择直接执行分支。`cf2d6c3` 增加显式选择和降级记录。再次使用真实 Provider 的 R06（`diag03i-af4cb5bf0da84badab0acf882af302dc`）得到 `ModelQuotaExceededError`，本次未产生可验收结果。恢复额度后必须重新执行真实验收；不使用确定性模型替代。

本轮追加定向回归：Research 引用、研究策略、预算及 Markdown 转换 111 passed；引用、Evidence 和文档 Citation 的 SQLite/PostgreSQL 回归 35 passed；真实 Retrieval Worker 集成显式启用后 4 passed。另一组 Retrieval 方法测试 4 passed、5 skipped：其中 3 项已在上述真实 Retrieval Worker 补跑，另 2 项为 SQLite 不支持 PostgreSQL 向量检索的参数分支。新增锚点数量上限测试后相关测试 26 passed。真实模型端到端及全量回归仍未完成。

前端 Vitest 96 passed，TypeScript 和 Vite 构建通过（仍有大 bundle 告警）。隔离 Playwright Research 首轮 2 failed、1 passed：旧确定性模型夹具未包含新引用标记，导致 Run 失败并连带报告保存返回 404；更新夹具以匹配新协议后，同一套 Research 用例 3 passed，外部 Citation 用例 1 passed。保留首次失败及修复后的 trace；这些用例使用测试模型及隔离 SQLite，只证明 UI/API 契约，不能作为真实模型或 PostgreSQL 验收。

后端 SQLite/PostgreSQL 全量首轮：827 passed、4 failed、9 skipped，耗时 568 秒；四个失败是两个测试在两种数据库下的旧模型夹具未输出 Citation 标记。保留原有来源绑定、错误重试断言并修正夹具后，四个失败项定向复跑 4 passed。随后启用真实 PostgreSQL、Retrieval Worker 与 Ollama 重跑完整后端套件：831 passed、9 skipped、1 warning，耗时 431.55 秒。九项跳过是 SQLite 对应 PostgreSQL 进程竞争或行锁能力的参数分支，对应 PostgreSQL 分支在全量中运行。警告来自已有的 Pydantic `Field(alias=...)` 元数据使用方式，未在本轮扩大修复。

默认配置的 45 项非真实模型 Playwright 测试串行执行：首轮 Workspace 有 1 项失败，原因是标签菜单仍打开并遮挡正文链接；保持标签、链接及导入断言，在跟随链接前关闭菜单后，该项单独复验和 Workspace 全组 20/20 通过，其余项目全部通过。额外配置的 Runtime 闭环与失败场景首次失败：前者仍使用旧提案展示位置和过期 Editing/Curator 夹具，后者错误地把运行期临时消息当作已持久化历史。更新当前 UI 定位、工具协议并直接通过历史 API 验证失败轮次未持久化后，两项通过；富内容和取消专项通过。另以唯一隔离 PostgreSQL schema 执行 Evidence/Proposal 浏览器用例 1 passed。该用例的第一次测试实际超时，因为隔离服务未启用可用的测试 Runtime；第二次测试通过但外层采集器因 Windows GBK 输出编码异常退出，修正采集器后第三次独立运行测试及采集器均通过。所有这些浏览器场景不调用真实生成模型；五项真实 Curator Provider 场景未运行。

`openspec validate --all --strict`：17 passed，0 failed。隔离浏览器服务的测试端口在测试结束后不再监听；保留本轮独立合成 PostgreSQL schema 和本地证据，不清理原有数据或卷。
