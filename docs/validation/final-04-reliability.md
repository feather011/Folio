# FINAL-04 本机可靠性审计 · 2026-12-12

适用于个人版，起点为 `1132a86`。核对源码、合成错误、既有测试及本次工程回归。未进行公网渗透、托管部署或新增模型评测。

| 检查点 | 关键入口（backend/folio） | 证据与边界 |
|---|---|---|
| 身份与隔离 | auth.workspace_owner_dependency、workspaces.select_owned_workspace、session_service._uow | 回环客户端、Bearer 恒定时间比较、配置中的 owner、Workspace 过滤共同生效。test_knowledge_tree、test_page_versions、test_agent_run_admission 检查跨所有者访问。数据库角色拥有业务表，不能把应用过滤当成数据库 RLS。 |
| 并发与一致性 | session_service._uow、run_service.commit_successful_run | SQLite 写前 BEGIN IMMEDIATE。PG 先锁所属 Workspace 再进入 Session/Run 边界，当前来源读取可用 READ COMMITTED 加共享锁。test_agent_run_admission 覆盖原子写、重放、失效租约、提交与取消竞争。 |
| 取消与故障恢复 | agent_runtime/product_stream、core_adapter.heartbeat_scope、run_service._recover_expired_in_uow | 断流请求取消，数据库时间、租约、fence 阻止旧执行者提交。过期 committing 核查持久 Turn，有记录则恢复成功，无记录则失败。通过查询或后续准入收敛，不自动续跑。 |
| 索引 | retrieval_worker_main、retrieval_worker._keep_lease、retrieval_store.IndexStore | 心跳覆盖分块、向量计算和写入，激活仍校验租约与版本。test_retrieval_worker_integration、test_retrieval_persistence 检查超期、竞争、重放与跨库隔离。历史空领取原因仍未知。 |
| 用户确认 | proposal_service.accept、curation_service.confirm_action、editing_draft_service、research_report_service | 重新核对来源、所属 Session、当前 Revision 或目标基准。已接受不能重复写。整理逐项确认，过期或冲突不执行。test_curation_plans 覆盖来源与目标变化，批量选择不表示所有项同成同败。 |
| 外部调用 | agent_runtime/runtime_service、request_budget、research_preparation、web_research | 未配有效计数器时不启用生成。计划准备 20 秒且最多一次，网页请求有独立超时，Core 限制请求及工具次数。test_agent_request_budget、test_web_research 检查预算和异常分类。取消后无法保证供应商停止计算或免计费。 |
| 日志 | knowledge.build_engine、agent_runtime/diagnostics | 运行诊断默认关闭，调用方负责字段白名单。数据库参数隐藏仅作用于 SQLAlchemy 格式化，不能消除驱动错误、SQL 字面量和第三方日志的全部风险。不得公开数据库、诊断文件、浏览器 Trace 或展开后的 Compose 配置。 |

## 经复现的两个修复

1. `python -m folio.retrieval_worker_main --help` 原先报 ImportError。直接实例化 Worker 的测试未覆盖入口。恢复公开加载函数，命令行预检与分块均经过同一份 SHA-256 校验。
2. 在内存 SQLite 中传入合成正文触发 SQL 错误，异常字符串的 parameters 段能读出原文。共享引擎开启 hide_parameters，保留错误类型和定位信息。

`backend/tests/test_local_delivery.py` 两项先失败后通过。对应真实启动、索引及全量结果见 FINAL-06 交付记录。
