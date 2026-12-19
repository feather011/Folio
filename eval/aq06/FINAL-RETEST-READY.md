# AQ-06 最终有限复验准备

准备完成时间为 2026-12-13。生产代码候选为 `2599aa97ec97978c6136d9b2cbff942073917da2`。最终正式模型与账户调用均未执行，尚无本批业务质量结论。原 AQ-06 开发集未通过的结论不变。

## 冻结内容

- 场景 [final-retest-v1.json](final-retest-v1.json) 统一 LF 后 SHA-256 为 `89e3c9e175681e085239ace110ecfcb0365be2b6f78574c49419a4bafd450473`。
- 未消费的四工作区隔离种子 `final-retest-fixture-07` 已验证真实 PostgreSQL、Ollama、Worker 和 8/8 页索引。语料、版本、标签、内链、可用 Citation、向量与来源定位的组合指纹为 `3c17598976522e5ee3be78d38c9ec6d5346984278ad183ee7d370a4684113359`。
- 最终环境与采集配置指纹为 `068065882ccdcbf538b01ea813caf611408817907e0b8c0f9b35f9f08bece163`，完整记录在被忽略的 `.local/aq02/final-retest-fixture-07/final-plan-v4.json`。包含原评测 manifest、RUBRIC、质量目标、候选生产树、索引、依赖版本、工具预算和采集代码摘要。
- 原冻结评测 manifest 验证通过。原三份账本分别为 232、51、225 次，累计保守预留 $12.023373，其中历史未知回执继续保留。

## 离线验证

四个实际独立 Workspace 的创建、标签与链接、确认后的有效 Revision Citation 在 SQLite 和 PostgreSQL 上通过。`final-retest-offline-07` 经真实本地 API 和 FunctionModel 执行四项任务、五次 Run，均有独立记录，两份 Editing 候选确认并回读。另用 `final-retest-live-fixture-01` 检查待审候选与独立审核绑定，`final-retest-live-fixture-replay-01/02` 检查确认响应丢失后的恢复与新 Revision 引用解析。Curator 固定回答仅用于通路验证，不能视为模型质量通过。

SQLite/PostgreSQL 夹具与门禁定向测试 17 passed。AQ-02 原采集器与新门禁合并回归 57 passed。OpenSpec 严格校验 25 passed。测试批次存在重叠，不相加。采集器拒绝无授权 Provider，模拟授权的离线测试验证账本门禁接线、统一节流和零出站；离线采集期间拦截非本机 HTTP 与 socket。真实 Provider SDK、当前账户余额和实际资费尚未验证。

## 授权与运行

本批计划上限为 240 次计数/生成、31 次账户查询、271 次全部 HTTP、$8.709120 新增保守预留；加历史累计为 $20.732493，不超过 $30。240 次为硬停止门槛，并不保证完成五次 Run，因为预算预检和上下文整理可能触发多次计数。实际账单与预留分开记录。任何 429、未知回执、账户不足或任一上限均停止并保留结果。

经用户明确授权后，按 [离线记录](FINAL-RETEST-OFFLINE.md)配置隔离环境、重新计算 `plan`，核验官方当前费率与账号，在本机忽略目录创建一次性条件绑定授权。固定采集命令如下，不能在授权前执行。

```powershell
backend/.venv/Scripts/python.exe -B -m eval.aq06.final_retest_live final-retest-fixture-07 final-retest-live-01 final-retest-live-01
```

该入口复用 AQ-02 的正式授权、SDK 计数、请求账本和账户检查，使用新门禁约束本批。编辑候选只在绑定具体候选摘要、完成语义及安全核查后，才可调用同一模块的 `confirm` 命令；确认前后重新读取并校验 Revision 与 Citation。Codex 初评和独立人工审核分开记录。正式 Provider 结果仍需逐项评分，未运行留出集。

`git diff --name-only 2599aa97ec97978c6136d9b2cbff942073917da2 HEAD -- backend/folio backend/migrations backend/pyproject.toml backend/uv.lock frontend/src` 无输出。已有未提交用户文件保留，未 Push、Merge、Sync 或 Archive。
