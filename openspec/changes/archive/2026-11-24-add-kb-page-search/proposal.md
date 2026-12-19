# KB-01 · Workspace 页面搜索

## Why

现有知识树能浏览和编辑页面，笔记增多后需要通过关键词直接定位。KB-00 确认正式知识库缺少搜索端点和界面。

## What Changes

- 在当前 Workspace 搜索活动 Page 的标题及最新已保存的正文文本，支持中文词和英文关键词。
- 在知识库侧栏展示标题、匹配摘要和路径。点击结果打开对应页面，沿用现有离开草稿提示并展开到目标节点。
- 输入防抖并显示加载、空结果和失败重试状态。搜索与 Agent 对话独立。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `knowledge-workspace` 为主规格中的独立搜索定义 Workspace 隔离、匹配范围、结果和交互行为。

## Impact

复用当前 FastAPI、SQLAlchemy、SQLite、PostgreSQL、React 和 TanStack Query。读取已有节点和正文快照。KB-02 至 KB-05 保留在任务路线中。
