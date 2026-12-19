# AQ-02 Design

## Context

代码锚点为 V1 `94266eede782b58ecfd0fdfa31ab8a06821825f9`。本设计区分已观察行为和待实现合同。已执行的实验见 [复现记录](../../../eval/aq02/REPRO.md)，尚无本集的同条件模型质量对照。FINAL-03 限制性交付不变。

|已查入口|现场证据与影响|
|---|---|
|`backend/folio/agent_runtime/runtime_service.py:186–200,599–609`|全部已授权组直接登记并展平，安全轮以 all_messages 保存。三轮 A/B/C 在第三次请求出现 A A B C，原生包 3、6、0。|
|`backend/folio/session_model_history.py:32–86`、`run_history.py:26–105`|原生包重复调用 ID 被拒绝。select_complete_history 有定义，运行路径未调用。不能通过解除协议校验解决。|
|`backend/folio/session_service.py:1123–1143`、`session_models.py:301–329`|提交解码和插入均指定版本 1。每 Turn 一个包，版本须正数，replay_eligible 固定 false。运行中重新判断可见性，不建立永久授权。|
|`backend/folio/run_service.py:120–150`、`agent_runtime/research_tools.py:590–635`|编辑只按有无目标先给候选能力，Runtime 追加锚点或精确工具，生成路径存在交集。|
|`backend/folio/agent_runtime/tool_adapter.py:515–545,755–835,1440–1469`|整页入口检查目标和构建阶段，底层仅无锚点时要求实际读过目标。选择 red 或在段首放光标都能经整页工具落一份缺失第二段的 pending，未绕过用户确认。|

## Goals / Non-Goals

让一次用户授权、一次合规 Turn 与一次可审计评测各有确定的边界。复用 Pydantic AI 原生执行、已有短事务、来源账本、文档操作和 Proposal。保留模型对含义的判断。暂不做语义摘要、通用记忆、模型选择、检索调参、Research 或 Curator 策略修改。正式模型不调用时，不能用脚本动作代表真实质量。

## Decisions

### 1. 先锁定比较条件

`eval/aq02/{dev,hold}/` 各自的 pages、tasks 与 gold 物理分开。前两者进入合成建库和用户流，gold 只在离线审核读取。[清单](../../../eval/aq02/manifest.json) 和 [规程](../../../eval/aq02/RUBRIC.md) 冻结 36 题。开发三题各三次，含两题跨轮，单臂共 42 次独立尝试、44 个预期 Run。语料逻辑 ID 只用于夹具映射。条件变化取消严格配对资格。历史 48 项不作控制组。

```mermaid
flowchart LR
  D[核验冻结文件] --> S[隔离建库与索引校验]
  S --> L[配置锁与费用闸门]
  L --> V[V1 开发基线]
  V --> H[仅切换历史机制]
  H --> E[仅增加编辑范围授权]
  E --> A[AQ-06 候选锁定与留出配对]
  G[独立金标] --> R[逐事实和产物复核]
  A --> R
```

`eval/final03/run_agents.py:45` 以下的真实 API、`budget_gate.py` 的保守预留机制可借鉴。不要覆盖 FINAL-03 固定目录与账本。新入口在部署模型前校验 schema 隔离、指纹和费用，采用逐次预留、失败留痕。未授权时只执行离线验证。详见[预算表与记录契约](../../../eval/aq02/README.md)。先录 V1 开发基线，再独立修改历史、编辑。仅复测受影响的开发项并保留对照。AQ-06 的留出基线若不能锁定同一模型，标为不可比。

### 2. 原生增量只在成功提交时产生

安装包 `pydantic_ai/run.py:1229–1276` 提供 AgentRunResult.new_messages()。实测 all/new 数为 3/3、6/3、10/3，固定结果回调只切换保存视图后第三轮收到 A B C。因框架处理相邻请求边界，不能按请求前列表长度自行切片，也不能靠比较文字去重。相同问题可在两个不同 Turn 合法出现。

```python
# 拟改 commit_result 的合规分支。外层保留原有 policy 省略路径。
messages = list(result.new_messages())
# 仍需验证本轮边界、逐项保留资格及完整调用配对。无法证明时省略整包。
```

- 保持 `product_stream.stream_product_run → runtime_service.commit_result → run_service → SessionApplicationService.commit_successful_turn_in_uow` 单事务，成功才产生消息、原生包及产物。业务消息单独判定。临时、外部、来源受限、未知派生的包沿用或收紧现有省略条件，禁用“只删几个 part”的过滤。
- 在 `session_model_history.py` 定义增量语义版本 2。写端与 Session 提交解码、落库用同一版本来源。限定为一次真实用户交换，调用 ID 与返回或合法重试逐一配对。不能证明当前输入、来源或边界时，按政策省略。保持已有摘要校验和成功提交幂等，旧重试先按旧持久化规范识别，不重写既有 Turn。
- 旧版 1 可保留原反序列化检查用于兼容和取证，但在模型历史选择时整包排除。无法可靠切分前缀，放弃旧包续聊收益换取不会带入重复或未知来源。既有业务转录仍独立展示，原包、旧身份与摘要不变。

### 3. 整轮预算与续问

```mermaid
sequenceDiagram
  participant R as Runtime
  participant DB as Session 和 Knowledge
  participant B as 预算预检
  participant M as 原生模型循环
  R->>DB: 校验 owner、会话、fence、冻结范围和历史
  DB-->>R: 完整可用组、最近轮合规引用线索
  R->>B: 固定输入与真实工具定义，按整组试算
  B-->>R: 锁定可容纳的最新连续后缀
  R->>DB: 仅登记所选依赖并重验授权
  R->>M: 事务外发送
  M->>DB: 新读取按当前权限与冻结版本执行
  M->>B: 每次发送前重算完整输入
  M-->>R: 原生结果与本轮增量
  R->>DB: fence 与来源复核，成功 Turn 原子提交
```

- `run_history.authorized_history` 复用顺序、摘要、版本、业务留存、精确版本读取和权限检查。通过 turn_sequence 识别空洞，包括最后一轮省略，不能把先过滤后的序列当作完整连续尾部。重叠协议调用 ID 也形成边界。仅候选组在本地暂存，未选来源不去污染本轮依赖。禁止以旧工具消息恢复旧 Run 的别名。
- 首请求在 `core_adapter.py` 准备好真实工具及输出 Schema 后，由 `request_budget.BudgetedModel._check` 使用同一可信计数器。先试必须输入，包含指令、用户输入、必要 Focus、工具、协议、预留和余量。复用 `select_complete_history` 的后缀规则，按真实请求重新试算，必要时整组退让。禁止简单累加各段 Token 作为最终预检。不得按原始消息条数从已经合并的请求中切片。先在原生请求组装前以完整历史组为单位筛选，实际请求仍由原生工具准备路径复核，使用稳定本轮用户边界或原生消息 part 身份保留当前请求。若适配器不能可靠证明边界，省略历史或安全失败。
- 首次发送前一次锁定所选组并调用 `register_selected_history`，在真实消息发送与账本登记之间不得发生二次扩选。后续不重新引入淘汰内容，不丢当前轮工具配对。已交付过的来源即便随后省略也继续参与动态授权和提交复验。必要内容过大或计数不可信则拒绝。模型请求期间不持数据库事务。
- 续问实验中 Citation 与 source_bound 转录存在，原生包按 policy 正确省略。**不改变原始留存条件**。仅对紧邻的成功轮，有合规可展示的已保留内部引用、唯一 Page/Revision、所有必要依赖仍获授权且命中本轮精确范围时，允许提供最小只读定位线索。复用 Citation → Evidence 和当前授权读取，不从旧正文猜测指代。该线索仅供重新读取，账本按非证据来源处理，不能直接绑定新 Citation。跨范围、撤权、删除、变化版本、外部引用、临时内容、混合不明依赖或多义均不注入。旧标题、旧回答、旧摘要、摘录及旧工具结果不作回退。

### 4. 同一份范围授权贯穿 UI、准入和候选

`knowledge-workspace.tsx:588` 提供打开页面与锚点。由 `session-panel.tsx` 在 Editing 模式显示范围，`agent-stream.ts` 同步传给准备请求及正式请求。新建显式解除活动页目标，保留只读 @。切页、变更选区或切换范围清除尚未使用的准备句柄，保护未保存草稿。当前 Run 不变，扩大范围必须明确重发。

|冻结值|必要依据|允许的候选生成入口|失败行为|
|---|---|---|---|
|selection|目标及非空有序段|apply_frozen_edit 仅 replace_text|越界、跨错版本或整页拒绝|
|cursor|目标及单一零宽位置|apply_frozen_edit 仅在锚点插入|不允许替换其他文字或整页|
|page_local|目标、无锚点、精确读过目标|replace_exact_page_text 唯一原文|找不到、跨不支持节点或歧义时要求重新圈选|
|whole|显式确认的目标、无锚点|整页 Markdown 或已计划的单目标章节组装|不能换目标、新建或绕过审阅|
|create|无目标、无锚点|草稿或已计划的新建章节|创建前须另行确认位置|

- `agent_runtime/runtime_api.py` 的 StartRunRequest 与 PrepareResearchRequest 同步增加可选范围。旧调用只按输入安全降级，有锚点依其种类，无目标无锚点为新建，有目标无锚点为 page_local。显式值矛盾一律拒绝。不能从“重写”等词推导权限。
- 在 `session_domain.SessionRunBasis` 保留标准化值，`session_service._prepare_workspace_basis_in_uow` 复用目标 Revision 和锚点校验，`run_service.admit` 冻结到输入 JSON 并派生允许能力。不能只放 capability_ids，因为 `research_plans.basis_digest` 明确排除该字段。准备、确认、快照和成功提交校验同一授权。同 submission 仅返回已有状态，不应用新参数。不同计划内容不能消费原句柄。
- `runtime_service.events`、`research_tools` 和 `tool_adapter` 复用同一能力矩阵。窄范围不得启用整篇章节构建或因计划隐藏精确工具。模型注册表只给合法动作。服务端在每个实际入口和组装后再校验冻结范围、目标、操作、来源与版本。局部路径只允许由 `editing_operations.apply_edit_operations` 从服务器原文复制派生。不能信任模型自称“局部”的完整 blocks，不能误拦局部操作得到的完整 Proposal。复查受影响范围外 Block、样式、引用、子树和正文保真。
- `_append_single_page_candidate` 后沿用成功 Turn 与 Proposal 审核。用户接受时仍须当前权限、目标 Revision CAS、事务和索引意图。只读工具不授予写权限。提交前失效、拒绝、取消、并发修改与重复接受均保留现有保护。

## Risks / Trade-offs

2026-12-12 用户确认 AQ-02 工程收口，并将原 3.5、4.5 所含真实模型定向对照移交 AQ-06。原模型未提供不可变构建号，现有基线仅具观察性，条件不足时不得称为严格配对或声称质量提升。详见任务表第 6 节和 `eval/aq02/CLOSURE.md`。原始评测、失败、成本及冻结标准不变。

- 旧包隔离可能缩短首轮续聊。保留业务记录与经授权重读，禁止回填旧模型正文。来源指代仍可能含糊，按澄清处理。
- 不同 Provider 的消息合并和计数行为有差异。对原生增量做协议对照，统计额外预检耗时。不能为节省调用跳过完整计数。
- 新范围改变旧客户端的整篇入口。先部署收紧的后端，再启用显式 UI，旧客户端不得静默扩大。用户确认的开销只针对范围改变。
- 数据集较小且合成，独立性限于分区与主题。用逐题差异和失败原文报告，不承诺通用准确率。

## Migration Plan

沿用现有正整数 serializer_version 和 Run 输入 JSON，无新表计划。旧行只读、不改变旧摘要。旧快照缺范围仅供历史查看，禁止恢复成具备全文权限的活动任务。停止新准入并排空活动 Run 后升级。验证 SQLite、隔离 PostgreSQL 与离线迁移历史样本。回退前停止新提交，旧适配器无法识别版本 2 时整包跳过。不得回退到会重新开放越界候选的可写服务，必要时保持 Editing 只读直到安全版本可用。
