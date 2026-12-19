# FINAL-04～06 本地交付验收

日期 2026-12-12。结论为可供本机个人使用的限制性交付，等待用户人工验收。FINAL-03 的研究质量限制和失败记录仍然有效。

## 后端与部署

后端审计和两项确定性缺陷见 [FINAL-04 审计](final-04-reliability.md)。独立 Worker 的 tokenizer 加载入口已修复，SQLAlchemy 异常不再显示绑定值。日志脱敏不能保证覆盖第三方驱动的全部输出。

本机 Compose 使用 PostgreSQL 18、pgvector、独立 Worker、宿主 Ollama 和回环代理。干净检出中重新安装前端依赖、构建镜像、初始化空库并迁移至 0024，四个服务健康。浏览器创建合成页面、保存、刷新，真实混合检索返回正确 Page、Revision 和 Block。

备份恢复演练使用独立命名项目和空数据库，恢复后浏览器和检索读回相同版本。对非空目标的再次恢复被拒绝。原项目停止并重启后同样读回。Worker 信号转发修正后停止时间为 0.35 秒。卷、备份和本机配置均保留。

## 测试和使用边界

- 后端最新全量 890 passed、11 skipped，SQLite 不具备的锁和语义分支由 PostgreSQL 分支覆盖，使用真实隔离 PostgreSQL、Ollama 与 Worker。
- 前端 Vitest 97 passed，TypeScript 和 Vite 构建通过，存在 bundle 大小提示。Playwright 主项目及额外闭环共 48 项通过，覆盖页面、检索、Agent 计划、取消、Proposal 和整理。Agent 浏览器回归使用确定性模型。
- 单独 PostgreSQL 浏览器测试覆盖历史 Citation、草稿保护、Proposal 接受、拒绝和过期。首次测试服务未启用 Agent 输入，超时后以隔离测试模型启用并通过。
- 评测工具 28 passed。首次收集缺少 PYTHONPATH，设置 backend 后通过。
- 真实模型的结果沿用 [FINAL-03 验收](final-03-final-acceptance.md)，本轮没有新增付费模型调用。

验收截图位于被忽略的 .local/delivery/clean-init.png、restored.png、evd-runtime/citation-source.png 和 evd-runtime/proposal-review.png。测试数据和备份含本地内容，不纳入 Git。

## 剩余限制

Research 可能把推断表述成事实，引用位置有效不保证支持结论。复杂 Agent 任务不能保证成功。Provider 配额和服务异常可能阻断运行。历史 Worker 空领取具体原因未知。Docker Desktop Windows 环境通过，其他操作系统和真实用户数据库迁移未验证。请定期加密备份并复核重要结论。

操作说明见 [本地安装与恢复](../operations/local-delivery.md)。建议人工依次创建笔记、检索、体验三种 Agent、审核提案并演练备份恢复。FINAL-03 及本交付变更仍未归档。
