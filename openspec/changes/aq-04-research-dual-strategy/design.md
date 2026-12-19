# AQ-04 Design

## 现状

`research_preparation.prepare` 根据 `classify_intent` 调用一次模型分类，`runtime_api.admit_normal` 无句柄时也调用准备。`runtime_service.events` 为 Research 无条件创建 `ResearchState` 并选择 `ResearchAnswer`，`research_tools` 注册维度评估和结束工具。`final_output` 已有标记解析和账本校验，Curator 已使用内联来源标记。

## 设计边界

普通研究为默认输入值，在用户未指定深度时不调用准备分类器。保留搜索和读取工具以及硬预算、取消、动态授权与事务。模型可建议深度研究，但不直接扩大当前 Run；用户确认后以新 submission 启动具有明确范围和预算的深度 Run。

深度研究复用现有 `PlanStore` 的 owner、Session、依据摘要、过期和版本保护；预览期间不持有 Run 租约。对已确认计划保留结构化维度、动态发现和有界评估及停止。Editing 规划维持现状。

模型使用 `[[cite:<本 Run 来源别名>]]` 与自然文本表达选择，确定性程序计算偏移并解析真实身份。外部来源必须有模型提供的精确摘录，校验 Web Read 原文，未知身份、失效权限及缺失摘录不能自动补全。模型继续承担事实和证据支持判断。

无数据库迁移；Run 级选择必须冻结并参与幂等及准备句柄校验。先写确定性测试，再实现；付费质量对照保留 AQ-06。
