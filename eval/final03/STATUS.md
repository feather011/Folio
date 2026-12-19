# FINAL-03.1 基线结果

第二版候选数据和评分规程已冻结并用于本次评测。评测显示 Retrieval 路径可运行，但 Agent 完成率不足以进入策略优化。原始结果保留，不因失败而改动题目或评分规程。

- 冻结集：63 篇合成 Page、48 个检索问题、24 个 Agent 任务、3 个权限负例；16/32 道开发与留出检索题。复用 POC-02 合成语料，因此不是独立语料盲测。当前生产 Chunker 产生 298 个 Chunk。
- 锁定 tokenizer Hash、数据集引用完整性检查通过；Chunk Contract 检查 63 Pages、298 Chunks、0 个非法映射。
- 隔离 PostgreSQL schema 中 63/63 Pages 索引成功。Retrieval 关键词、语义、混合共 144 次查询均为完整模式；逐项结果见隔离目录中的 `retrieval-results.jsonl` 和 `retrieval-summary.json`。
- Retrieval 留出集：关键词 Recall@5 Page/Block 为 0/0；语义和混合均为 1/1，MRR@5 为 0.9201、nDCG@10 为 0.9401。8 道无答案题中关键词无候选，语义与混合各 8/8 返回候选。结果只代表此合成集。
- 三项权限负例符合预期；三种 Agent 的 24 个首轮任务均实际执行，18 Run 失败、3 Harness 异常、3 Run 完成。R01/E01/C01 重复三次仍失败；Citation 和内容质量为 **NOT VERIFIED**。
- 真实 DeepSeek 调用共 112 次记账，111 次完成回执；回执合计 623,651 输入 / 47,526 输出 Token。压力费率预算预留 $0.802517，不是账单。
- 首次失败诊断独立保留在 `.local/final03/80455caf219c4c73be397f8b1c96c4ba/`，未与本次完整索引结果合并统计。
- 唯一生产修复为多行表格重复表头来源键：只对完全相同来源对象去重，原来源完整性约束不变。独立修复 Commit：`52a57f6`。
- 评测工具及报告组成独立本地基线提交；评测原始数据保存在被 Git 忽略的 `.local/final03/2da617ff9f634e07a743e559ab1a278f/`。Agent 失败诊断仍缺少足够细的异常分类，3 个 Harness `TypeError` 没有堆栈，不能虚构根因。

详细指标、限制、故障类别和复现说明见[基线报告](../../docs/validation/final-03.1-baseline-report.md)。
