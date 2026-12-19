## Why

用户授权以 MiniMax-M2.7 替代当前不可用的 DeepSeek 模型继续隔离评测。Folio 当前只支持官方 OpenAI 或 DeepSeek，不能以兼容 API 为由绕过请求预算预检。

## What Changes

- 在现有 Pydantic AI Runtime 中增加受限 MiniMax Responses 接口和完整输入 Token 预检。
- 使用官方端点、明确模型身份和服务端输出上限；失败时默认拒绝运行。
- 隔离评测采用同一累计费用上限并分开记录 Provider，保留旧基线。
- 不修改授权、来源、持久化或 Agent Loop，不提交密钥。

## Capabilities

### Modified Capabilities
- `agent-runtime`: 加入经验证的 MiniMax 模型接口及完整请求预算检查。

## Impact

Runtime Provider 和评测工具；真实效果需要在隔离数据库和真实 Provider 下验证。
