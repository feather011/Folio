# KB-03 · 标签与双向链接

## Why

目录只表达页面在树中的位置。KB-03 让用户能用标签按主题筛选已保存的知识，并在正文中建立可跳转、可回溯的页面关联。

## What Changes

- 增加 Workspace 级标签管理、页面多标签和标签筛选。关键词与标签同时存在时，两者共同约束结果。
- 在正式 Page 编辑器内搜索并插入内部页面链接。有效目标显示实时标题；回收站和永久删除状态保留可辨识的显示文本。
- 在页面中显示按来源去重的反向引用及来源路径。保存正文和恢复历史版本都会同步更新当前引用。
- 沿用现有认证、树导航、草稿和快照事务。保持旧 BlockNote 正文兼容。

## Capabilities

### New Capabilities

沿用现有知识库能力边界。

### Modified Capabilities

- `knowledge-workspace` — 补充 Workspace 标签、组合检索、页面内部链接及反向引用的权限和生命周期。

## Impact

- FastAPI 新增标签及链接查询接口，扩展已有搜索、正文保存和恢复路径。
- Alembic 新增标签、页面标签和当前页面引用关系表。原正文快照继续存为 BlockNote JSON。
- React 的知识树、搜索、正式编辑器和页面详情新增相应入口。技术验证 Demo 继续使用原编辑器配置。
- 本 Change 的产品边界是用户任务中确认的标签和页面引用。标签名称归一、单个筛选标签及回收时保留关联作为设计方案待审。Properties 类型、Markdown 内链兼容、知识图谱、Agent 和 Context Workspace 不在本 Change 内。
