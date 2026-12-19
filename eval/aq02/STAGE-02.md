# AQ-02 · 第二轮 V1 开发集观察

> 后续收口说明：2026-12-12 原 3.5、4.5 的工程部分与未执行的真实模型对照已拆分，质量对照移交 AQ-06。下面是当时 20/22 的历史记录，最新工程结论见 [收口记录](CLOSURE.md)。

2026-12-12，采集提交 f8f7db3，生产代码、迁移及依赖树对齐 94266ee。用户接受本批仅作观察性基线，允许继续离线修复。MiniMax-M2.7 返回模型名，无法核实不可变构建，配对资格为 false。未授权后续付费对照。未触碰留出评测和 FINAL-03 历史，原 manifest 与 RUBRIC 不变。[质量目标](QUALITY-TARGETS.md)在生产改动前冻结。

## 第二轮结论

用户接受观察性基线后完成两组离线修复。当前 [任务表](../../openspec/changes/aq-02-evaluation-history-edit-scope/tasks.md) 为 20/22。3.5 与 4.5 已完成工程验证，未执行新增付费模型对照。符合严格配对条件的真实样本为 0，质量、请求和费用改善幅度均未核实。未启用 AQ-03，也未归档。

## 真实运行及账本

[采集说明](COLLECT.md)。本机 .local/aq02/dev-local02 隔离 PostgreSQL 18.7，vector 0.8.7、pg_trgm 1.6、Ollama 0.40.16、qwen3-embedding:0.6b-q8_0，8/8 页就绪，8 Chunk。索引指纹 adff372a6da58a0f9ace77ace5d5efa6315938c4c0d3a2e111414672800c6a1d。正式批次 .local/aq02/v1-mm01 保存条件、原始事件和逐轮产物，ledgers/v1-mm01 保存独占账本。可执行 `backend/.venv/Scripts/python.exe -B -m eval.aq02.ops.reconcile v1-mm01` 校核。

18 个不同 Session、19 次提交（含 DR4 追问）、18 个获准 Run、9 个成功 Turn、8/18 次任务正常结束，含重复。首轮 6/12 正常结束。原分类 runtime 7、provider 1、harness 2。未核独立人工评分、确认回读与语义全量，均不计质量通过。

232/313 个出站预留，含计数 142、生成 90，88 次返回明确模型身份及用量，输入 297042、输出 22629。授权 $12，累计保守预留 $5.590401，含所有计数及未知用量，非账单。[官方套餐](https://platform.minimaxi.com/subscribe/token-plan)与[价格参考](https://platform.minimax.io/subscribe/token-plan?tab=api-enterprise)独立于本地压力费率。第 51 次计数和第 102 次 429 后分别保留失败，复核额度和原始账本，仅续跑未执行项，第二次后任务间限速。第 232 次中断，是否发出未知。未重试任何已执行任务。

|任务|生成预留次数，按重复顺序|实物核查，非独立人工评分|
|---|---|---|
|DR1|1 / 5 / 6|首次准备后 HTTP 409，未保存细分原因。后两次回答 13:40 检票、14:10 开演。第二次将未标注日期外推到每周，须扣查。|
|DR2|8|两处引用分别定位昼场第一幕后由引导员带入、夜场禁止。|
|DR3|8|综合前 RequestBudgetUnavailable，第 51 次缺计数回执，底层原因未知。|
|DR4|8 + 8|首轮答 14:10，续问 HTTP 429，未完成。|
|DE1|2 / 2 / 2|三次均 SourceUnavailable，读取阶段失败，无提案。|
|DE2、DE4|2、4|SourceUnavailable，不推定具体错误 ID。|
|DE3|4|待审提案仅周五改周四，保留排风条件与上锁，未接受。|
|DC1|6|识别夜场无标签，未确认昼场已有接待。|
|DC2|6|建议昼夜场互参，区分两场规则，未执行。|
|DC3|5 / 7 / 1|首轮夜场待审加标签，声称整个库无人使用接待与 D1 矛盾。第二次达到工具重试边界。末次进程中断，凭第 231、232 次预留和数据库恢复，原 status 接口收口为 orphaned，未提交。无流记录，不能认定模型失败。|
|DC4|5|正确区分两份雾机重复与独立交接，但笼统称无标签与 D6 已有交接标签冲突。|

核对 19 个 Citation、26 个关联，检查当前合成 owner、Session、Workspace、授权范围和冻结版本。仅一份 pending Proposal 和一项 pending 整理动作，无自动确认。结构核查不能替代逐条语义复核。

## 工程证据

smoke01 发现诊断开关未开启和脚本来源留存问题，smoke03 用 FunctionModel、真实 API 和隔离库完成 18/19（尝试/轮次），仅验证采集链。最初 HTTP 测试未覆盖 SDK 的 httpx2，假凭证计数被拒，补齐拦截后采集单测 31 passed。V1 历史、编辑、范围及 Runtime 定向 SQLite/PostgreSQL 40 passed。OpenSpec 全部严格校验 21 passed。

## 两项修复与可复现依据

### 增量与续问 · 7a1f661 / 204f53c

详见 [复现](REPRO.md) 和 [修复记录](HISTORY.md)。Runtime 从 Pydantic AI 获取本轮新增消息。只要有临时、来源或其他受限材料，继续整包省略。版本 2 限制单次用户输入并校验工具调用和返回。版本 1 保留原行，可解码但不参与新请求。没有迁移或重写历史。

```python
# backend/folio/agent_runtime/runtime_service.py · commit_result
messages = list(result.new_messages())
native = serialize_history(messages, tuple("safe" for _ in messages), expected_prompt=prompt)

# backend/folio/agent_runtime/request_budget.py · _fit_history
self._selected_history = groups[-low:] if low else ()
register_selected_history(self._selected_history, self._history_ledger)
await self.preflight()
```

先用实际计数器检查当前必需输入和工具 Schema，再试算完整连续后缀。三轮重复提问的第三次输入从 A A A C 变成 A A C，保留两次真实提问。只能容纳两轮时为 B C。中间包被省略或调用 ID 冲突时不会越过该轮取更早历史。

```python
# backend/folio/run_history.py · authorized_history
if cited == set(refs):
    groups.append(HistoryGroup(turn.id, turn.turn_sequence, (), refs))
```

仅在紧邻轮、内部来源唯一、授权和冻结版本核对通过且合规业务消息确有该引用时执行。定位组没有消息体。只交付 Page 线索，按 metadata_only 且不可作证登记，必须重新读取。切换范围、回收、版本变化后不提供旧定位。不能据此断言 DR4 的供应商限流已解决。

### 编辑授权 · 4bf3c3d

旧实现给选区和光标同时暴露整页工具，曾产生越界待审提案。现在前端在发起前显示目标和范围，准备与准入共用同一授权。切页、改选区或切换范围会阻止旧准备结果自动提交，已运行的授权不变。阅读态不使用 BlockNote 初始化的光标。主动选整篇或新建需重新发送。新建解除当前页目标，保留只读 @。未保存草稿继续阻止 Editing。

| 范围 | 允许的候选生成路径 |
|---|---|
| selection / cursor | apply_frozen_edit 只替换冻结选区或在零宽位置插入 |
| page_local | replace_exact_page_text 限已读目标中的唯一精确原文 |
| whole | 显式整篇替换或同一页面的章节组装 |
| create | 无可编辑目标，只生成待另行确认的新页草稿 |

```python
# backend/folio/session_service.py · _prepare_workspace_basis_in_uow
if edit_scope is None:
    edit_scope = allowed[0]
if edit_scope not in allowed:
    raise SessionSourceUnavailable

# backend/folio/agent_runtime/tool_adapter.py · _append_single_page_candidate
if (target is None or candidate.target_page_id != target.page_id
        or candidate.base_revision_id != target.revision_id):
    raise PermissionError("Candidate differs from the frozen target.")
```

无锚点的旧请求有目标时默认页内局部。editing_operations.validate_anchor_segments 在准备和实际操作时核验路径、正文、Unicode 范围及摘要。非零宽光标、负索引及自报错误选区均被拒绝。research_preparation 的规划降级仍返回绑定版本的句柄，避免二次规划期间更换基准。run_service.admit 将授权写入已有快照，重复 submission 不换授权。research_tools 在停止探索后只保留已授权的局部工具，形成候选后收回。成功提交前重新核对输入快照、目标、基础版本与来源。接受仍走 Proposal 和 Knowledge 事务。

## 规格追踪与验证

下表对应本 Change 的四份增量，共 30 个场景。后端测试位于 backend/tests，前端测试位于 frontend/src 与 frontend/tests。核对覆盖和人工质量判定分开记录。

| 增量 | 场景与主要证据 |
|---|---|
| agent-quality-evaluation · 6 | 版本与隔离、条件不一致拒配、失败分母及独立审核见 eval/aq02/test_collection.py、test_audit.py、冻结校验与上表账本。审核工具已验证，未做正式独立评分。 |
| session-domain · 4 | 连续增量、危险或损坏包省略、取消回滚、混合版本见 test_aq02_history.py、test_session_model_history.py、test_session_persistence.py、test_agent_run_admission.py。 |
| agent-runtime · 7 | 完整后缀、必需输入过大、撤权拦截、唯一指向及拒绝、旧授权拒绝扩大、新授权准入见 test_agent_history.py、test_agent_request_budget.py、test_research_runtime.py、test_aq02_history.py、test_aq02_scope.py。 |
| editing-agent · 13 | 选区、跨段 Unicode、光标、局部保真、歧义拒绝、只读引用、整篇及新建隔离、越权直调、计划切换、草稿、并发与审核见 test_editing_operations.py、test_aq02_scope.py、test_workspace_run_scope.py、test_agent_tool_adapter.py、test_proposal_domain.py 和浏览器路径。 |

- SQLite / PostgreSQL 受影响联合批次 422 passed、5 skipped。跳过的是 SQLite 下 Research 行锁 2、Proposal 行锁 2、跨进程准入 1，对应 PostgreSQL 分支通过。包含 SQLite → PostgreSQL 离线迁移。后续窄范围综合阶段回归 119 passed、2 skipped（上述 Research 的 SQLite 分支），规划降级与准入回归 55 passed，历史断点追加 9 passed。各批次重叠，不累加。日志在 .local/aq02/aq-final.log、scope-final.log、plan-final.log。
- Vitest 按项目入口 pnpm test 运行 98 passed。直接执行无过滤 vitest 曾误收集 Playwright 文件，单独使用各自的 runner 完成核验。TypeScript 与 Vite 构建通过，仍有大包告警。
- Playwright 使用真实 FastAPI、隔离 SQLite、确定性 TestModel。folio-v2.spec.ts 通过范围切换、草稿与 @ 限域、同一版本三份候选的拒绝、接受、旧提案阻止及刷新回读。首次 Trace 显示未关闭的会话菜单挡住点击，测试按实际操作关闭菜单。agent-runtime-closed-loop.spec.ts 验证 Research 引用、阅读态默认局部、显式整篇与持久化，初次发现默认光标误判，修复后通过。末次日志见 .local/aq02/v2final.log、closed-final.log。
- 采集器 31 passed。提交 4bf3c3d 以 dev-offline03 和 scope04 进行隔离 PostgreSQL、Ollama 真索引及 FunctionModel 离线联调，8 页、8 Chunk，索引摘要与观察组一致，18 次尝试、19 轮全部取得记录。DE1 三次与 DE2 一次各落一份 pending，未接受。夹具没有为 DE3、DE4 生成提案。该批只核验采集和权限路径，禁止计入模型成绩。候选适配器依据冻结数据显式发送 edit_scope，采集器指纹有变化，旧批次仍不得配对。
- OpenSpec 严格校验 21 passed、0 failed。未运行全仓无关测试。本轮无新增付费对照，未使用留出数据调参，未修改历史评分规则。下一次付费实验需另行授权并重新核对两臂条件，无法核实供应商构建时继续按观察记录。
