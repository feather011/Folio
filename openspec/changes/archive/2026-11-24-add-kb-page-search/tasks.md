# KB-01 · 页面搜索任务

## 1. 检索和权限

- [x] 1.1 新增正式 Workspace 搜索 API，提取可见的 BlockNote 正文，返回排序后的标题、摘要和路径。用 Pytest 验证标题、正文、多个结果、空结果、最新版本和回收站排除。
- [x] 1.2 复用后端身份及 Workspace 归属校验。用 Pytest 验证无效令牌、其他所有者及同所有者不同 Workspace 的隔离，核对 API 使用说明。

## 2. 界面和导航

- [x] 2.1 接通搜索输入、防抖、加载、空结果和失败重试。用 Vitest 验证当前关键词的结果状态，用真实浏览器验证防抖和失败恢复。
- [x] 2.2 点击结果时复用现有切页保护，展开目标祖先，保存或树变更后更新搜索结果。用 Playwright 验证打开与定位、取消离开草稿及保存后可搜索。

## 3. 验收

- [x] 3.1 跑 Pytest、Vitest、Playwright、TypeScript、Vite 和 OpenSpec 严格校验，逐项核对规格并记录实测环境、迁移适用性和人工验收步骤。

## Workflow follow-up

- 2026-11-24 用户人工验收通过，纳入 Knowledge Base 阶段交接。
