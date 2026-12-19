# AQ-02 第一轮交接 · 2026-12-12

**已完成基线设计、数据冻结和确定性取证。尚未执行生产 Apply 和真实模型对照。** V1 代码基线为 `94266eede782b58ecfd0fdfa31ab8a06821825f9`。保留 FINAL-03 限制性交付与历史 48 项。当前阶段不涉及 AQ-03 至 AQ-06 的产品行为。

## 已复现的边界

|优先级|事实|下一步判定|
|---|---|---|
|1 · 编辑授权|选区与光标都能用整页入口生成缺段的待审提案。两次均未更改正式知识。|检查模型可见工具与直接调用两层。未授权整页操作时必须无越界候选，同时保留合法局部操作及后续完整 Proposal。|
|2 · 原生历史|第三次请求实际带入 A A B C，重复调用 ID 使整包被省略。只改变提交视图后实际带入 A B C，三包分别保留 3 条。|按一次 Turn 独立合规判定，复核旧包、连续重复提问、临界预算和来源。禁止按字符串去重。|
|3 · 来源续问|有业务 Citation，来源绑定原生包按 policy 省略。续问输入未带目标页定位。|只验证唯一合规内部引用的授权定位和重新读取，不自动恢复正文，不宣称所有续问均会失败。|
|4 · 预算使用|源码中完整 Turn 选择器只有定义，当前路径直接展开已授权组。|这是静态接线证据。固定计数器无法测量真实 Token 收益，正式配对另记。|

[实验与控制组](REPRO.md) · [冻结及预算](README.md) · [判分规程](RUBRIC.md) · [OpenSpec 设计与调用链](../../openspec/changes/aq-02-evaluation-history-edit-scope/design.md) · [分层测试计划](../../openspec/changes/aq-02-evaluation-history-edit-scope/tasks.md)

## 执行结果

- 按 README 和 REPRO 中的命令从仓库根目录读取代码块运行。清单 8 份文件散列、24 页与 36 题关联、范围及选区校验通过。临时副本中篡改开发题、留出金标或评分规程均被拒绝。失败记录格式样本通过，额外敏感字段、越界重复号和越界得分被拒绝。格式校验不等于内容脱敏。
- 原生模型接口由本机框架及离线脚本驱动，隔离 SQLite 执行成功 Turn 和待审提案写入。最初假设第三轮总消息为 12，实测为 10，已按实际消息结构和工具 ID 校核。未通过此实验估计模型质量。
- 在 backend 目录运行下列 V1 定向回归，31 passed，4 deselected。4 项均为 workspace_run_scope 的 PostgreSQL 参数，本轮主动只取无需数据库服务的分支。未运行全仓、浏览器、真实向量索引和真实模型。
- OpenSpec 单变更严格校验通过，全仓 21 passed，0 failed。阶段任务 1.1–1.6 有证据。正式采集器、同条件基线、生产修改与最终效果评估仍未完成。

```powershell
.venv/Scripts/python.exe -B -m pytest -q --disable-warnings -p no:cacheprovider -k 'not postgresql' tests/test_session_model_history.py tests/test_editing_operations.py tests/test_workspace_run_scope.py tests/test_agent_runtime_service.py
openspec validate aq-02-evaluation-history-edit-scope --strict
openspec validate --all --strict
```

OpenSpec 命令在项目根目录执行。下一步先在 Apply 中接入独立采集器、拒绝未授权出站和校验真实索引。正式费用及 Provider 未核准前不发付费请求。取得同条件开发基线前不修改影响模型表现的生产机制。
