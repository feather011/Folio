# Proposal

## Why

AQ-02 留下的 Editing 来源不可用记录需要定位。当前 Research 的模型侧来源别名转换有模式限制，跨模式的来源交付与上下文预算仍需统一验证。

## What Changes

- 审计历史失败及其可观测范围，使用隔离确定性场景复现。
- 统一模型侧运行级来源别名，保持真实来源身份、证据资格与授权在服务端验证。
- 区分发现、实际证据交付和模型选择，验证首次阅读与重复阅读的进度。
- 核对工具结果试算、上下文整理和实际请求预算，保护证据和完整工具消息。
- 完成隔离双数据库、前端与必要浏览器回归，保留真实质量对照未完成状态。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `agent-runtime`: 运行级来源身份、证据交付及上下文整理契约。

## Impact

影响 Agent Runtime、SourceLedger、工具适配及 Research 状态处理。复用现有存储、权限和事务，不增加付费模型调用，不引入 Research 双策略或 Curator 策略变更。
