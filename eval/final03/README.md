# FINAL-03.1 质量评测

本目录是独立评测工具，不属于生产 Agent。数据仅含合成内容。首次执行 `python build_dataset.py` 生成冻结数据、题目及 SHA-256 清单；存在清单时拒绝覆盖。评测运行之前应独立审阅题目与金标，并将数据和清单纳入版本控制。不得在运行后调整金标以改善分数。

数据集分为 development 和 holdout；holdout 不用于调参。结果应记录每题原始排序、运行配置与失败，不把缺失的答案当作通过。评测使用隔离 PostgreSQL 与真实 Ollama、DeepSeek，禁止连接真实用户数据库。用户授权的真实模型调用须设置请求数及费用上限。

`dataset-v2` 是历史基线，包含继承的 POC 合成语料；`independent-v1` 是另行编写的园艺主题留出集，尚未用于正式查询或模型评测。设置 `FINAL03_DATASET=independent-v1` 后，`seed_isolated.py`、`run_retrieval.py` 与 `run_agents.py` 选择该数据集；未设置时仍选择原基线。评测入口验证 schema 元数据中的版本和完整数据 Hash，避免把一套题误用于另一套索引。种子、评测结果均位于独立 schema 和 `.local/final03/`，不覆盖原始结果。

独立集、评分规程和补充人工评分说明的冻结记录分别为 `independent-v1/manifest.json` 与 `review-guide.lock.json`。各 `.json` 的原始字节受本目录 `.gitattributes` 保护，不能通过编辑金标或重置冻结记录迎合结果。独立集仅在策略冻结后进行最终复验。

`api_keyword_experiment.py` 只针对原基线的开发题和单独的开发负例，在当前进程内比较实验排序与产品路径，不修改产品 SQL；实验实现及其局限见 [诊断报告](../../docs/validation/final-03.2d-report.md)。实验不能用于留出集调参。真实模型费用预算按所有 FINAL-03 隔离运行的预留总额累计，当前工具假设串行执行；没有并发跨进程预算锁。
