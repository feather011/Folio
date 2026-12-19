# FINAL-03.1 阶段记录：索引不完整，正式基线未完成

## 运行环境

- 独立 PostgreSQL schema `folio_final03_80455caf219c4c73be397f8b1c96c4ba`，PostgreSQL 18.7；`pg_trgm` 与 `vector` 已核验。
- Ollama `qwen3-embedding:0.6b-q8_0`，1024 维，digest `ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`。
- 生成模型为真实 `deepseek-flash`，联网工具关闭，数据为合成笔记。价格来源：[DeepSeek 官方价格](https://api-docs.deepseek.com/quick_start/pricing.md)，按 2026-12-09 查询所得峰时无缓存价格估算，非账单金额。
- 模型请求预算上限 256 次与 10 美元保守预留；每请求预留 96000 输入、8192 输出 tokens，估算单价分别为每百万 tokens 1 美元与 3 美元。每次出站调用前记账，SDK 内部重试关闭。

## 真实结果

- 63 个页面，62 个索引就绪。多行表格产生重复来源键，导致 `p-options` 索引失败。`check_chunk_contract.py` 可重现；`retrieval_chunker.py` 表格各行携带表头来源，合并时重复；`retrieval_store.py::_validate_chunk` 拒绝重复的 `(occurrence_ordinal, span_ordinal)`。不修改产品代码或冻结题目。
- 48 道问题，关键词和混合入口各 48 次均字面降级；语义入口 48 次均不可用。完整模式 Recall、MRR、nDCG 未验证。三项权限负例分别为 404、404 和 200 空集。
- 三个真实模型诊断任务 R01、E01、C01 均失败；请求数依次 10、7、2。R01 在 `resolve_answer_citations` 外部摘录身份检查失败；E01 在 `commit_successful_run` 检查 Proposal 的来源覆盖时失败；C01 在 Gateway 精确读取时 `SourceUnavailable`。原始模型输出未经完整保留，因此无法单凭当前日志确定模型具体提交了哪些字段，也不能排除索引降级造成的影响。
- Provider 报告总输入 162223、输出 9552 tokens。按峰时无缓存费率估算约 0.0602 美元，实际账单可能因缓存、费率等不同。保守预留为 2.290944 美元。
- 首次评测包装器导致 Runtime 模型身份校验失败，0 次付费请求；后续将预算门控移至出站调用，保留原始记录。

## 剩余工作

修复或明确处置索引来源键问题并重新在隔离环境构建完整索引；复核冻结数据和 Gold，运行全部 24 个自然语言任务和重复样本；核验 Citation 支持、生成产物、任务完成、请求与 Token 消耗；计算有效检索 Recall/MRR/nDCG，并完成逐任务质量评审。已有结果属于降级诊断，不能视为通过或生产质量基线。

数据、源代码、详细状态及可复现入口在本目录；完整原始结果保存在被忽略的 `.local/final03/80455caf219c4c73be397f8b1c96c4ba/`。
