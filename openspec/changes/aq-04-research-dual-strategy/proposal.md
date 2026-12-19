# AQ-04 · Research 普通与深度研究

## Why

当前 Research 准备会基于请求启发式和模型分类决定是否要求计划，执行期总使用维度评估和结构化最终输出。普通问题由此承担不必要的分类与状态协议。

## What Changes

- 默认普通研究，直接运行，自主检索、阅读和补查，不强制维度计划或单独评估。
- 用户主动选择深度研究或接受 Agent 的升级建议后，使用现有计划预览、确认与研究状态。升级在新的用户确认及新 Run 中冻结范围和预算。
- 简化综合阶段的模型可见来源并使用正文内来源标记，服务端验证当前运行来源及精确外部摘录后确定性生成 Citation。
- 复用原生 Agent Loop、现有 Gateway、SourceLedger、冻结范围、预算、动态授权与成功 Turn 提交。不新增独立 Agent 或调度器。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `research-agent`: 普通、深度及升级交互，保留真实引用及安全终态。

## Impact

涉及 Research API、准备与 Runtime、最终输出适配、Session 输入和测试。真实模型质量对照由 AQ-06 完成并须单独授权。
