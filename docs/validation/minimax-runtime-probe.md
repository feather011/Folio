# MiniMax-M2.7 运行接入与定向复验

日期：2026-12-10。此报告记录隔离合成数据上的接入验证，不代表 FINAL-03 全量质量验收。

## 真实模型与预算

使用 MiniMax 官方 Responses API 的 MiniMax-M2.7 与同提供方的请求 token 计数接口；凭据仅在评测进程内存使用。简单样本预检计数 199、供应商实际输入 208，说明计数存在差异；因此实现额外 512 token 安全余量，供应商未返回有效用量或实际值超过估计时拒绝继续。仍保持 24000 token 请求上限、输出预留、授权和来源约束。单个成功样本不能证明所有请求或未来服务版本均有相同误差。

真实框架工具循环以确定性合成输入执行两次模型请求并调用一次工具，返回模型身份 MiniMax-M2.7。评测计费闸门分别记录供应商和模型，保留既有跨运行保守费用上限；预留值不是实际账单。

## 并行工具结果兼容问题

MiniMax 计数接口拒绝未配对的 tool call/result，而研究阶段会逐个测量一批工具结果。修复仅在中间计数副本补齐尚未返回的占位项；真正发送给模型前仍以完整、真实消息执行预算预检。重复调用 ID、错误工具名称以及不匹配的结果均拒绝。未改变实际工具消息、权限或 Citation 校验。

## Research 定向结果

- R06：真实运行完成，7 次模型请求，产生 7 个引用锚点；引用的逐条事实支持度尚未完成评分，不可称为质量通过。原始记录 `.local/final03/minimax-retry-1600a5f948054953bf8433d626276aa8/`。
- R02：真实运行完成，5 次模型请求，但仅报告证据缺口且无 Citation，未完成题目比较要求，质量不通过。原始记录 `.local/final03/minimax-remaining-3cbaa9798635444192ae5f1c7d60044a/`。
- R08：一次返回供应商限流；另一次由于评测进程遗漏 Retrieval 模型指纹失败，这是评测环境配置错误；补齐配置后运行完成、5 次请求，但内容为占位与证据缺口，未完成题目。记录分别位于 `.local/final03/minimax-remaining-3cbaa9798635444192ae5f1c7d60044a/`、`.local/final03/minimax-r08-a436ecb7a9624549ac5d4c261855eb12/`、`.local/final03/minimax-r08-configured-a72767514105428eac30f43cd908301b/`。

原始运行和失败结果未覆盖。MiniMax 与 DeepSeek 使用不同模型，不构成同模型受控对比。完整 24 题评测、独立语料、浏览器旅程与逐条 Citation 质量评分均未在本次接入验证中完成。

## 检查

- 请求预算和 Research 策略定向测试：89 passed。
- 评测预算闸门测试：8 passed。
- `openspec validate minimax-runtime-provider --strict`：通过。
- 所有数据使用隔离 PostgreSQL schema 和合成笔记，不使用真实业务数据库。

## 2026-12-10 上下文与别名实施复验

- Research 探索软预算前尝试对旧浏览/搜索结果做一次有界整理，保留 Page/Source 身份索引和正文读取结果，重新计算完整请求。保护的结果不能在硬预算整理中被静默删除；超限时安全失败。Run 内缓存的整理结果按工具调用及原结果指纹匹配，不重写复用调用 ID 的不同结果。
- Research 工具提供 Run 级别名；最终 Citation 和维度评估将模型明确选择的别名解析为真实 SourceLedger ID，继续执行已有的证据资格、精确版本与授权检查。正文 Block 和用户自定义属性不做递归身份替换。别名不是授权凭证。
- MiniMax 在 `.local/final03/minimax-compact-5c23c44e50a34e74a11a73fb3833ecec/` 中 R02（8 次请求）和 R08（2 次请求）返回 `ModelServerError`；别名实施后 `.local/final03/minimax-alias-d11ec288a87c40209aef74ee364677be/` 的 R06（2 次请求）亦返回 `ModelServerError`。这些均不是成功产物，尚不能判断结果质量，也无法排除供应商配置或请求兼容问题；未记录未经确认的 HTTP 状态。
- 别名前 SQLite/PostgreSQL 共享回归 192 passed、2 skipped；别名后首次 SQLite/PostgreSQL 共享回归 196 passed、2 skipped；随后修复不可信正文属性被递归处理的问题，相关 SQLite/PostgreSQL 定向回归 61 passed、2 skipped，再新增同一来源的 UUID 与别名重复拒绝测试并定向通过。跳过为 SQLite 不支持的行锁分支，对应 PostgreSQL 分支已运行。
- Research 来源引用和预算综合定向测试 133 passed；OpenSpec 全部严格验证 19 passed。真实模型全量 24 题、独立语料、引用事实支持评分及真实浏览器仍未完成，不能标为通过。


## 2026-12-10 分层错误诊断

隔离真实最小计数请求返回 HTTP 200、197 input tokens；同一凭据与模型的最小生成请求返回 HTTP 500，响应固定代码 `server_error`、具体业务码 2056，提示 Token Plan 用量已达上限。真实 Pydantic AI Core 与工具声明复测也得到 `ModelServerError`、HTTP 500、业务码 2056；失败发生在模型生成之前，无法验证工具执行和 Research 完整请求。两次生成请求均计入共享预算，未公开凭据。证据目录 `.local/final03/minimax-layered-834e8acbc6594b9c9c5f7c8fe72e802a/` 与 `.local/final03/minimax-layered-core-26f8164e7c8d4569a4f40cbc26b65fc8/`。

此前优化前 R06 曾真实完成；上下文整理后的 R02 在出错前有六次生成回执，优化后的 R08 与别名后的 R06 在生成阶段报错。旧运行没有保存 provider 业务码，不能反推旧错误全部为 2056。当前对照说明最小请求同样失败，无法在额度不足期间排除完整 Research 请求兼容问题，也不能宣称质量已改善。

新增安全诊断分类仅识别 MiniMax 固定 2056 标记并输出 `provider_quota`，区别于限流、认证、请求及一般服务端错误；不会记录模型请求、正文、凭据或供应商错误消息。定向测试包括真实 PostgreSQL 运行中页面回收/永久删除后拒绝提交（工具返回确认使用短别名）；2 passed、2 SQLite 行锁分支 skipped。来源与外部引用/预算测试 60 passed。其余真实模型、24 项评测、独立语料、引用逐条评分及真实浏览器仍待额度恢复。

## OpenCode Go M2.7 探针

用户另行提供 OpenCode Go 凭据后，仅在本进程内完成一次套餐状态检查和一次固定 M2.7 的合成编码请求。套餐 rolling、weekly、monthly 状态均为 `ok`；OpenCode Go Responses API 对 `minimax-m2.7` 返回 HTTP 410、`ModelDeprecated`，提示使用 `minimax-m3.1-flash`。模型列表也未包含 M2.7。未自动切换模型、未用该结果替代 Research 验收；这一独立请求已计入现有评测预算。脱敏证据：`.local/final03/opencode-minimax-probe-05a35af9c3394a53903e2935a6ac7826/result.json`。OpenCode Go 的服务文档还要求客户端流量与编码 Agent 使用场景相符，后续使用范围和模型适配需要单独核实。

## 全量回归与修复

开启隔离 PostgreSQL、Ollama、真实 Retrieval Worker 及锁定 tokenizer 的后端全量首轮：845 passed、3 failed、11 skipped。两个 Editing 测试失败于 Research 软预算预检重复计数造成测试计数器耗尽；现将 Research 特有整理限定在 Research 模式，并在同一完整请求未改变时复用已校验的计数。另一个测试仍按旧 UUID 格式解析工具返回，已更新为验证 Run 级别名、映射与原有正文 Evidence 资格。上述三项与预算专项定向复验 35 passed。原始全量输出保留于 `.local/final03/full-regression-20261210.txt`；失败记录不覆盖。
