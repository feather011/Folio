# Folio Knowledge Base 阶段

状态 **Frozen**，进度 **6 / 6**。Knowledge Base 于 2026-11-25 冻结。

| 阶段 | 状态 |
| --- | --- |
| KB-00 · 现有能力审计 | 完成 |
| KB-01 · 全文搜索 | 人工验收通过 |
| KB-02 · 编辑可靠性与版本管理 | 验收通过，已归档 |
| KB-03 · 标签与双向链接 | 人工验收通过，已同步并归档 |
| KB-04 · Markdown 导入导出 | 人工验收通过，已同步并归档 |
| KB-05 · 产品收口与冻结 | 验收收口完成，已同步并归档 |

KB-04 的人工验收按 2026-11-25 的阶段交接记录。KB-05 的 P0、P1 修复已通过自动化验证，四项收口场景均已通过 Chromium 验收。已知限制见实施报告，后续 Agent 接入边界见审查报告。 [KB-04 归档](../../openspec/changes/archive/2026-11-25-add-kb-markdown-transfer/tasks.md) · [KB-05 归档](../../openspec/changes/archive/2026-11-25-harden-knowledge-base-before-freeze/tasks.md) · [KB-05 实施报告](../validation/kb-05-implementation-report.md#剩余限制) · [Agent 接入条件](../validation/kb-05-quality-audit.md#agent-接入条件)

## MVP-01.5 · Knowledge Experience

2026-11-26 **已完成、已人工验收、已同步并归档**，实施任务 **12/12**。验收覆盖同名节点快速定位与键盘操作、IndexedDB 双标签页草稿、历史版本恢复、面包屑与最近访问。 [主规格](../../openspec/specs/knowledge-workspace/spec.md) · [OpenSpec 归档任务](../../openspec/changes/archive/2026-11-26-improve-knowledge-experience/tasks.md) · [实施与验收报告](../validation/mvp-01-5-report.md)

阶段回归为 Pytest 119 项、Vitest 39 项、Chromium 27 项通过，TypeScript 和 Vite 构建通过。人工验收前的四项 Chromium 专项检查也通过。MVP-01.5 的浏览器存储、兼容性和环境验证边界，以及 KB-05 的性能与部署限制均继续适用。 [MVP-01.5 已知限制](../validation/mvp-01-5-report.md#已知限制) · [KB-05 剩余限制](../validation/kb-05-implementation-report.md#剩余限制)

## CTX-01 · Context Workspace（历史实现）

2026-11-29 **已完成并通过人工验收**，实施任务 **27/27**；已完成规格同步、归档和 OpenSpec 严格校验。此阶段建立的 Context Workspace 用户配置入口已由 Folio V2 简化决策退役；相关历史数据迁移及 Snapshot 兼容行为保留在归档设计中。当前产品通过 `@` 资料指定运行范围，服务端仍需冻结 Run 输入、资料版本和权限。 [CTX-01 归档任务](../../openspec/changes/archive/2026-11-29-ctx-01-context-workspace/tasks.md) · [V2 范围追踪](../validation/folio-v2-workspace-simplification-traceability.md) · [实施与收口报告](../validation/ctx-01-report.md)

收口回归：Pytest **233 passed / 0 skipped**（含隔离 PostgreSQL、真实 Ollama 和 Worker），Vitest **43 passed**，Playwright **30 passed**，TypeScript/Vite 构建通过。SQLite→PostgreSQL 迁移使用合成数据和专用数据库验证至 Alembic 0009；没有迁移真实用户数据库。Supabase 兼容性、生产负载、上下文预算的正式模型配置和历史快照保留策略仍是后续验证/决策项。 [当前技术债](../operations/known-technical-debt.md)
