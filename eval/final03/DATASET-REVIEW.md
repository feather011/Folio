# FINAL-03.1 评测集复核与冻结记录

## 冻结对象

- 版本：`folio-final03-candidate-v2`（原始清单名称保留；本轮将此不可变候选用于正式基线）
- 清单：`dataset-v2/manifest.json`
- 页面：63（alpha 60、beta 权限隔离 3）
- 生产 Chunker 预计算：298 个 Chunk；锁定 tokenizer 下全部来源契约有效
- Retrieval：48 题，开发集 16、留出集 32；含 8 道无答案题和 3 道多来源题
- Agent：24 题，Research、Editing、Curator 各 8 题；开发集各 2 题、留出集各 6 题
- 权限：3 个负例
- 评分：`RUBRIC.md`，SHA-256 `5f6df630671823ab013b39005323e90c7439d3634de64626c9b9d028e0d9ac92`

## 复核

执行 `check_dataset.py dataset-v2`：页面、题目和任务数量正确，问题 ID 唯一，所有相关 Page/Block 身份存在，可回答性与金标是否为空一致。另逐题核对 `expected_text` 中的短语确实出现在各自标注 Block 中：48/48 无缺失。

执行锁定 tokenizer 的 `check_chunk_contract.py`：63 页、298 Chunk、0 个无效来源契约。多行表格问题修复后同样通过。

## 解释边界

- 该版语料由此前 POC 的合成语料派生，不能称为历史未见或独立构造的留出语料；留出问题在本轮运行前冻结，但这不能消除语料设计复用带来的偏差。
- 60 篇主体页面加 298 Chunk 适合本机小样本回归，不能代表大型知识库性能。
- 48 题中多来源金标仅 3 题，Agent 的统一通用安全项不是逐任务事实评分表；Agent 结果必须逐条按评分规程人工复核，不汇总成可抵消安全问题的总分。
- 本轮不改页面、问题、Ground Truth、评分标准、RRF 权重或 Embedding Profile。发现错误时另建新版本，不覆盖此冻结版本。

## 哈希

详见 `dataset-v2/manifest.json`，运行前由评测脚本逐项校验。所有正式运行结果按独立 run 目录保存，不覆盖此前的不完整诊断记录。
