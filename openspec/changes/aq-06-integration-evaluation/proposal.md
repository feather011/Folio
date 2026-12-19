# AQ-06 · 集成质量验收

## Why

AQ-02 的原任务 3.5 与 4.5 包含真实模型质量对照，现有观察性基线无法证明同条件改善。这两项验证义务和最终集成评测需要保留至 AQ-06，不能用确定性测试替代。

## What Changes

- 保留 AQ-02 历史增量、来源绑定续问和 Editing 冻结范围的真实模型定向对照义务。
- 按冻结数据、评分规程与安全否决执行留出集及三个 Agent 集成验收。
- 仅在模型、费用和实验获得授权后执行付费请求。条件不匹配时只报告观察性结果。

## Capabilities

### New Capabilities

- `aq06-quality-acceptance`: 可追溯的未完成质量对照与集成验收。

### Modified Capabilities

无。

## Impact

复用 `eval/aq02/` 数据、账本和独立审核，保留 V1 与 FINAL-03 结果，不修改生产功能。
