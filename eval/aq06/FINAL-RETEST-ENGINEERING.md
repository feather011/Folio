# AQ-06 最终有限复验工程记录

生产候选为 `2599aa97ec97978c6136d9b2cbff942073917da2`。`c688dc7` 仅增加评测草案及离线算术测试，未变更生产目录。旧联合开发集未通过，真实模型复验尚未开始。

- 后端全仓一次执行 1000 passed、15 skipped，724.08 秒。环境为隔离 SQLite 和 PostgreSQL，打开 `FOLIO_TEST_REAL_RETRIEVAL=1`，使用本地锁定 tokenizer 和 Ollama Worker。完整输出位于被忽略的 `.local/aq06-final-backend.log`。最初的一次测试发现漏设真实检索开关后中断，不计入统计。
- 跳过中三项是独立 `FOLIO_TEST_REAL_OLLAMA` 开关未启用。随后补跑两项独立测试得到 2 passed、1 skipped，跳过的是 SQLite 不支持语义检索，PostgreSQL 分支执行。不要把这次补跑与全仓通过数量相加。其余跳过为 SQLite 不支持语义、进程竞争或行锁，相关 PostgreSQL 分支在全仓中执行。
- Vitest 100 passed，TypeScript 和 Vite 生产构建通过，存在既有 bundle 大小告警。
- 必要 Playwright 主流程 14 passed，分 8 个项目独立启动本地测试服务，采用真实本地 API、隔离测试数据与 TestModel。第一次运行时工作区用例通过，下一项目遇端口占用，切换端口后完成其余用例。不是实时生成模型验收。
- OpenSpec 严格校验 25 passed。新场景清单和费用算术离线测试 2 passed。

不将历史模型结果解释为本次候选的质量结果。四场景和估算见 [最终复验准备](FINAL-RETEST-PLAN.md)，可执行的新语料、引用夹具、独立采集入口、索引指纹和真实模型验收仍未完成。本轮未进行付费请求。历史评分、账本和用户既有工作区变更保持不变。
