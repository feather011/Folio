# FINAL-01.1 工程基线缺陷修复与最终回归

日期：2026-12-09
范围：修复并验证历史 Playwright 用例，恢复隔离 PostgreSQL、Ollama 和 DeepSeek 验收配置，完成完整回归。未操作真实业务数据库；未清除用户文件。

## 结论

FINAL-01 初次基线记录的浏览器红项已定位并修复测试契约；这几项没有证据表明是产品数据丢失。隔离 PostgreSQL + Ollama 后端全量回归、全量 Playwright（含真实 DeepSeek Curator 场景）、Vitest、TypeScript/Vite Build 和 OpenSpec strict 均已通过。React `flushSync` 控制台告警和大 bundle 警告仍在，按计划留给对应优化阶段。

## Playwright 失败根因及处理

| 场景 | Trace / API 证据 | 分类及处理 |
| --- | --- | --- |
| Folder Scope 后刷新历史缺少第二条用户消息 | 测试在第二个 Run 仍运行时刷新页面；服务端将 Run 终态记为 `cancelled / disconnected`，未提交未完成 Turn。`/history` 只返回第一条成功 Turn，符合取消语义。 | 测试竞态。现在等待 `/runs/current` 为 `succeeded`，再检查持久历史和刷新回读；没有更改产品保存语义。 |
| Runtime E2E 找不到固定回答 | Run 已 `succeeded`，精确文本和资料缺口说明已写入 `/history`。实时运行区在检测到答案已持久化后隐藏重复文本。 | 断言目标错误。改为在“会话历史”校验原文、成功状态和刷新回读，未降低内容断言。 |
| 取消后输入仍显示在刷新前的历史区域 | 取消前端继续显示当前运行的临时 transcript；这不能证明已提交。立即读取 `/history` 证实取消用户消息未进入正式历史；刷新后 UI 同样没有该消息。 | 断言混淆临时显示与持久记录。改为检查历史 API 与刷新后的 UI。 |
| Curator 计划回归中没有“读取页面”工具活动 | 浏览器错误截图显示模式仍为 Research；测试选 Curator 后未等待异步配置保存便发送消息，测试模型因而按 Research 场景执行。 | 测试竞态。等待“Agent 模式已更新”、确认选中值，并等待每个 Run 终态后再核对两次读取活动；没有删除工具活动断言。 |
| `curator-live` 初次基线超时 | 基线测试服务未显式设置 Provider，实际配置分支走 OpenAI；页面因此显示 Agent 不可用，未进入模型请求。 | 环境配置缺失，不是模型失败。通过 `FOLIO_RUNTIME_PROVIDER=deepseek`、已授权 API Key 和锁定 tokenizer 重新验收，5 个真实浏览器 Run 全部通过。 |

上述修复集中在 `frontend/tests/folio-v2.spec.ts`、`agent-runtime.spec.ts`、`agent-runtime-cancel.spec.ts`、`curator-plan-review.spec.ts`。没有改 Playwright 断言强度来规避失败。

## 隔离环境与安全边界

- Docker Desktop Engine 已恢复；隔离容器 `folio-rtm01-test-97558ee4` 保留原卷并启动，测试连接 `127.0.0.1:18790`。未停止、删除或重建其他容器或卷；同机其他项目容器保持原状。
- PostgreSQL 探针：18.7，`vector` 0.8.7、`pg_trgm` 1.6，1024 维向量查询有效。
- Ollama：0.40.16；`qwen3-embedding:0.6b-q8_0` digest `ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`，输出 1024 维，禁用截断时超长输入返回 400。
- Qwen tokenizer 来自既有忽略目录 fixture，SHA-256 与 Retrieval 锁定值相符。DeepSeek tokenizer 从 DeepSeek 官方 Token Usage 文档所链接的离线包恢复，提取文件 SHA-256 与 Runtime 锁定值相符；所有夹具均留在 `.local/test-fixtures/`，没有纳入提交。官方文档说明离线 tokenizer 计数属于估算，API 返回的实际 usage 才是计费依据：[DeepSeek Token & Token Usage](https://api-docs.deepseek.com/quick_start/token_usage/)。
- Pytest 对每个 PostgreSQL 用例使用唯一随机 schema，测试后仅删除自己创建的 schema。Playwright 使用独立临时 SQLite、随机本地 owner 和偏移端口。真实 DeepSeek 验收只使用合成知识库资料，不读取真实用户笔记。

## 自动化和真实集成结果

### Pytest：SQLite + PostgreSQL + Ollama

命令：`cd backend; uv run --locked pytest -q -rs --tb=short --no-header`，同时为测试进程设置隔离 PostgreSQL DSN、锁定 Qwen tokenizer、`FOLIO_TEST_REAL_OLLAMA=1` 和 `FOLIO_TEST_REAL_RETRIEVAL=1`。

结果：**805 passed, 9 skipped**，无失败。9 个跳过都是 PostgreSQL 专属行锁、并发或语义检索测试在 SQLite 参数分支的跳过；各自 PostgreSQL 分支在同一轮已执行。真实 Ollama Worker 的索引、语义搜索、正文更新后旧索引失效与回退、回收/恢复重建及删除清理都包含在本轮运行中。

额外真实基础设施探针确认模型身份、1024 维、700-token 边界批量输入和超长拒绝。测试数据库之外没有执行写入。

### Vitest、TypeScript 与 Vite

- Vitest：25 个文件、**94 passed**。
- `npm run build`：TypeScript 检查和 Vite production build 通过。
- Vite 仍提示 `index` 主 chunk 约 2.98 MB（约 905 KB gzip）超过 500 KB 建议值；这是已知性能优化项，未在本轮拆包。

### Playwright

全部 16 个项目按单 worker、逐项目串行运行。**48 个唯一测试最终全部通过**；首次全量重跑中 Curator 计划用例因配置保存竞态失败，按上表修正后，整个项目 2/2 通过。完整项目列表及每项日志保存在忽略目录 `frontend/.local/final-01.1/playwright-full/`；定向复跑证据在 `frontend/.local/final-01.1/curator-plan-review-fixed/`。

- 5 项 Curator Live：真实 DeepSeek Provider，由浏览器通过真实 API 完成知识巡检、关系分析、知识地图、整理建议及用户确认执行。
- 其余 43 项：各项目声明的隔离 TestModel/UI fixture；这些是自动化 UI / 契约测试，不冒充真实模型验收。
- Folder Scope、Session 历史、取消及 Curator 两轮读取在完整项目中复验通过。

浏览器记录仍出现 React `flushSync was called from inside a lifecycle method` 控制台错误。当前未定位和修复它，保留到 FINAL-02 / 对应前端缺陷阶段；没有在本轮扩大为 UI 重构。

### OpenSpec

命令：`openspec validate --all --strict`。结果：**13 passed, 0 failed**。

## 工作区来源与提交安排

本轮开始于分支 `main`、HEAD `771393c`。完成测试并检查暂存区后，已建立三个代码切片 Commit：

- `3ea43b0 fix(runtime): verify citations and commit before streaming final`
- `5ed75ff feat(curator): validate actionable knowledge plans`
- `0c75f08 feat(frontend): complete Curator and session review flows`

上述三个切片分别通过相关单元/集成或完整浏览器回归。用户的 `AGENTS.md` 修改没有提交。以下文件也保留在工作区，未纳入提交：

- `AGENTS.md`：用户维护的协作说明。
- `.vite/`、`frontend/.local-evidence-proposal-results/`、`frontend/pnpm-lock.yaml`：原有未跟踪本地文件，归属/用途未确认。
- `.local/` 下的隔离数据库、tokenizer 夹具、浏览器截图及 Trace：本机测试证据，保持忽略状态。

三个代码切片完成后 HEAD 为 `0c75f08`；本报告和技术债清单另以一个文档收口 Commit 保存。最终 HEAD 与剩余工作树状态以 Git 为准。

## 保留事项

- `postgresql-index-job-claim-intermittent` 缺陷记录仍为 Open。此轮真实 PostgreSQL 全量回归通过，但这不能证明历史偶发失败根因已经确定；保持未解决状态，不修改断言。
- `flushSync` React 控制台错误和前端主 bundle 体积告警留待后续阶段。
- Supabase 兼容、真实业务数据库迁移、生产级容量/性能指标仍为 **NOT VERIFIED**。
- 日常个人数据备份与恢复演练仍待完成。

## FINAL-02 设计材料

完整原文：[FINAL-02 前端体验优化设计材料](../architecture/final-02-frontend-experience-design.md)。该材料是下一阶段设计输入，不代表授权实施布局重构。
