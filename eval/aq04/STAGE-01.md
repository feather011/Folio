# AQ-04 第一切片记录

AQ-02 工程收口见 `eval/aq02/CLOSURE.md`。真实模型对照已移交 AQ-06，尚未执行。

目前只完成 Research 准备入口的一部分。未选择深度时，Research 不在准备阶段调用模型分类；选择深度时前端明确发送 `preference=plan`，沿用计划审核。Editing 分类路径未改变。页面刷新后该开关回到普通研究，需重新选择。

原有确定性测试先复现普通请求会进入模型分类，修改后通过。首次浏览器测试因刷新后开关恢复默认而在第二次发送时找不到计划审核，测试按实际用户操作重新选择深度，重跑 Research 真实 API 与 TestModel Playwright 3 通过。此结果不证明真实模型质量。

`tests/test_research_preparation.py` 隔离 SQLite/PostgreSQL 28 通过；Vitest 99 通过，TypeScript/Vite 构建通过，存在原有大包警告。未新增付费调用。AQ-04 普通运行仍使用现有 ResearchState、维度评估及结构化输出，尚不满足最终普通策略；用户确认升级及新的内联引用输出也仍待实施。
