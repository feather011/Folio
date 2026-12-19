# RSA-02 Slice 1 验证记录：免费搜索与安全网页读取

> 本文件保留 Slice 1 当时的阶段性记录。其“下一步/尚未完成”段落只描述 Slice 1 结束时的状态，不代表当前 RSA-02 状态；最终结果见 [`rsa-02-final-report.md`](rsa-02-final-report.md)，完整场景追踪见 [`rsa-02-traceability.md`](rsa-02-traceability.md)。

日期：2026-12-05（Asia/Shanghai）
OpenSpec Change：`rsa-02-research-agent-web`

## 实现范围

- Research Run 的 `web_enabled` 在准入时冻结；默认开启，可在发送前关闭。只有 Research 且冻结能力开启时，服务端才注册 `web_search` / `web_read`。
- Tavily Keyless 为首选，Exa Keyless Streamable HTTP MCP 为免费备用；两者只接收有界查询和协议字段，不带 Folio 身份、会话、上下文或正文。显式检测常见凭证、访问令牌和邮箱并拒绝。此检测是最小化措施，不是对模型推断内容的绝对 DLP 保证。
- 搜索结果仅是当前 Run 的候选线索：候选 UUID 同时登记在 `SourceLedger`，摘要不能构造 Evidence，也不能跨 Run 读取。
- `SafeHtmlReader` 仅请求公开 HTTP(S) HTML；逐跳 DNS/IP 校验并固定连接地址，限制 80/443、重定向、总时限、解压后字节数和抽取长度，不运行脚本、不加载子资源。外网页面内容作为不可信资料处理。
- 完整网页正文不会写入 Tool 进度事件或操作日志。读过外网页面的 Run 在外部 Evidence 存储切片完成前会因不可保留来源而安全失败；这是一项有意的阶段性限制。

## 真实免费提供方探针

可复现脚本：`backend/scripts/probe_web_research.py`。只有设置 `FOLIO_RSA02_LIVE_PROBES=1` 才发出真实请求；不需要凭证。从 `backend/` 运行：`uv run python -m scripts.probe_web_research --output ../docs/validation/rsa-02-live-probes.json`。原始记录：[`rsa-02-live-probes.json`](rsa-02-live-probes.json)。采样时间为 2026-12-05 07:05 UTC（15:05 上海）。

| 提供方 | 固定查询 | HTTP 状态 | 端到端耗时 | 首条结果 |
|---|---|---|---:|---|
| Tavily Keyless | OWASP SSRF prevention cheat sheet | 200 | 875 ms | GitHub 副本；第三条为 OWASP 官方页面 |
| Exa Keyless MCP | OWASP SSRF prevention cheat sheet | 200, 202, 200, 200 | 1797 ms | OWASP 官方 Cheat Sheet |
| Tavily Keyless | PostgreSQL 18 发布说明 | 200 | 613 ms | TecHug 中文介绍 |
| Exa Keyless MCP | PostgreSQL 18 发布说明 | 200, 202, 200, 200 | 1510 ms | PostgreSQL 官方中文版新闻稿 |

实测备用源能提供与首选源不同的排序；样本很小，不能据此声称搜索质量优劣。官方说明 Tavily Keyless 与 Exa Keyless 都受免费限额限制；Exa 表示有每日免费额度，Tavily SDK 暴露限流错误，但两者都没有在本次验证的公开入口给出稳定的匿名数值配额。因此当前实现处理 HTTP 429 并切换到下一个免费提供方，不设置或宣称具体的免费调用上限。来源入口：[Tavily 官方 SDK](https://github.com/tavily-ai/tavily-python)、[Exa hosted MCP](https://exa.ai/mcp)。

## 安全网页读取探针

- 真实读取 OWASP SSRF Prevention Cheat Sheet：HTTP 成功；抽取标题为 `Server Side Request Forgery Prevention - OWASP Cheat Sheet Series`，提取 23,940 字符；耗时 1,418 ms；指纹 `4c174c7414fff56f16d82be2ffb1a262cb1962a85fbaf1699863e809ae6958e0`。
- 真实本机 SSRF fixture：请求 `127.0.0.1` 被拒绝；HTTP handler 未收到连接。
- 确定性测试覆盖 IPv4/IPv6 私有、保留、链路本地、组播、文档网段、mapped 地址、十进制/十六进制 loopback 变体、混合公私 DNS、重定向逐跳校验与 DNS rebinding、重定向上限、非 HTML、总超时、gzip 解压上限、未知字符集及恶意 HTML 指令文本。

## 运行时留存检查

`backend/tests/test_web_history_retention.py` 将唯一正文标记放入完整网页、模型工具返回及模型最终回答，验证 Run 失败关闭时：

- 标记不出现在 NDJSON 事件。
- 正式 Session 业务消息为空。
- 反射读取 SQLite 中全部迁移表，不含该标记。
- 异常日志仅记录错误类型和 Run ID；网页正文、查询和提供方响应体没有日志调用点。

Web Read 后的输出 delta 会先缓存，最终文本检查未发现完整网页正文并且数据库提交成功后才发送。整个 Pydantic AI 原生历史包继续按现有规则省略。搜索/读取工具事件只携带无正文的状态。

## 定向验证

- `uv run pytest tests/test_web_research.py tests/test_web_history_retention.py tests/test_agent_source_ledger.py tests/test_agent_tool_registry.py tests/test_research_preparation.py -q`：**72 passed, 9 skipped**。9 项为需要隔离 PostgreSQL URL 的集成用例，当前未配置 `FOLIO_TEST_POSTGRES_URL`，不计作 PostgreSQL 已验证。
- `pnpm exec vitest run src/agent-stream.test.ts`：**6 passed**。
- `pnpm exec tsc --noEmit`：通过。
- Playwright `rsa-02-web-toggle` 项目：**1 passed**。验证联网默认开启、键盘关闭、发送请求冻结 `web_enabled: false`、禁用 Run 不发 Tavily/Exa 请求。该 E2E 使用隔离 TestModel 后端，不是真实模型闭环。
- `openspec validate --all --strict`：待切片提交前运行。

## 当前限制与下一步

外部 Citation/Evidence 表、正文片段保留与删除尚未完成。因 SourceLedger 将外部来源标为不可保留，当前允许检索和读取的工具调用验证，但不接受依赖外网页面的成功持久化 Turn；Slice 2 将实现被用户保留/引用的有限片段，而非保存完整网页正文。PostgreSQL 约束、永久删除竞争以及真实模型研究闭环留到后续任务验证。
