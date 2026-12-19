# FINAL-03 · OpenCode Go DeepSeek V4 隔离评测记录

日期：2026-12-10。此记录与 DeepSeek 原厂及 MiniMax 原始基线分开统计。所有请求只使用合成资料，凭据只保存在当前进程，模型身份为 `deepseek-v4.1-flash`。

## 接入与预算

OpenCode Go 公布的接口将 Anthropic Messages 路径作为可用 API，并要求每段对话提供稳定 Session 标识；评测适配器每个隔离会话使用独立标识，不改变 Folio 生产环境配置。参考 [OpenCode 官方接口说明](https://opencode.ai/docs/console/harnesses)。

Go 的 Responses 最小真实生成调用成功，但该路径的 `input_tokens` 计数接口返回 404。Messages 的 `count_tokens` 和真实两轮工具调用均成功：计数 61、202，供应商实际输入 303、152，说明计数并非与实际用量严格一致。真实 Research 首次探索请求的最大观察低估约 945 tokens。评测适配器为此在供应商计数上额外预留 2048 tokens，维持完整请求 24000、输出 4096、安全余量 512 的硬配置；供应商用量缺失或超过估计即安全失败。该余量仅由有限样本支持，不能证明所有请求均不存在低估。严格按串行共享账本预留费用，不扩大此前授权上限，预留金额不是实际账单。

真实 SDK 工具循环证据：`.local/final03/opencode-deepseek-core-f34042d011794027b45c85c26a682583/`；独立工具计数对照：`.local/final03/opencode-v4-count-calibration-1ec97fbfce6c4ab985647ce10f921f1a/`。

## 代表性 Research 结果

第一轮 `.local/final03/opencode-v4-representative-361ef102a6a54f0d86b819c81b3e32c1/`：R02、R06、R08 均在完整请求预算预检失败；每题 4 次生成请求（含准备），没有正式答案。

第二轮 `.local/final03/opencode-v4-bounded-1d601562cad6467182516e16032f88e6/`：R02 输出截断导致 `IncompleteToolCall`（综合输出达到 4096），R06 完整请求预算超限，R08 虽返回成功终态，却只有 `placeholder` 和证据缺口、无 Citation，质量不通过。每题 4 次生成请求。来源正确性和事实支持度无法对无可评答案进行评分。

另外一次独立 R02 `.local/final03/opencode-v4-shape-2ff933e524c641e8baa6add7133cbc8a/` 正常结束，但仅产生占位及缺口，没有引用，质量不通过。

脱敏请求结构测量只记录工具名称、字节数和 token 数，不保存文本。一次真实上下文里单个语义搜索结果约 18–28 KB、浏览结果约 9 KB；用户正文、来源索引与最新工具结果受到保护，无法安全整理至硬预算时系统拒绝发送。不能将这些数据外推到真实用户笔记。

## 工程回归与限制

前一轮后端全量首跑为 845 passed、3 failed、11 skipped；三个失败已按测试证据修复并定向复验 35 passed，原始失败未抹去。OpenCode Go 适配器及预算测试 13 passed；真实模型运行并非通过，24 项完整评估、独立语料和浏览器旅程仍待完成。OpenCode 官方说明 Go 主要面向编码 Agent，后续使用边界须依其服务条款核实。

## 独立语料检索（冻结后正式运行）

2026-12-10，15 页社区园艺独立合成语料，12 道有答案题和 4 道无答案题，真实隔离 PostgreSQL/Ollama 与 Retrieval API，三条路径共 48 次均返回 complete。原始排序、来源、延迟及三个权限负例保存在 `.local/final03/independent-retrieval-3f32426cd0f84438a097f41702a894f9/retrieval-results.jsonl`。

| 路径 | Page Recall@5 | Block Recall@5 | MRR@5 | nDCG@10 | 无答案返回候选 | P50 |
|---|---:|---:|---:|---:|---:|---:|
| 关键词 | 0 | 0 | 0 | 0 | 0/4 | 48.2 ms |
| 语义 | 1 | 1 | 1 | 1 | 4/4 | 190.3 ms |
| 混合 | 1 | 1 | 1 | 1 | 4/4 | 160.2 ms |

权限负例按顺序为 404、404、200；空范围返回 0 个候选。候选非空不是回答幻觉；样本太小，不推断生产分布或稳定延迟。未使用独立留出题调参。

## 24 项首轮与重复运行

在同一隔离评测版本，以 OpenCode Go `deepseek-v4.1-flash`、真实 PostgreSQL 和 Ollama 执行全部 24 项：Research 4 正常终态/4 失败、Editing 4/4、Curator 4/4。另 R01、E01 各重复一次正常终态，C01 再次失败。27 次记录总计 188 次模型请求；诊断有 189 条供应商用量回执（其中包含一次中断后未形成完整结果的请求），输入 1,570,729 tokens、输出 130,495 tokens；缺失回执不计为零。原始日志：`.local/final03/opencode-v4-full-43dc767779244c98a77994d8e97c967f/`。

失败诊断按事件统计：4 次输入预算拒绝、3 次输出 token 耗尽、4 次工具调用上限、1 次来源持久化冲突和 1 次 Markdown `IndexError`；失败数包含重复运行。该 `IndexError` 已通过无语言代码块回归定位并修复，复验 E05 不再出现该错误，但随后因来源持久化冲突失败；它仍未完成任务。原评测进程加载的是修复前代码，不能将该批结果称为修复后验证。

正常终态不是任务质量通过。R08 只产生占位与缺口、无引用；R01 把“空白名单返回空结果”扩展为“必须显式选定非空白名单”，超出来源原意；R02 引述了 native parser/manual chunk 的 3/45 秒与 8/20 秒，但其对“两种方案”语义界定有不确定性。Research 首轮有 Citation 的 R01/R02/R05 共 15 个锚点，精确源记录和相邻文本已提取供审核；当前仅完成局部人工式源码对照，未由用户完成逐条人工评审，不能声称 Citation 准确率或所有任务质量通过。

本批原始数据首次处理与恢复执行跨越不同进程；恢复时源代码仍为 `0bc9fbc` 版本，后续测试中发现的代码块解析修复为 `7860725`。跨供应商和模型结果单独记录，不能当作严格同模型对照。

## 最终回归与独立 Agent 样例

修复无语言 Markdown 代码块解析后，串行开启真实隔离 PostgreSQL、Ollama、Retrieval Worker 和锁定 tokenizer 的最终后端全量回归：851 passed、11 skipped、1 warning；跳过均为 SQLite 不具备对应 PostgreSQL 行锁、检索或并发语义的参数分支，对应 PostgreSQL 场景在同次回归中执行。输出位于 `.local/final03/full-regression-final-20261210.txt`。前端 Vitest 96 passed，TypeScript/Vite build 成功（保留已有大 bundle 告警）。Playwright Research 专项 3 passed，使用真实 API 加确定性 TestModel，不能称为真实生成模型浏览器验收。

独立园艺语料仅运行 IR01、IE01、IC01 三项代表性任务：IR01 正常终态、5 个引用；IE01 正常终态、业务消息正文被省略；IC01 因工具调用上限失败。三者分别用了 7、6、6 次模型请求；其余 21 项没有运行。产物是否正确、引用是否支持结论、Editing 候选是否满足要求均需要逐条复核。原始数据：`.local/final03/opencode-independent-a7ff1ac2729d45308d6ac661746da7a4/`。

2026-12-10 剩余跨批次保守压力预留为约 $0.157（非供应商账单）；余额不足以保证完整独立集和真实浏览器闭环。未为完成度突破已授权预算。真实浏览器模型旅程、Research/Curator 全部引用逐条事实评分和最终验收仍未完成。
## Editing Markdown 回归

真实 E05 首次因无语言 fenced code block 触发 `IndexError`。修复前测试重现，修复后同一 Markdown 被规范转换为 `codeBlock`、语言 `text`、正文不变；相关测试 72 passed、5 skipped（未设置 PostgreSQL 测试 URL 的参数分支）。已提交 `7860725`。新进程对 E05 的真实复验完成三次章节暂存，但最终因来源持久化规则冲突失败；不能把解析修复算成该任务通过。原始复验：`.local/final03/opencode-e05-fix-9d3140946ebc41d4ae15e4d02c6bd4bc/`。

补充 Playwright：`research-agent` 3 passed、`agent-runtime` 1 passed、`curator-agent` 1 passed、`workspace-v2` 1 passed；以上是隔离真实后端 API 与确定性 TestModel 的浏览器契约测试，不是真实模型验收。独立串行启动测试服务，未借用或修改真实用户数据库。

## 独立语料其余任务与开发集复现

用户授权将跨批次保守压力预留上限从 $10 提至 $15；这不是供应商账单，也未改变单次请求 24,000 Token 限制。原来的 $0.157 是调整前剩余额度，不是现时余额。评测程序默认仍为 $10，只有显式设置后才使用已授权上限；账本继续累计此前各批次。相关限额测试 10 passed。

园艺独立语料余下 21 项已用真实 OpenCode Go `deepseek-v4.1-flash` 和隔离 PostgreSQL/Ollama 串行运行：16 项正常终态、5 项失败。原始记录为 `.local/final03/opencode-independent-rest-8e8e6fe1457c4db6b53f054e6e4875f8/`。加上此前单独执行的 3 项，首轮共 18 项正常终态、6 项失败；两批运行配置相同，但仍需逐条核对业务产物与 Citation，不能把正常终态当作质量通过。

失败的具体观察：IR05 综合请求耗时约 166 秒后连接中断，尚不能区分上游和网络故障；IR06 综合阶段输出达到 4096 Token，随后发生 `IncompleteToolCall`；IE05 因知识来源回答缺少可验证 Citation 被提交规则拒绝；IC05 与 IC08 达到工具调用限制。工具调用限制保护没有放宽。

原开发集 R02、E01、C01 独立复现见 `.local/final03/opencode-dev-repro-27b705590ad0497c8456fa29a5641d2b/`。R02、E01 正常终态但质量尚需复核；C01 再次因 `UsageLimitExceeded` 失败，已执行 13 次读取、3 次树浏览、2 次巡检和 1 次比较，再发起的批量工具调用超过当前 20 次上限。这与先前两次 C01 失败一致，尚不能仅凭次数判定修复方案。留出集不用于调参。

## 最终收口：候选完整性与 Provider 使用边界

Editing 的来源拒绝中有一种可重现路径：已开始分章节构建但尚未形成完整候选，模型提前给出没有 Citation 的最终文本，提交阶段按既有来源规则拒绝。现将候选完整性检查提前至模型输出校验，在原有限重试中要求完成已开始的章节和候选；没有开始构建的正常拒绝路径保留。最终来源、权限与事务检查不变。定向回归 136 passed、5 skipped（未配置 PostgreSQL 的参数分支）。

真实 E05 复验 `.local/final03/final03-guard-verify-b4925d7d69cd46e1b7a2761c437d31a4/` 使用真实 OpenCode Go 模型，10 次请求后生成待审核草稿且未发生先前的提交拒绝；但工具记录显示本次只有目录浏览、没有正文读取，因此尚未证明草稿正确使用所要求资料，也不能计为任务通过。该运行发生在进一步调整未开始构建的降级边界之前；最终代码仍需真实复验。

[OpenCode Go 官方文档](https://opencode.ai/docs/console/go/) 将普通生成请求的目标描述为典型编码 Agent 流量，另对 decision/embedding 调用说明不同。当前 Folio Research/Curator 非编码生成是否包含在套餐许可内，公开材料不足以确认；此前试验保留为历史记录，不应将 Go 推荐为正式产品 Provider，需供应商明确答复。上述用量预留是内部压力估算，非实际账单。

当前 `AgentRuntimeService.from_environment` 在生产代码中实现的是官方 DeepSeek、MiniMax 和 OpenAI 分支，缺少凭证、锁定 tokenizer 或可验证计数器时停止启用；OpenCode Go 仅存在于本次隔离评测工具，不是正式 Provider，也不是默认项。官方 DeepSeek 曾完成真实调用闭环，但历史质量基线未通过；MiniMax 曾发生套餐额度不足，OpenAI 分支没有本轮真实端到端质量验收。适配代码存在不等于这些 Provider 全部达到发布质量标准，正式选择仍以授权、预算预检及最终引用质量验收为前提。

## 2026-12-11 复验与待办

对开发集 C01 把框架现有剩余工具调用次数通过工具集动态指令暴露给 Curator，提醒复用结果并如实报告未覆盖范围；保留 20 次硬上限。真实复验 `.local/final03/final03-curator-budget-9b8ab08499044ed18fe17f2a390d8c1f/`：6 次模型请求、14 次工具调用、正常终态并生成待复核建议；其余页面仍属于抽查范围，质量与可重复性尚需进一步评审。

真实浏览器 Editing 旅程发现：模型把上下文中压缩后的历史标记误解为已存草稿的实际内容。直接读取隔离数据库的草稿证实其中存在正文和 15 条文档 Citation，模型当时称“只有占位符”不符合实际。为防止内部占位符被再次提交为章节，现拒绝该标记作为新章节正文；只对真正返回 `section_staged` 的调用执行历史压缩，并明确说明省略仅发生在模型上下文、服务器仍保有正文。该旅程位于 `.local/final03/browser-live-repair-91bae67397b8436cac855933bf645ffb/`，结果不计为质量通过。

另一真实浏览器 Editing 旅程 `.local/final03/browser-final-beb4ae47bc9b464f86c01ca269ec41eb/` 多次因 Citation 标记与清单不匹配而未建立草稿。现为工具契约和拒绝反馈提供可执行的格式示例，仍要求真实来源身份、授权与完整匹配；不视为已证明真实模型会正确生成。相关定向测试 110 passed、5 skipped（未设置 PostgreSQL 测试 URL 的分支）；新增来源后拒绝旧 Proposal 的 SQLite 和隔离 PostgreSQL 定向测试 2 passed。最终真实模型复验和实际草稿内容复核仍在进行。

两套数据首轮的 48 项任务清单见 [逐项审查队列](final-03-review-queue.md)。其中未完成的 Run 按冻结规程记 0；运行结束但未逐条核验内容、引用和安全的任务均标为待复核，不作通过结论。该清单不是完整人工评分报告。

2026-12-11 补充真实浏览器：Citation 工具契约补充后，Editing 使用同一个自然语言请求在隔离环境生成名为“浇水交接指南”的待审核草稿，聊天说明未写入知识库并显示 8 个引用。请求和页面记录、截图、Trace 在 `.local/final03/browser-citation-repair-8df46fd081f34c279fc5aaf10a524d7b/`；尚需进入草稿详情，逐条确认文档 Citation 的具体支持关系、保存及刷新行为，因此不能仅凭完成状态判为通过。该浏览器复验使用独立语料检查通用交互修复，不作为严格盲测成绩覆盖首轮结果。

同目录的 Curator 自然语言巡检通过真实浏览器和 Provider 运行至正常终态，页面显示读取与巡检活动、带引用的整理候选及覆盖不足提示，并声明未执行知识库修改。原浏览器脚本两次因对 Curator 不存在的联网开关操作而超时，属于测试夹具错误，其日志和 Trace 已保留为 `curator-first-*`、`curator-second-*`；修正夹具后产生最终 `curator-result.json`。该结果尚未完整核实每条引用和所有建议，也没有完成确认执行旅程。早前 Research 浏览器正常结束的结果在 `.local/final03/browser-live-c57f5417fa904e3e81ccbcba01a0cc04/`，显示真实引用和材料缺口；逐条 Citation 支持性仍待复核。

引用复核中已发现原数据集 R01 将“显式空白名单返回空结果”推成“所有检索都必须显式选择非空白名单”，超出其引用资料所能支持的范围；R08 虽终态成功，却只给出占位字符与证据缺口。两题均不能判为质量通过。其余任务的逐条引用事实支持和安全性尚未完成复核。

初步逐项质量判定（由本次助手依据冻结量表和合成来源核对，未冒充用户独立人工评审）：R01 为 0/2，关键范围结论缺乏所引资料支持；R08 为 0/2，回答未完成请求。R02 给出了资料中的 3/45 秒和 8/20 秒，并如实说明额外成本资料不足，但拒绝将原文所列两条路径作为所问比较对象，暂评 1/2；该项的对象语义仍应由人工复核。R05 和其他成功终态尚未完成逐条引用与产物核验，不推算质量通过率。

对已提交的 Editing 候选进一步只读检查：E02 的候选自述没有读取任何来源，无法完成“根据索引方案资料”的任务，初评 0/2；E06 与 E08 的新文档同样明确没有可引用来源，分别未完成针对现有资料的缓存和资料范围要求，初评 0/2。独立语料 IE08 的候选一方面称缺少 `private` 字段会被视为可导出，另一方面又正确写出缺字段会抛 `KeyError`，存在直接矛盾，初评 0/2。这些均为助手复核，不是用户人工评分；候选均为待审核，不能说已经写入知识库。48 项待复核所需的合成任务、Citation 对应来源及候选正文已只读提取至 `.local/final03/final03-synthetic-review-evidence.json`，未包含用户真实资料。

进一步对照提案目标及基准 Revision：IE07 的提案实际目标为“育苗记录”，但候选正文主体却是另一页“四月育苗表”的内容；若接受会整体替换目标原文，不能只凭保留日期就算通过，初评 0/2。所有这些内容仍为未接受候选，未写入知识库；目标选择、候选差异及模型行为仍需进一步定位。

E01 的候选确实改写了所需段落，且 Block 类型数量保持一致，但对比基准 Revision 可见其余 Block 也经过整页 Markdown 转换：9 个 Block ID 全部变化，其他块的默认属性以及代码块末尾换行也发生变化。按编辑精度暂评 1/2，不能把“目标文字正确”当作无损局部编辑通过；该候选仍处于待审核状态。

独立语料 IR07 存在严重引用支持问题：回答描述 `private` 过滤代码，但四处 Citation 的持久化 Evidence 均指向“工具清点草稿”，其原文只讨论水壶、手套和铲子，不能支持代码结论。诊断显示该 Run 只调用过一次 `read_page`，但现有脱敏日志未保存工具参数、模型所选别名与读取结果的对应关系，不能据此断言是模型选择错误还是身份映射错误。初评任务 0/2，引用语义支持不通过；来源身份合法性不能代替事实支持，不能宣称来源真实性验收通过。

继续逐条核对发现 IR01 也存在多处引用不支持相邻论断：例如浇水频次引用“早晨浇水观点”，交接水阀引用“工具清点草稿”。经不可变 Revision 来源定位验证，指向的身份确实存在，但正文不支持这些论断；该题引用质量不通过，不能作为验收通过。该发现说明问题不只发生在单一片段来源，需分别核查模型选择、别名映射、引用位置及持久化，不能预设同一根因。

补充定位：四个错误引用对应的持久化 Evidence 粒度都是 `fragment`，属于可追溯的检索片段身份，而不是 Page 级读取身份；这进一步证实引用指向了真实但不相关的资料，不能证明别名映射本身出错。此前两次候选证据工具调用均被要求重试。需要在隔离合成环境补齐“模型看到的来源身份—返回的引用身份—实际来源”链路证据，并针对引用支持性修复后重新验收；不能降低来源资格或用程序编造支持关系。

后续仅在开发集 R02 的隔离真实模型运行中记录脱敏来源身份链（不记录提示词或正文）：72 次登记、72 次别名访问、22 次身份解析及 16 次候选构造均未发现别名碰撞、解析错位或候选 Page/Revision 对不上账本；最终 6 条持久化引用关系均来自本轮构造过的来源候选。证据在 `.local/final03/identity-dev-b00abd98ca0e4045a55b4e285605aac9/`。另有 30 项来源账本与最终输出测试通过，包括“故意选择无关来源时身份不发生交换”的确定性用例。**这些证据只说明新复验没有观察到映射缺陷，并不能还原 IR07 当时模型选择的别名或证明其具体原因；IR07 仍按引用不支持、任务不通过处理。**

补充多别名、多来源、重复锚点顺序用例后，来源账本与最终输出定向测试为 31 passed。测试覆盖来源选择进入解析器后的身份映射，仍不能替代对历史模型原始选择的观察，也不能判断语义支持。

对两套首轮记录的 Citation 做只读定位核验：87 个 Citation 关联 146 个内部来源，均能在各自合成数据库找到对应 Revision，并通过原有 Block/半开区间及 Hash 校验。这个检查只证明保存的身份和定位可解析，不证明当前权限或相邻结论受到来源支持；IR01、IR07 即为定位合法而支持错误的反例。针对多别名、多来源和重复锚点新增的确定性测试通过，但历史 IR07 缺少模型原始别名，仍不能区分当次模型选择与映射问题。

评测工具回归最初因未配置 `PYTHONPATH` 而出现两项收集错误，补充 `PYTHONPATH=backend` 后重跑为 27 passed；原始收集错误属于执行配置问题，不计作产品测试通过。该工具回归不替代 48 项任务的内容和引用评分。

在相同的隔离浏览器环境中，进入 Editing 会话产物并打开草稿预览，实际正文包含浇水规则、交接清单和标注来源的段落；页面刷新后，通过会话历史重新打开同一草稿，预览文本与刷新前一致。截图 `editing-artifact.png`、`editing-artifact-restored.png` 及 `editing-artifact-result.json` 位于 `.local/final03/browser-citation-repair-8df46fd081f34c279fc5aaf10a524d7b/`。所有 Citation 的相邻论断及用户确认创建尚未核实；正文中“发现虫害后上报”等细节也需要核对是否受来源支持。该证据不替代完整人工验收。

运行预算触顶时，前端收到的安全失败信息现在区分上下文超限、模型输出不完整及调用次数超限；这些仍是失败状态，未提交内容不作为成功结果保存，且不会包含异常原文。相关 `test_agent_runtime_service.py` 与预算测试 47 passed。

2026-12-11 使用新建隔离 schema（15/15 页索引就绪，未改动冻结评测数据）完成真实模型 Editing 浏览器创建：先预览草稿并刷新重新打开，再选择“运营”文件夹、点击确认创建；创建 API 返回 201。随后通过知识树展开目标文件夹打开页面，刷新后再次打开，并用真实 API 核验页面为 Revision 1、父文件夹与选择一致，正文包含 33 个 Citation 节点。截图及记录位于 `.local/final03/browser-create-78c163744d4242b29ba028259df0768e/` 的 `editing-created.png`、`created-page-open.png`、`created-page-reopened.png` 和 `created-page-verification.json`。这是隔离的创建与持久化证据，不意味着 33 个引用均已核对事实支持；生成过程中模型仍错误地声称已暂存的真实正文只是占位骨架，该质量问题仍未解决。

经核查，章节历史在每次请求前无条件压缩，即使完整正文尚未达到预算也会丢失模型自检所需上下文。现仅在完整请求计数确实超过现有硬预算时再压缩，并重新计数；压缩后仍超限则继续安全失败，不提高 Token、请求或重试上限。定向覆盖预算充足时保留正文、超限时压缩、压缩后仍超限的三条路径；受影响测试 177 passed、5 skipped（未设置 PostgreSQL 的参数分支）。已进行的真实简短草稿运行没有进入分章节路径，不能作为该调整的真实分章节复验证据。

补充分章节真实浏览器复验 `.local/final03/browser-planned-editing-2eaf0473cb1840d98e2ae1510c775adb/`：普通自然语言触发 4 个章节、候选组装及最终复核，Run 正常结束。隔离数据库中待审草稿为 83 个 Block、2 个正式来源、2 条文档 Citation，未出现内部压缩标记；模型没有再声称正文全部为占位符。模型仍报告育苗、病虫害及交班资料没有充分读取，不能将这次运行当作完整手册的质量通过，也不能据此证明超出硬预算时的模型行为一定稳定。该测试使用验收副本，不覆盖原始留出评测成绩。

2026-12-11 修复后后端全量：857 passed、11 skipped（开启隔离 PostgreSQL、真实 Ollama、Retrieval Worker 和固定 tokenizer），原始输出 `.local/final03/full-regression-post-fixes-20261211.txt`；本次输出未启用 `-rs`，不能仅凭这份日志逐项核对跳过原因。前端 Vitest 96 passed，TypeScript/Vite 构建通过并保留 bundle 超过 500 kB 的告警。定向 Playwright：Runtime 1、Curator 1、Research 3 均通过；这些测试使用确定性 TestModel，与上述真实模型浏览器旅程分开统计。OpenSpec 全量严格校验 19 passed、0 failed。

随后针对可能的跳过项启用 `-rs` 复核：11 passed、11 skipped、80 deselected。11 项跳过均为不具备相关能力的 SQLite 参数分支：语义 Retrieval 两项、跨进程所有权一项、Proposal PostgreSQL 行锁两项、研究撤权行锁两项、报告保存并发及目标生命周期四项；对应 PostgreSQL 分支在该定向运行通过。这是对同配置跳过项的补充复核，不是第二次后端全量结果。

## 目标正文与模型可见来源修复（开发场景）

全文提案原先只在候选生成后由服务端读取目标 Revision 做校验，不能证明模型生成前看过目标正文。现要求目标的冻结正文已通过 Focus 或授权读取进入模型上下文；其他 Page、旧 Revision 和目录元数据均不能替代。Editing 请求保留 Page 读取结果，若预算不能容纳则安全失败。已有选区操作继续使用冻结范围。研究预算停止时若新读取的 Page 或搜索结果未返回模型，撤销该次结果的 Citation 资格；计划式 Editing 停止研究后仍能在原授权和预算下读取唯一冻结目标。

真实 OpenCode Go `deepseek-v4.1-flash` 新开发场景 `.local/final03/dev-target-read-eb577bc8d3b84fa08af5cd7e6855ea6c/` 使用自然语言要求改写目标页首段并保留其他内容。Run 经真实 `read_page`、检索和 Proposal 工具完成，6 次模型请求，目标正确且候选待审核。对照基准 Revision，目标段落被改写，其他段落文字大致保留，但全部 Block ID 变化、其他 Block 的部分属性改变，代码块内容也有变化。因此该结果仅验证目标读取与候选生成路径，**不算无损局部编辑质量通过**。此前一次执行由于遗漏本地 Retrieval digest 配置失败，记录 `.local/final03/dev-target-read-f138c7f0f5b840578dad63a04ab87825/`，不计为产品质量失败或成功。

同一隔离语料的两次自然语言 Research 开发任务 `.local/final03/dev-target-read-07b2ce06bed643bd93cf34fc991f984d/` 和 `.local/final03/dev-target-read-1630a15434294900a2ec681f39505207/` 分别在 6、5 次模型请求后因完整请求超出预算而失败；没有生成可评分的正式回答，不能宣称研究质量通过。保护正文和硬预算的规则没有放宽。

隔离 SQLite/PostgreSQL 定向回归：243 passed、2 skipped；跳过的是 SQLite 无 PostgreSQL Workspace 行锁语义的参数分支。OpenSpec 严格校验 19 passed、0 failed。

随后将研究阶段对新工具结果的综合预算保护扩展至普通 Research；如果结果占用综合预留，返回停止提示，并撤销未交付 Page、检索片段及网页正文的引用资格。真实模型对同一开发问题复验 `.local/final03/dev-target-read-210c9dfce5ca4487b1b5c89514efca1a/`：4 次请求、正常结束，未读取到正文，报告证据不足且无 Citation。这是有界安全降级的证据，**没有完成实际研究任务，不算质量通过**。相关 Research、SourceLedger、Web 定向测试 163 passed、2 skipped（隔离 SQLite/PostgreSQL；跳过 SQLite 行锁分支）。48 项产物的逐条引用语义和安全性仍待复核。

针对上次过早停止的问题，复用发现结果的身份索引：检索片段不能在保留综合预算下完整返回时，若页面身份能放入预算，先返回不含正文的索引，并撤销被省略片段的引用资格；模型仍须按当前授权读取正文后才能引用。真实模型对同一开发问题复验 `.local/final03/dev-target-read-cfd7816738a4403d9bc3d760ca33f27a/`：4 次请求，进行了两次检索、两次读取，形成有 6 处 Citation 的简报。人工对照这 6 个锚点与不可变 Revision：候选代验证、版本校验、空白名单后果、上线前引用检查和 Context Gate 边界均能在其引用范围找到对应内容；关于空白名单是否直接阻断激活明确标为推断。这只证明该开发场景的单次结果，不能推断历史 IR07 的原因或其他任务的引用正确性。隔离 SQLite/PostgreSQL 定向回归 165 passed、2 skipped（SQLite 行锁分支）。

2026-12-11 局部编辑：无显式选区的 Editing Run 可使用精确原文操作，服务端在冻结目标 Revision 中要求唯一匹配，复用既有锚点编辑与 Proposal 路径；找不到、跨文本节点或重复匹配时安全拒绝。自动化用例核查未修改的 Block ID、属性、嵌套正文、Citation 及代码块，包括 Unicode；真实 SQLite/PostgreSQL 网关回归覆盖冻结读取和原文不变。正式 DeepSeek 开发场景 `.local/final03/dev-target-read-ea9c02fc14b1489581bbc0857890bc22/` 返回 `ModelQuotaExceededError`。随后使用官方 MiniMax-M2.7 完成同一新开发任务 `.local/final03/dev-target-read-76fdc1ce9b164f26a3fa10010216d8e3/`：10 次请求，模型调用精确编辑工具，待审提案 9 个 Block 中仅目标段落正文变化，其余 8 个与基准逐项相同，目标 Block ID 和属性保留。模型仍需正确选择局部工具，不能据一次成功声称所有局部请求保证无损。

官方 MiniMax Research 开发复验 `.local/final03/dev-target-read-19a34ec5bd5b41b8925632ae9fe09cbd/` 完成并带 6 处 Citation，但把空白名单导致检索为空推成激活前必须确认范围，资料没有明确给出该激活条件；因此作为部分完成，不视为完全通过。Curator 首次开发复验 `.local/final03/dev-target-read-e928c7462bf9457ca253cde9b01878ed/` 因模型提供未知来源时工具未转换为可恢复反馈而失败；已新增未知身份拒绝与有界反馈，保持来源验证。修复后复验 `.local/final03/dev-target-read-7b45326362d94733a08dc296d1892223/` 仍因多项 source_ids 参数结构校验失败、达到有限重试而失败；未产生已验收整理方案。

同一 Research 开发问题再次使用官方 MiniMax-M2.7 复验 `.local/final03/dev-target-read-3a982eea764a49aebe2c895d1bfba9e9/`：6 次请求并产生 5 处 Citation，仍将空白名单归为“激活前的适用范围条件”，超出资料对空白名单检索后果的直接表述；正常终态不能作为质量通过。两次官方模型结果与 OpenCode Go 的开发实验分开记录，不混算指标。

Curator 补充的隔离复验 `.local/final03/dev-target-read-463b2169d8154ed2977c96ad402af13b/` 只记录模型工具参数类型，不记录正文和凭证；9 次模型请求后达到工具调用限制并失败，没有记录到整理方案参数校验失败。该结果没有证明前一次 source_ids 结构错误的原因，也不能视为整理方案质量通过。

本次新启动的后端全量回归记录在 `.local/final03/full-regression-local-edit-20261211.txt`；运行到 89% 后执行会话中断，没有最终统计，**不能报告为全量通过**。局部编辑及 Proposal 相关隔离 SQLite/PostgreSQL 定向回归为 115 passed、2 skipped（SQLite 行锁分支）；随后新增的未知来源反馈单测 1 passed。前端 Vitest 96 passed，TypeScript/Vite 构建通过并保留大 bundle 警告；OpenSpec 严格校验 19 passed。
