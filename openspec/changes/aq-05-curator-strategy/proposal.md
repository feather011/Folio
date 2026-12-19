# AQ-05 · Curator 任务导向整理策略

## Why

Curator 已有有界结构巡检、页面比较、建议和待审整理方案，但结构巡检覆盖不能代表正文语义阅读覆盖。模型可能重复生成建议后再生成动作，增加有限工具预算消耗，并使用户误解实际分析范围。

## What Changes

- 按用户任务优先复用确定性巡检结果，对相关资料进行有界、针对性的正文或节选分析；不要求无差别阅读整个知识库。
- 分别报告结构巡检、节选证据、正文阅读及整理动作覆盖，并保留部分完成原因；模型不得把元数据巡检说成全文语义分析。
- 用户明确请求待审方案时允许直接基于已验证资料暂存动作；混合任务仍可同时返回分析建议和方案。
- 复用真实 Artifact 状态、成功 Turn 原子提交、用户确认及执行时重新授权与版本检查。
- 不新增后台巡检、多 Agent 扫描、自动删除或合并，不提高 Runtime 预算。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `curator-agent`：任务导向、有界阅读及如实区分覆盖范围；保留有依据的待审计划与人工确认。

## Impact

预计涉及 `curator_inspection.py`、`agent_runtime/tool_adapter.py`、`run_tool_gateway.py`、`agent_runtime/runtime_service.py`、现有产品流及相关测试；优先复用已有接口。覆盖数据的呈现形式和必要适配以实际代码及测试为准，不承诺新持久化表。真实模型质量对照移交 AQ-06 且须单独授权。
