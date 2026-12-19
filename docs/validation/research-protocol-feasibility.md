# Research 运行诊断与短来源别名探针

日期：2026-12-10。范围为已有 MiniMax-M2.7 合成评测记录与本地协议探针；没有修改生产 Research 策略或 Citation 契约。

## R02、R08 的实际停止路径

隔离真实运行中，R02 经浏览、关键词/语义检索和三次正文读取后，第三次探索模型请求的完整输入估计为 18,060 tokens；R08 经浏览、检索和两次正文读取后，第三次探索请求为 16,254 tokens。两者都有 `research-progress` 的 `stop_reason=exploration_budget`，随后进入综合并返回 partial；R02 缺少用户要求的比较，R08 返回占位文字及缺口，均不算完成任务。

当前 `ResearchState.before_model_request` 为综合阶段预留两份 `4096+512` tokens，阈值分别算得 27,276、25,470，超过 24,000；`fit_tool_result_history` 则仅在输入超过 `24000-4096-512=19392` 时才尝试缩减旧工具返回。因此在这两次运行中，软停止可发生在旧工具结果压缩触发之前。这解释了提前结束的直接机制，但不能证明仅此一项就足以改善模型分析与回答质量。模型在正文已读取后仍未产出有效综合，其原因还需单独验证；不要推断模型未读取资料或归因于某一供应商。

历史证据分别在 `.local/final03/minimax-remaining-3cbaa9798635444192ae5f1c7d60044a/` 和 `.local/final03/minimax-r08-configured-a72767514105428eac30f43cd908301b/`。原有 DeepSeek 基线和 MiniMax 结果分开保留。

## 身份与输出协议负担

浏览结果对每个页面同时提供 Page UUID 与独立的 SourceLedger UUID；工具读取、维度评估和最终 Citation 均要求传递身份。`DimensionAssessment` 要求模型提供维度、状态、来源、相关性、质量、一致性及缺口；`ResearchAnswer` 要求文本、标记/来源映射及评估。最终 Citation 的 Unicode 位置已由服务端从标记生成，但模型仍选择来源并填写映射。`SourceLedger` 的身份校验只证明来源来自本次运行且满足证据资格，并不证明正文支持结论。

R06 真实结果中 7 个引用指向 3 个 Evidence；已读取持久化记录并核对 Page/Revision 引用，事实支持度尚未逐条完成评分，不将引用存在视为质量通过。

## 短别名可行性

`eval/final03/research_alias_probe.py` 仅为隔离实验，不进入生产请求。映射仅允许从当前账本登记、显式模型选择并在当前账本解析；未知身份拒绝，来源权限和 Evidence 资格仍交给既有代码。测试覆盖未知来源、跨空账本重放及元数据无法转为 Evidence。短别名只是标识，并不是安全凭证；实际接入仍须校验授权、生命周期、别名与 SourceLedger 的绑定，并明确并发与历史消息淘汰语义。

同一批 60 个合成来源身份，以锁定的 DeepSeek tokenizer 做离线代理测量：UUID JSON 3,181 字节、1,675 tokens；短别名 JSON 1,801 字节、780 tokens。该对比仅衡量身份列表，随机身份及 tokenizer 会影响数值；不能当作 MiniMax 实际用量、完整上下文节省或任务质量提升。

## 可行方向与验证边界

1. 分别对近期和旧工具结果计算完整输入，研究在软停止前保留可信来源索引的有界整理；必须保护工具 call/result 配对、仍需阅读的正文、版本和动态授权，不可只删除文本或隐式伪造依据。
2. 模型继续选择证据与表达语义，服务端仅做别名与真实 Run 身份的确定性转换。检索元数据不能升级为已读 Evidence；外部摘录仍须与实际读取正文完全匹配。
3. 精简维度输出应另行验证是否减少模型负担，不能用程序自动断言资料相关、覆盖充分或结论受到支持。

以上是隔离探针和可检验方向，不代表已完成真实模型优化。未重跑全部 24 项，未改预算、重试或检索排名参数。

## 共享 Runtime 定向回归

2026-12-10 串行使用 SQLite 与隔离真实 PostgreSQL 运行 Request Budget、SourceLedger、Citation、Runtime、Tool Gateway 和 Research 相关测试：189 passed、2 skipped。两项跳过均为 SQLite 不支持 Workspace 行锁语义的分支，对应 PostgreSQL 分支已执行。MiniMax 真实网络探针见 `docs/validation/minimax-runtime-probe.md`；本组回归并不等于真实模型语义质量验收。
