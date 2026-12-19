## ADDED Requirements

### Requirement: Run-scoped model source references

模型侧结构化工具契约 SHALL 使用当前 Run 的来源别名，服务端 SHALL 解析真实身份并执行既有权限和证据资格检查。

#### Scenario: Unrecognized or cross-run alias
- **WHEN** 模型提交未知或其他 Run 的别名
- **THEN** 系统拒绝该来源，不自动选择替代来源

#### Scenario: Discovery without delivered content
- **WHEN** 来源只被发现或正文因预算省略
- **THEN** 该来源不得因此获得正文证据资格

### Requirement: Evidence progress follows actual delivery

系统 SHALL 区分发现、实际交付和模型选择，并依据真实交付的证据定位判断新增进展。

#### Scenario: First body read after discovery
- **WHEN** 已发现页面的正文首次实际交付模型
- **THEN** 系统记录新证据进展且不改变既有来源权限

#### Scenario: Repeated or omitted content
- **WHEN** 相同证据重复读取或正文未交付
- **THEN** 系统不得将其视为新增正文证据

### Requirement: Consistent budget protection

系统 SHALL 在工具结果试算和模型请求预检中保护必要任务信息、完整工具消息配对及合格证据，并按既有预算安全失败。

#### Scenario: Budget compaction
- **WHEN** 触发上下文整理
- **THEN** 系统保持工具调用配对与必要证据，重新计算完整请求预算
