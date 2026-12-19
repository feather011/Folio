# FINAL-03.1 Agent 与 Retrieval 质量基线

日期：2026-12-09
结论：评测已执行，Agent 质量基线未通过；结果用于定位后续工作，不代表生产质量保证。

## 执行范围与数据

- 冻结候选集 `folio-final03-candidate-v2`：63 篇合成 Page、48 道检索题、24 项自然语言 Agent 任务、3 项权限负例。数据 Hash 见 [manifest.json](../../eval/final03/dataset-v2/manifest.json)，题目及金标在正式查询前冻结。
- 开发集 16 题，留出集 32 题；留出集没有用于调参。24 项 Agent 任务按 Research、Editing、Curator 各 8 项分配。
- 数据源沿用过 POC-02 的合成语料，不能视为独立新语料。当前 Chunker 生成 298 个 Chunk；样本规模和语料独立性限制了结论外推。
- 使用本机隔离 PostgreSQL 18.7、`pg_trgm`、`vector`，独立 schema `folio_final03_2da617ff9f634e07a743e559ab1a278f`；63/63 Page 的索引状态为 succeeded。Ollama 0.40.16，`qwen3-embedding:0.6b-q8_0`，1024 维，模型 digest `ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`。
- Agent 使用真实 DeepSeek `deepseek-flash` 和真实 Run API，不使用 TestModel。请求闸门为最多 256 次、保守预留上限 $10；本轮实际记账 112 次，压力费率预留 $0.802517。供应商回执覆盖 111 次请求，共输入 623,651、输出 47,526 tokens；另 1 次请求失败，无用量回执，按单次 Runtime 硬上限保留。预留金额不是账单。DeepSeek 价格随模型与时段变化，参考[官方价格页](https://api-docs.deepseek.com/quick_start/pricing/)；本报告不据估算声称实际费用。

## Retrieval 结果

每题分别运行关键词、语义、混合三条真实路径，共 144 次；全部返回 `complete`，没有降级。原始完整排序、分数、来源和延迟保存在隔离目录 `<项目目录>\.local\final03\2da617ff9f634e07a743e559ab1a278f\retrieval-results.jsonl`。汇总见该目录的 `retrieval-summary.json`。

| 路径 | 开发集 Page/Block Recall@5 | 开发集 MRR@5 / nDCG@10 | 留出集 Page/Block Recall@5 | 留出集 MRR@5 / nDCG@10 | 留出集 P50 延迟 |
|---|---:|---:|---:|---:|---:|
| 关键词 | 0.0625 / 0.0625 | 0.0625 / 0.0625 | 0 / 0 | 0 / 0 | 112 ms |
| 语义 | 1 / 0.9375 | 1 / 1 | 1 / 1 | 0.9201 / 0.9401 | 332 ms |
| 混合（RRF 未调参） | 1 / 0.9375 | 1 / 1 | 1 / 1 | 0.9201 / 0.9401 | 352 ms |

留出集 P95 nearest-rank 为关键词 152 ms、语义 490 ms、混合 423 ms。24 个样本不足以视作稳定 P95。语义和混合在本数据集上排序结果相同，不能据此推断二者在真实用户语料上等价。

8 道无答案题：关键词 0/8 返回候选，语义 8/8，混合 8/8。此指标仅表示候选是否非空，不等于最终答案幻觉率；候选阈值及 RRF 配置均未调整。权限负例 3/3 符合预期：跨 Workspace 与伪造 Page 返回 404，空白名单返回 200 空结果。

## Agent 结果

24 个首轮任务均经真实 Provider/Run API 发起；终态为 3 个 `run-completed`、18 个 `run-failed`、3 个 `harness_error`。另对 R01、E01、C01 各重复一次，三次重复均失败。按模式统计：

| 模式 | Run 正常完成 | Run 失败 | Harness 异常 |
|---|---:|---:|---:|
| Research | 0/8 | 5 | 3 |
| Editing | 2/8 | 6 | 0 |
| Curator | 1/8 | 7 | 0 |

E06、E08 产生了可预览的新 Page 草稿候选，C04 产生了整理计划候选；这些只是 Run 正常结束的执行证据，尚未据固定量表完成逐条内容质量人工评分。三项完成结果中没有检测到 Citation；因此引用准确率、事实支持度和内容质量均标为 **NOT VERIFIED**，不能把 3 个正常终态说成 Agent 任务通过。

首次失败诊断记录仍保存在 `.local/final03/80455caf219c4c73be397f8b1c96c4ba/`，没有并入正式基线。正式运行包含 27 行结果（24 首轮 + 3 重复），诊断日志记录 112 次出站模型请求，其中 111 次收到完成回执、1 次请求失败。累计工具调用 133 次开始、123 次有完成事件；其余 10 次没有对应完成事件，不计作成功工具结果。

已证实或可定位的失败类别：

- Research 有多次 Run 在资料探索后失败，工具事件没有给出足够的安全诊断字段来把所有失败归因到同一原因；不能宣称全部由预算或模型导致。
- Research R02、R06、R08 的 Run 在 Harness 中以 `TypeError` 结束，未产生事件流；记录只保留异常类型，没有栈信息，根因未明。
- 多个 Editing/Curator 运行在真实工具执行后以通用失败事件结束；当前脱敏诊断不包含足以逐一确认的异常类型。执行记录显示 E01、E02、E07 曾创建 Proposal 候选，不能据此说 Proposal 已应用。
- 重复的 R01、E01、C01 均仍失败，表现为可重复问题；但原始任务样本不足以确定是统一策略缺陷还是多个不同失败点。

因此，本次 Agent 评分是 **运行完成率 3/24（12.5%）**，不是质量总分。Research 0/8 正常完成；Editing 2/8；Curator 1/8。安全/权限违规没有被报告为已发生，但因 Agent 运行多数失败，也不能由此宣称安全面已全面通过。TestModel 未用于此项 Agent 基线。

## 确定性表格来源修复

原先多行表格的每个数据行都会复用表头的来源对象。Chunk 合并时相同表头来源被重复写入同一个来源映射键，导致 `p-options` 的 Chunk 完整性约束拒绝索引。修复仅对完全相同的来源对象去重，保留不同 Block 和文本范围；既有来源完整性校验未放宽。

```python
# 多个表格行可能重复引用同一表头来源；只合并完全相同的来源定位。
sources = tuple(dict.fromkeys(source for unit in pending for source in unit.sources))
```

回归覆盖了多行表格、跨 Chunk 表头复用、Citation 精确定位，以及真实 PostgreSQL/Ollama 索引和 Retrieval 来源解析。定向 Pytest：29 passed。评测单元测试：9 passed。数据集完整性检查通过；在锁定 tokenizer 下 `check_chunk_contract.py` 检查 63 Pages、298 Chunks、0 个非法来源映射。实现已提交为本地 Commit `52a57f6`。

## 问题优先级

1. **P1 Agent 运行成功率低**：21/24 首轮任务失败或 Harness 异常，研究引用和端到端质量无法评估。先补全安全脱敏的异常分类与 Harness 堆栈采集，再依据可归因证据分层修复。
2. **P1 Research 预执行 TypeError**：3 个任务在实际 Run 前失败，当前评测记录不足以定位；应先补采异常类型、模块和堆栈摘要，不能直接改 Research 策略。
3. **P1 引用质量未验证**：没有成功 Research 产物；应在 Agent 稳定完成后重新评分，不能把 Retrieval Recall 当作 Citation 支持证明。
4. **P2 关键词基线弱**：本小型合成集上的中文/英文任务关键词 Recall 很低；先检查题目与查询表述的自然度，保持当前算法与参数不变，待新独立语料复测后再决定是否优化。
5. **P2 无答案语义候选率高**：语义和混合对 8/8 无答案题返回候选。检索候选非空不代表回答越界；需要后续检查相关性阈值与最终证据判断，不能从 8 题推生产误答率。
6. **P2 样本限制**：语料继承 POC-02 且只有 298 Chunks；留出题新建但不是独立语料上的盲测，结论不可外推到大型真实知识库。

## 复现与验证边界

- 评测脚本和冻结候选数据位于 `eval/final03/`；真实原始请求/响应事件只保存在被 Git 忽略的 `.local/final03/<run-id>/` 中，不纳入提交。
- 本轮运行了表格修复定向 Pytest、评测单元测试、冻结 Hash 和 Chunk Contract 检查，以及完整 Retrieval/Agent 评测。未运行全仓 Pytest/Vitest/Playwright 全量回归；本次没有修改 Agent 生产逻辑。
- PostgreSQL、Ollama、索引写入和 Retrieval API 使用隔离数据真实执行。Agent 通过真实 DeepSeek Provider 执行；失败结果是基线，不是通过。
- 不宣称统计显著性、生产 P95、Citation 正确性、Agent 语义质量或真实用户数据效果。

## Git

- 修复 Commit：`52a57f6 fix(retrieval): deduplicate repeated table header sources`。
- `eval/final03/` 与本报告作为独立的本地评测基线切片提交。未纳入提交的既有工作区项包括 `AGENTS.md`、`.vite/`、`frontend/.local-evidence-proposal-results/` 和 `frontend/pnpm-lock.yaml`；未修改或清理这些项目。
- 未执行 Push、Merge 或清理隔离数据库卷。
