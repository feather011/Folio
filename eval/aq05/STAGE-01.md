# AQ-05 第一个工程切片

## 现状与修复

真实调用链为 `CuratorInspectionService` → `RunToolGateway` → `tool_adapter` → Pydantic AI Core → 成功 Turn → `finish_curator_answer` 权威回执 → `curation_service` 用户确认。结构巡检的服务器端确定性检查不意味着模型阅读了正文；新增浏览器提示以明确这一边界。已有真实 Gateway 测试证明可直接创建待审方案而不先生成建议。

检查中发现比较工具仅交付截断节选，却将来源登记为整页；现改为复用 Retrieval 文本坐标，为实际展示的每段记录 Block 路径、文本范围及 Hash。空节选只作为元数据，不可升级为正文证据。同一页面的多个明确选中节选在建议中合并保留，而不是丢失之前的片段；最终 Citation 校验仍使用真实来源。

## 实际验证

- 比较片段及多段建议新增测试先在 SQLite 复现原有失败，再在 SQLite 和 PostgreSQL 通过；包括 Unicode、截断、证据解析及直接方案边界。定向组合 9 passed。
- 现有 Curator 领域和计划隔离数据库回归 70 passed；Agent 工具及输出回归 148 passed（执行时间早于最后一项片段合并变更，后者已单独定向验证）。
- Curator 真实 API、隔离数据库和确定性 TestModel 浏览器用例先红后绿：1 passed；Vitest 99 passed。它们不代表真实模型质量。

## 尚未完成

独立的结构/节选/全文/候选动作/实际执行覆盖计数、完整历史展示、3/30/60/500+ 实际数据规模及全部跨领域验收仍未完成。尤其计数必须在实际模型请求预算检查通过并交付后确认，不能简单在工具返回时累加；旧历史缺失记录必须显示未知。后续任务保持未勾选，不作完成声明。
