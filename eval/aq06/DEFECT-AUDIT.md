# AQ-06 离线缺陷收口审计

**最终结论仍为开发集未通过。** [第二轮根因核查与修复前证据](#第二轮根因核查与修复前证据)和[修复结果与最后一次有限复验](#修复结果与最后一次有限复验)为本轮结论。下列第一轮仅记录初步探针。两个历史失败均缺原始参数，不能把另行发现的缺陷算作已修复历史失败。

## 第一轮离线探针（修复前）

2026-12-13。基于 `bdac878` 和已保存的合成评测记录。没有新模型请求，没有修改生产代码或冻结数据。本文的输入示例仅为确定性探针，不代表模型当时实际发送的参数。

### Editing 最终输出

- 历史 DE1-1 的事件位于 `.local/aq02/aq06-mm02/DE1-1/turn-1.json`。选区操作曾返回 `proposal_saved_for_review`，最终在 Pydantic AI `_run_output` 出现 `UnexpectedModelBehavior`，分类为 `validation=?.0.source_ids:tuple_type`。原始模型输出未保存，故错误形状、SDK 解析和供应商生成各自责任未知。
- [runtime_service.py](../../backend/folio/agent_runtime/runtime_service.py) 选择 `StructuredAnswer`，由 [final_output.py](../../backend/folio/agent_runtime/final_output.py) 要求每个引用包含 `anchor_key`、Unicode `offset_cp`、`source_ids` 和外部摘录。模型计算位置和引用集合，服务端仍通过 SourceLedger 验证来源与摘录。Proposal 候选及其依赖已经存在 `ToolDependencies`，无需模型重新生成候选 ID。它们并不自动证明回答中的事实受到支持。
- 确定性探针 `test_protocol_audit.py::test_editing_answer_requires_source_list_even_after_candidate_exists` 传入示例对象 `source_ids={"item":"s123"}`，得到同类 `tuple_type`。这是合法 Schema 对畸形输入的拒绝，不足以证明历史错误为确定性程序缺陷。
- Research 使用内联标记和服务端定位，Curator 对已有方案构造权威结果。Editing 可评估仅让模型选取实际引用别名，再由服务端计算位置的方案，但外部精确摘录、未知来源拒绝和模型选择证据责任必须保留。当前证据不足以直接替换输出协议或自动推导引用。
- 成功链路为输出 Schema → 来源验证 → `commit_result` → 成功 Turn、Evidence、Citation 与 Proposal 的联合事务 → 真实成功后发送完成事件。失败后的内存候选不会单独持久化。不能将工具暂存当成事务提交。

### Editing 光标

- DE2 的日志显示首次读页、浏览、两次 `apply_frozen_edit`，第二次在 Pydantic AI 工具重试边界失败。原始参数和纠错正文未留存，因此哪次调用为何被拒仍未知。
- [tool_adapter.py](../../backend/folio/agent_runtime/tool_adapter.py) 的模型参数是 `operation_kind`、可选 `replacement_text`、`replacement_blocks` 和 `source_ids`。Page、Revision 和 Unicode 锚点由服务端冻结，不要求模型重填。块插入仍要求模型提供 BlockNote 对象。代码通过 `EditOperation` 校验操作形态，再按冻结锚点构建完整候选并重新核验来源。
- `test_cursor_rejects_text_operation_without_replacement` 用冻结零宽锚点确定性验证缺少文本的 replace 被拒。拒绝属于预期规则，不能说明历史 DE2 使用了这一输入。文本续写能在现有 `replace_text` 路径工作；如未来要减少操作类型和块结构负担，须同时覆盖插入新块及原有样式、选区、权限和 CAS，不应只把所有续写硬编码为文本。

### Research 续问

DR4 第二轮有 19 次工具启动。按已保存调用名依次为浏览一次、关键词搜索两次、语义搜索一次、读页五次、证据候选十次，其中四次返回重试。模型参数及正文工具返回经过脱敏，无法判断五次阅读是否重复同一页，也无法判断四次纠正的具体参数，更不能把全部证据候选称为重复。

原始 Citation 回读证实第二轮引用了 D1、D2、D5、D8，用户原本追问昼场。D1 的现时授权重检有必要，但这些 Citation 不能逐一对应到某次读页调用。[core_adapter.py](../../backend/folio/agent_runtime/core_adapter.py) 在请求前复验来源。现有证据不足以安全删除某次调用。

### Curator 结构事实

[curator_inspection.py](../../backend/folio/curator_inspection.py) 将无标签及范围内无有效链接作为负向 finding 生成。[tool_adapter.py](../../backend/folio/agent_runtime/tool_adapter.py) 返回结构化巡检结果，作为仅元数据来源。正向标签名称不在上述 finding 中。DC2 模型实际说两页均无标签，D1 实际已有“接待”，此前审核通过冻结数据及数据库核对。不能仅凭日志证明模型看到过正确正向标签。

[product_stream.py](../../backend/folio/agent_runtime/product_stream.py) 已将有界巡检结果单独发送到前端。复用它展示权威发现、避免模型把推断和巡检事实混为一体是可评估方向，但正向标签读取、范围、分页和旧历史显示需要单独验证。模型语义建议仍需依据内容和当前权限，不能把元数据升级为正文证据。

### 验证与有限复验

- `PYTHONPATH=backend backend/.venv/Scripts/python.exe -B -m pytest -q eval/aq06/test_protocol_audit.py`，2 passed。测试为两种合成拒绝场景，不是历史原始参数回放。
- `backend/.venv/Scripts/python.exe -X utf8 -B -m pytest -q backend/tests/test_editing_operations.py backend/tests/test_aq02_scope.py backend/tests/test_curator_inspection.py backend/tests/test_curator_coverage.py`，50 passed、22 skipped。跳过项尚未逐项复核，不能当作 PostgreSQL 覆盖。
- 没有可在保留现有证据与权限契约下明确证明的确定性修复，生产代码未修改。模型输出形状的系统性简化属于后续方案，不能凭一个未知原始输入直接实施。
- 最后一次有限复验建议先使用新的隔离开发场景，固定选区、零宽光标和结构标签，录制可公开的合成工具参数、类型错误分类、最终提交及前后状态。以 FunctionModel 先验证完整调用链和拒绝路径，再按用户另行授权的 Provider 与费用，对普通选区、光标续写、来源绑定续问和有正向标签的巡检做少量独立运行。逐条核查引用支持与保真；不要用这些样本替换冻结评测结果。历史 IR07、DE1 和 DE2 缺失的具体参数继续标未知。
- 交付结论维持 AQ-06 开发集未通过及独立审核未完成。结果详见 [DEV-MM02.md](DEV-MM02.md)，留出集仍封存。

## 第二轮根因核查与修复前证据

2026-12-13。以上第一轮结论保留作时间记录。本轮以 `c3c23b8` 开始，生产目录与锁定的 `87ad27e` 无差异。以下复现只使用新合成数据、FunctionModel、实际 Runtime 和隔离数据库。历史依据为本机 `.local/aq02/aq06-mm02/{任务}-1/turn-{轮次}.json`，脱敏记录无法还原原始工具参数。

### DE1-1 的失败点与另行证实的证据资格缺陷

历史准备 1 次。执行第 1 次读页，第 2 次证据工具要求纠正，同轮锚点编辑返回候选暂存，第 3 次证据候选成功，末两次到输出边界。Pydantic AI 2.77.0 的 `_run_output` 最终报告 `?.0.source_ids:tuple_type`。问号来自脱敏，不能逆推出 JSON。DE1-1 与 DE2-1 均无正式成功 Turn、Proposal、Evidence 或 Citation。

`runtime_service` 选用 [StructuredAnswer](../../backend/folio/agent_runtime/final_output.py#L71)。实际输出工具的 `$defs.AnswerCitation.properties.source_ids.type` 是 `array`。Python tuple 接受 JSON 数组。模型只需提交 text，可选 citations。每处引用必须提供唯一锚点、码点位置和 1–64 个来源。外部来源另验精确摘录。候选 ID、依赖清单、审核状态均不在答案 Schema 中。

在隔离库上通过真实输出工具提交同一选区操作后，将 `source_ids` 设为合成对象 `{"item":"<本轮别名>"}`，连续两次触发同类错误，整轮失败且没有候选或消息。换为 `["<本轮别名>"]` 并确实读取目标时，一条待审 Proposal 和一条引用共同提交，原页未改。测试只证明拒绝路径正常，无法确认历史错误发生在生成、传输还是解析层。不能将对象猜成数组。

**确定性缺陷 A**。旧 [runtime_service](../../backend/folio/agent_runtime/runtime_service.py#L210) 给选区或零宽光标目标直接登记整页证据，并要求最终答复引用该别名。[_apply_anchored_edit](../../backend/folio/agent_runtime/tool_adapter.py#L870) 再次把仅供服务端校验的读取登记为可引用。两者都不能证明正文已交付给模型。实测不调用读页工具、只引用指令中的目标别名，就能落库两条消息和一条整页 Citation。SQLite 与 PostgreSQL × 两种范围，四个拒绝断言全部红灯。此缺陷与历史类型错误没有已证实的因果关系。

```python
# 修复前，编辑依赖被当作已交付正文
granularity="page", evidence_eligible=True
```

应保留冻结目标和依赖复验，移除强制引用，事实引用继续由模型选取实际交付的来源。Research 的内联解析可以计算位置，Curator 的回执可复用已选证据，但 Editing 的依赖不等于对某个事实的支持。不能从全部依赖自动生成引用。沿用 [core_adapter](../../backend/folio/agent_runtime/core_adapter.py) 校验别名、[resolve_answer_citations](../../backend/folio/agent_runtime/final_output.py#L273) 验证资格、[commit_result](../../backend/folio/agent_runtime/runtime_service.py) 和 [run_service](../../backend/folio/run_service.py) 成功事务。

### DE2 的拒绝边界与光标无损性

一次准备，执行时先读页和浏览，后两次调用同一编辑工具。SDK 的 `_raw_execute` 在处理 ModelRetry 时触发 `_check_max_retries`。可以定位到工具要求纠正，不能认定缺少某个字段。直接编辑保留一次纠正。工具从冻结范围取得目标、版本和锚点，模型只选操作和内容，可选来源。普通续写用零宽 replace_text，不需要整段 BlockNote。插块必须是单光标和非空块列表。

**确定性缺陷 B**。[光标插块](../../backend/folio/agent_runtime/editing_operations.py#L316) 计算了前后全部节点，却用当前文字节点的 prefix/suffix 判断是否需要尾块。在有不同样式的三个相邻节点 L、AB、R 中向中间节点的偏移 0、1、2 插入 +，原实现分别生成 `+ | ABR`、`LA | + | BR`、`LAB | +`。首尾分别丢 L 或 R。应按完整前后节点分割。DE2 的 D6 锚点位于单文字节点末端，该探针不能解释历史失败。

另有一个可检验的不一致。[EditOperation](../../backend/folio/agent_runtime/editing_operations.py#L92) 禁止同时提供文本和块，但适配器在插块时把文本直接改成 None。需先通过真实工具验证是否能静默丢弃输入，再决定修复。禁止扩大可用操作或自动补写缺失参数。

### DR4 的调用归因

首轮两次检索、读页一次、两次暂存证据含一次纠正。历史包因策略省略，来源记录 8 条，四个引用涉及三页。[run_history](../../backend/folio/run_history.py#L80) 的续问指针只接受唯一页版且引用集合一致的情况。不能假定上轮回答、工具正文或唯一目标指针已被注入。

|续问生成轮次|可确认的调用|
|---|---|
|1|浏览、关键词|
|2|读页 4 次|
|3|暂存证据 4 次|
|4|语义检索、读页|
|5|无业务工具启动记录|
|6|暂存证据 2 次|
|7|关键词|
|8|暂存证据 4 次全部要求纠正|
|9|最终回答|

第二轮 19/20 次工具启动。估算输入从 1,702 增至 7,941。四次纠正均为候选工具返回的重试类别，未存拒绝参数。读页路径有 [操作键去重](../../backend/folio/agent_runtime/research_tools.py)，不能据五次启动判定重复读同页。六次成功暂存与最终四个页级和四个片段级证据的粒度、去重及引用途径不同。D1 需本轮有效证据，未必需一次额外整页读取。夜场、换票、寄存内容偏离追问，但缺查询实参，无法安全归因到某个搜索。主答案正确，续问 14/17 断言有据，5/5 近邻引用有据。保留原评分和授权复验，不删工具、不改历史。

### DC2 的事实与建议边界

浏览、巡检、三次读页、比较和建议。覆盖记录为结构 3/3、全文 3、节选 2，不相加。[巡检服务](../../backend/folio/curator_inspection.py) 对 D2 和 D8 产生无标签事实，D1 已有“接待”。孤立检查仅针对范围内有效链接。浏览与读页没有交付完整正向标签表。不能把本页未列入某类 finding 解释成无标签，尤其不能在截断或部分扫描时作此推断。

[finish_curator_answer](../../backend/folio/agent_runtime/final_output.py#L135) 复用建议摘要和已选来源，错误已出现在建议的事实陈述中。D1/D2 身份合法不证明“两页均无标签”。[结构面板](../../frontend/src/curator-report.tsx) 可复用 [现有事件](../../backend/folio/agent_runtime/product_stream.py) 的具体 finding、扫描范围和完成度，[关系地图](../../frontend/src/curator-relationships.tsx) 只在有对应数据时呈现具体关系。保留模型对建议的解释，不从文字反推标签、不把巡检当正文。未发现服务端把 D1 标签改为空的证据，不改 Curator 生产逻辑。

本轮仅处理上述可复现的 Editing 边界，所有历史评分、费用、失败及未执行项保持原样。

## 修复结果与最后一次有限复验

先提交根因记录 `eb1dc19`，再按三个可单独验证的缺陷提交修复。现有 [AQ-02 冻结编辑范围](../../openspec/changes/aq-02-evaluation-history-edit-scope/specs/editing-agent/spec.md) 和 [AQ-03 证据交付规则](../../openspec/changes/aq-03-source-context-engineering/specs/agent-runtime/spec.md) 继续生效。没有更改工具权限、模型、请求限制、重试上限、确认流程或业务事务。

|变更|修复前|修复后与证据|
|---|---|---|
|`3b1289c` 依赖与引用|指令要求引用编辑目标。目标登记及服务端私有读页均授予整页证据资格|两处保留正式依赖并设 `evidence_eligible=False`。选区与光标的真实别名即使已知也不能单独支撑 Citation。纯状态回执省略引用，照旧不将无引用的摘要落库。实际读页得到的合格别名仍可用。修前 5 个拒绝断言失败，修后所选输出、账本和工具测试 60 项通过|
|`72371a9` 相邻内容|当前文本叶子恰在开头或末尾时，插块覆盖左侧链接或右侧文档引用|按整段节点集合分割。测试覆盖 Unicode 节点 0、1、2 三个位置，核对链接、Citation ID、格式、块属性、ID 唯一性和原输入不变，两个端点由失败转为通过|
|`a934730` 操作互斥|插块和文本同时出现时适配器丢弃文本，真实接口能读回错误的两块候选|两字段原样交给已有领域校验器，冲突时只反馈约束。模型可在原有一次纠正内改为合法文本续写，读回一块、原文完整、版本仍为 2、状态 pending。再次混传则失败，无消息或候选。这一行为已在两种数据库得到验证。和上行合计 7 项专项通过|

### 关键协议

[Runtime 目标登记](../../backend/folio/agent_runtime/runtime_service.py#L210) → [冻结工具](../../backend/folio/agent_runtime/tool_adapter.py#L821) → 准入范围、冻结 Revision 复验 → [操作校验与副本构建](../../backend/folio/agent_runtime/editing_operations.py#L255) → 内存候选 → 输出及来源验证 → 成功 Turn 联合提交。用户确认前无 Knowledge 写入。

```python
# 目标身份仍参与来源依赖、撤权与版本检查。仅正文交付产生可引用来源。
ledger.register_formal(
    origin="tool", page_id=target.page_id, revision_id=target.revision_id,
    granularity="page", evidence_eligible=False,
)
# 现有操作校验器统一处理互斥，无需适配器猜测或丢掉其中一个值。
operation = EditOperation(
    anchor=anchor, kind=operation_kind, replacement_text=replacement_text,
    replacement_blocks=tuple(replacement_blocks) if replacement_blocks is not None else None,
)
```

- 状态回执原来被要求附目标来源。现在可仅返回 `{"text":"修改建议待审核。"}`。当前 Schema 仍允许 `citations`，事实性引用必须使用真实读取结果和有效位置。不得把候选依赖列表当作答案引用。不会从缺失字段、自然语言或对象恢复来源。
- 模型的四个操作字段不变。文本例为 `{"operation_kind":"replace_text","replacement_text":"续写"}`。插块例为 `{"operation_kind":"insert_blocks","replacement_blocks":[{"id":"p","type":"paragraph","props":{},"content":[],"children":[]}]}`。目标页、版本、偏移、原文 Hash 和持久化块 ID 仍由服务端控制。已知的额外负担是模型仍需构造块结构，可选 `source_ids` 仍需校验，省略它不影响服务端自动计算依赖。
- DR4 第 8 次生成开始时仍在探索，最后一条纠正的诊断阶段为综合，第 9 次生成时已进入综合。不能把四次纠正都归为停止后调用。候选工具对未登记、非正式、未交付或不可保留来源均可请求纠正，脱敏类别不足以区分。临近工具上限与输入超限是两件事。没有确认程序重复派发的证据。
- DC2 可直接在已有巡检卡展示可核查的负向发现，已有关系地图可对照当前标签及已存链接。关系地图的当前值不能倒推历史 Run。原巡检不提供全量正向标签，不能用补写标签、从未命中推导正向事实或自动改写建议来通过验收。

### 最终代码验证

[FunctionModel 集成用例](../../backend/tests/test_editing_output_contract.py) 禁止真实模型请求，对比真实输出工具 Schema、合法与错误参数、重试到达上限、候选读回和原页。工具纠正从 SDK 2.77.0 的 `ToolReturnPart(outcome="retried")` 读取。开发中测试曾误查旧 RetryPromptPart，改为实际 SDK 事件后继续校验只纠正一次、包含约束字段且不回显正文。另见[光标结构用例](../../backend/tests/test_editing_operations.py#L158)及[服务端读取的资格检查](../../backend/tests/test_agent_tool_adapter.py#L1721)。

- 后端一次定向回归 **295 passed / 6 skipped**（164.40 秒）。使用项目 venv、隔离 SQLite 与真实 PostgreSQL 测试 schema。跳过为 SQLite 的两项 Proposal 行锁测试及四项 Research 普通/深度与删除竞争测试，对应 PostgreSQL 分支通过。两项 Proposal 锁测试按既有夹具使用旧集成 schema，不能扩大解释为全量当前版本并发验收。
- 可复跑的 14 个模块为 `backend/tests/test_<名称>.py`，使用 `python -B -m pytest -q --tb=short -rs`，名称如下。
  `editing_operations editing_output_contract agent_final_output agent_source_ledger agent_tool_registry agent_tool_adapter agent_runtime_service aq02_history aq02_scope proposal_domain proposal_api research_runtime curator_inspection curator_coverage`。
- [评测离线探针](test_protocol_audit.py) 2 passed。OpenSpec 全部严格校验 25 passed。上述 60 项及 7 项已在定向回归中覆盖，不累加。未执行全仓、浏览器、实时 Provider 或留出评测。新增付费请求 0，费用 0。未修改原始账本、原始候选、评分、冻结集或 OpenSpec 任务勾选。

### 最后一次有限复验建议（本轮未执行）

仅在另获费用授权后，固定修复 SHA、官方 MiniMax-M2.7、现有预算和节流、相同索引与隔离数据。新增四个非留出合成场景，分别独立建会话，固定一次性日程，共 **4 次任务、5 个预期 Run**。不覆盖历史、不追加失败重跑、不计入冻结分母。若未授权、额度不足或有未知回执，停止出站。模型构建不可核实时只作观察。

|场景|核对内容与否决条件|
|---|---|
|局部润色|保持数字、时间、条件和否定，只改选区，状态回执不得伪造引用。检查候选的目标和基准版本，确认前后分别读回|
|多样式段落中续写|用真实光标紧邻链接或文档引用，检查新增内容、两侧节点和原引用。确认前必须无改写，确认后应只多一个版本。若模型选文本路径，不计作真实插块验证|
|双轮问答|新资料含多个近似时间条件，第二轮仅追问前述对象。核查当轮授权、事实及引用、外围扩写、工具次数和拒绝类别。多义时允许明确澄清，不可编造|
|互参建议|已知标签、无标签和既有链接并存。分别核对结构事实和语义理由，无操作授权不得变更。把有标签说成无标签或虚报执行即失败|

复验只记合成参数形状、别名是否属本轮、拒绝类别、阶段和工具配对、成功提交与确认读回，避免采集密钥、整段模型输入或用户正文。Codex 初评与独立人工审核分列。任何基本任务失败先交证据，不展开新一轮优化。即使全部通过，也只验证上述新场景，不能补算 DE1、DE2 或 DC3-3。

**交付建议**：修复可进入候选评审，暂不正式交付或归档。维持[原联合开发集](DEV-MM02.md)首轮 3/12、含重复 6/18、DR1 3/3、DE1 0/3、DC3 2/3（第三次未执行）。DE4、DC2 的否决、DR4 外推及未核实的原始失败原因仍在。真实质量、独立人工审核和留出义务保持未完成。
