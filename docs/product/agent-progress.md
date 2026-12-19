# Folio Agent 阶段进度

路线：Agent Foundation → Retrieval / Context / Session / Evidence / Proposal → Agent Runtime → Research Agent → Editing Agent / Curator → 全局验收。

| 阶段 | 状态 | 收口记录 |
| --- | --- | --- |
| Agent Foundation | 完成并归档 | `openspec/changes/archive/2026-11-28-agent-foundation/` |
| Retrieval V1 | 完成并归档 | `openspec/changes/archive/2026-11-28-retrieval-v1/`；来源一致性修复独立归档 |
| Context Workspace（历史领域） | 已完成并归档；其用户产品入口由 V2 简化决策退役 | 历史实现与归档保留；当前 Run 仍使用内部冻结输入契约，不要求用户创建或切换 Context |
| Session Domain | 完成并归档 | `openspec/changes/archive/2026-11-30-ses-01-session-domain/` |
| Evidence Domain | 完成并归档 | `openspec/changes/archive/2026-11-30-evd-01-evidence-domain/` |
| Proposal Domain | 完成并归档 | `openspec/changes/archive/2026-11-30-prp-01-proposal-domain/` |
| Agent Runtime V1 | 完成并归档 | `openspec/changes/archive/2026-12-02-agent-runtime-v1/` |
| Research Agent V1 | **人工验收通过、规格已同步并归档** | 30/30 任务；`openspec/changes/archive/2026-12-03-research-agent-v1/` |
| Research Agent Web（RSA-02） | **人工验收通过、规格已同步并归档** | `openspec/changes/archive/2026-12-06-rsa-02-research-agent-web/`；最终回归 548 Pytest、40 Playwright |
| Folio V2 工作台简化 | **人工验收通过、规格已同步并归档** | 13/13；`openspec/changes/archive/2026-12-05-folio-v2-workspace-simplification/`；Context Workspace 主规格按 V2 产品决策退役 |
| Editing Agent V1 | **人工验收通过、规格已同步并归档** | 31/31 任务；`openspec/changes/archive/2026-12-07-editing-agent-v1/`；本轮 Markdown 生成协议优化已包含在归档规格 |
| Curator Agent 专属能力 | 实施完成并归档 | 20/20 Apply 任务完成；本轮按用户明确授权同步并归档，严格校验通过；实际验收边界和限制见 Curator Change 归档任务及模块图 |

RSA-01 的实测、限制及人工验收证据见 [Research Agent V1 报告](../validation/research-agent-v1-report.md) 和 [需求追踪矩阵](../validation/research-agent-v1-traceability.md)。

Research Agent 联网升级 RSA-02 已实现并通过人工验收；最终测试及限制见 [RSA-02 最终验收报告](../validation/rsa-02-final-report.md)。

## 产品最终收尾路线

| 阶段 | 状态 | 结果 |
| --- | --- | --- |
| FINAL-01 工程基线与技术债务 | **FINAL-01.1 工程基线修复完成** | [FINAL-01.1 报告](../validation/final-01-baseline-report.md)：805 Pytest 通过、48 Playwright 用例通过、94 Vitest 通过；PostgreSQL/Ollama/DeepSeek 验证边界和已知债务见报告 |
| FINAL-02 全局前端体验 | **人工验收通过、规格已同步并归档** | [归档 Change](../../openspec/changes/archive/2026-12-09-final-02-frontend-experience/)；[验证报告](../validation/final-02-frontend-report.md) |
| FINAL-03 Agent 与 Retrieval 质量 | **进行中；真实模型复验未完成** | 已完成基线与部分可靠性修复；真实模型额度恢复后仍需代表任务、完整三 Agent 和独立留出集复验；见 [诊断报告](../validation/final-03.2d-report.md) |
| FINAL-04 后端工程与可靠性 | 未开始 | 优先处理已登记缺陷及事务/并发验证 |
| FINAL-05 本地部署与交付 | 未开始 | 建立本机安装、配置、备份和恢复步骤 |
| FINAL-06 最终产品验收 | 未开始 | 汇总自动化与人工验收证据 |
