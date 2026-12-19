# AQ-02 合规增量与续问

V1 确定性对照见 REPRO.md。新增 test_aq02_history.py 的 SQLite 预修复四项均红，重复提问在第三轮得到 A A A C；整轮预算超限时 Run 未完成；旧包仍进入会话；来源轮未提供指向下一次读取的线索。

生产路径为 authorized_history → CoreRun → BudgetedModel._fit_history → _check → 原生请求 → commit_result → Session 提交。框架只管理当前 Run，历史作为实际发送前的完整前缀，避免按合并后的原生消息条数猜测本轮边界。先检必须输入，再用相同计数器和 Schema 试算整轮后缀，锁定选择后登记来源，发送前再次检查。重复 A 的两轮都保留，第三轮只看到 A A C；测试限定两轮时，第三次为 B C。与工具消息一起处理完整轮次，不能跳过被隔离的中间轮。新写入使用 new_messages() 和版本 2。原始版本 1 不改写，仅作解码和业务展示。沿用现有正整数列。

仅紧邻轮唯一合规内部引用可给出只读 Page 定位。通过当前授权和冻结版本复核，按 metadata_only、evidence_eligible=False 登记，用新 read_page 重新取得证据；无旧回答、旧原文、旧别名。测试覆盖版本更新、移出范围和回收。

SQLite 和 PostgreSQL 定向批次 130 passed、1 skipped（SQLite 不跑跨进程 PG 竞争），追加产品流及上下文等 27 passed，扩展指针负例后 20 passed，批次重叠不可相加。使用锁定 Pydantic AI 和确定性输出。没有新付费对照，3.5 的真实质量/费用归因保持未核；没有用跨 Provider 或缺少供应商版本证明的批次补足。
