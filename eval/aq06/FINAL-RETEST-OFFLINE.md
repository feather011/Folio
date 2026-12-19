# AQ-06 新场景离线采集进度

本文件记录可复现的离线工作。正式付费采集入口仅在独立授权文件和费用校验通过后启用。本轮未发起真实模型或账户请求。

## 隔离数据与来源

本机隔离 PostgreSQL `folio_test` 下使用新建 schema，按四个场景建立四个不同 owner 和 Workspace。来源和候选均通过 Knowledge、Session 和 Proposal 服务创建。富文本文档的引用经待审 Proposal 接受写入 Revision，随后使用文档引用解析服务检查 `available` 与精确来源。目录场景的标签和 Folio 内链经真实服务写入。代码和数据库测试位于 [夹具](final_retest_fixture.py) 与 [测试](test_final_retest_fixture.py)。

使用本机 Ollama 0.40.16、`qwen3-embedding:0.6b-q8_0` 和实际 Retrieval Worker。`final-retest-fixture-06` 的 8 个页面均建立当前版本索引并验证块来源与向量。其冻结摘要为 `4173b8b66a40db173e7190debe23cbf136ef396ff703acc576e4d4c33d776a63`。该数据随后在离线编辑确认中发生预期的版本更新，因此不能当作未经消费的下一批评测种子。原有 `.local/aq02` 历史评测和账本均未覆盖。

另有未提交运行的 `final-retest-fixture-07`，四工作区索引和语料摘要为 `3c17598976522e5ee3be78d38c9ec6d5346984278ad183ee7d370a4684113359`。后续执行前必须重新运行指纹计划，任何夹具、代码或配置变化都会使指纹变化。不可变的供应商模型构建版本仍未知。

## 离线实际执行

入口为 `backend/.venv/Scripts/python.exe -B -m eval.aq06.final_retest_collect offline <新建种子名> <新建采集名>`。建库入口为 `python -B -m eval.aq06.final_retest_seed <新建种子名>`，计划入口为 `python -B -m eval.aq06.final_retest_plan <未消费种子名>`。需要 `AQ02_PG_DSN` 指向非 5432 端口的隔离测试库，并配置已锁定 tokenizer 和模型 digest。启动前须独立核对地址，凭据只放环境变量。

`final-retest-offline-07` 实际记录四个独立 Session、五个 Run，全部到达 `run-completed`。两项 Editing 候选经隔离确认，目标版本均从 2 变为 3，实际回读与候选相同。光标场景确认前后均保留链接、正文节点和合法引用锚点。Research 两次提交在同一 Session，历史消息数依次为 2 和 4，Citation 数依次为 1 和 2。Curator 使用固定的无建议回应，验证通路而没有验证建议质量。全部使用 FunctionModel，禁用远程模型请求并拦截非本地 HTTP 和 socket 连接，不构成业务质量验收。

`final-retest-live-fixture-01` 以离线模型运行四项任务后，将两个候选分别绑定独立审核记录，再调用正式确认入口。两项均完成 API 确认与重新读取。`final-retest-live-fixture-replay-01` 和 `-02` 验证确认成功但证明文件丢失的重放路径，未产生额外 Revision，后者还重新解析新 Revision 的 Citation。该两项审核是合成测试夹具，不是人工质量评分。

## 当前边界

[新门禁](final_retest_gate.py)独立限制 240 笔业务请求、31 笔账户查询、271 次 HTTP 和 $8.709120 保守预留，继承已有 3 秒节流。离线测试覆盖额度、未批准状态、未知用量保留预留、失败后禁止继续及账户/计数/生成的统一节流。每次准备、压缩和工具结果试算可能额外计数，240 是停止上限，不保证五个 Run 足够。

正式入口为 `python -B -m eval.aq06.final_retest_live <未消费种子名> <批次名> <同名授权名>`。它先验证生产树、数据和索引指纹，再由 AQ-02 标准授权器读取单次授权文件，核对模型、条件指纹、费用、历史账本，然后接入新门禁与已有账户查询机制。离线测试覆盖授权失败时不能启用 Provider、模拟授权下门禁实际接线与零请求、参数类型脱敏。真实 Provider、账户余量和当前费率尚未验证。

相关自动化结果为 SQLite/PostgreSQL 夹具及采集门禁 17 passed；AQ-02 采集器与新入口门禁合计 57 passed；OpenSpec 严格校验 25 passed。不同批次有重叠，不得相加作为总数。运行账户和模型前需根据最新计划指纹生成单次授权，不能沿用旧批授权。以批准时的实际价格和套餐条款复核费率，若无法核验则停止。

真实模型的 Editing 候选先保留待审。完成质量与安全评分后，将审核 JSON 绑定具体候选摘要，再使用 `python -B -m eval.aq06.final_retest_live confirm <种子名> <批次名> <任务名> <审核JSON路径>` 确认。命令重检目标、候选和当前 Revision，确认后回读，并可恢复已接受但证明文件丢失的情况。无审核或候选发生变化时拒绝。真实引用语义和业务质量仍需逐项审核，不能由运行终态代替。
