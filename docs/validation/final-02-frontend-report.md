# FINAL-02 前端体验实施与验证报告

## 结论

FINAL-02 的共享工作区产物视图、聊天滚动层级和窄屏布局已落地。普通聊天、短工具活动及引用仍留在会话中；研究报告、Proposal、编辑候选、Curator 方案/关系图和授权资料预览使用主工作区的统一 `WorkspaceArtifactHost`。没有改动 Agent 业务规则、API、权限、数据库或持久化契约。

## 实际架构

```mermaid
flowchart LR
  Nav[Knowledge navigation] --> Shell[KnowledgeWorkspace shell]
  Shell --> View[WorkspaceViewState\ncenter artifact identity only]
  Shell --> Doc[Mounted document/editor]
  Shell --> Host[WorkspaceArtifactHost]
  Shell --> Agent[SessionPanel\nSession, Run, transcript, composer]
  Host --> Research[Research report]
  Host --> Edit[Proposal / page draft]
  Host --> Curator[Curator plan / relationship map]
  Host --> Source[Authorized page preview]
  Host --> API[Existing authorized API routes]
```

`WorkspaceViewState` 只记录当前中心区域展示的 artifact identity，不复制 Page、Revision、Session 或 Run 数据。`KnowledgeWorkspace` 同时保留文档编辑器与 Session 面板的组件生命周期，打开产物只切换中心区域；ArtifactHost 通过现有 API 重新读取并重新授权持久化内容。

| 关注点 | 实现位置 |
| --- | --- |
| 工作区产物状态与 reducer | [workspace-view-state.ts](../../frontend/src/workspace-view-state.ts)、[workspace-view-state.test.ts](../../frontend/src/workspace-view-state.test.ts) |
| Shell、Editor 与 ArtifactHost 装配 | [knowledge-workspace.tsx](../../frontend/src/knowledge-workspace.tsx)、[workspace-artifact-host.tsx](../../frontend/src/workspace-artifact-host.tsx) |
| 对话、历史产物入口与固定输入区 | [session-panel.tsx](../../frontend/src/session-panel.tsx) |
| Proposal / Curator / 页面预览适配 | [proposal-review.tsx](../../frontend/src/proposal-review.tsx)、[curation-plan-review.tsx](../../frontend/src/curation-plan-review.tsx)、[curator-relationships.tsx](../../frontend/src/curator-relationships.tsx)、[editing-page-draft.tsx](../../frontend/src/editing-page-draft.tsx) |
| 设计 Token、滚动与响应式规则 | [workspace-redesign.css](../../frontend/src/workspace-redesign.css) |

### `flushSync` 处理

浏览器回归中，BlockNote 0.57 的外部 HTML 渲染路径会同步执行损失性 Markdown 转换，触发 React `flushSync` 生命周期告警。Folio 在 [page-editor.tsx](../../frontend/src/page-editor.tsx) 将这项派生转换合并到下一帧，避免在 React 生命周期内同步触发；没有屏蔽 Console，也没有改写 BlockNote 文档 Schema。该回归已纳入工作区浏览器验收。

## 浏览器与视觉证据

Playwright 使用隔离 Workspace API 和确定性 TestModel；截图保存在 Git 忽略目录 `.local/final-02-evidence/`，不会混入代码提交。

| 页面状态 | 视口 | 证据 |
| --- | ---: | --- |
| 空工作区 | 1920×1080 | [workspace-empty.png](../../.local/final-02-evidence/workspace-visual/workspace-visual-acceptanc-f692d-gainst-an-isolated-real-API-workspace-visual/workspace-empty.png) |
| 空工作区 | 1440×900 | [workspace-empty-1440x900.png](../../.local/final-02-evidence/workspace-visual/workspace-visual-acceptanc-f692d-gainst-an-isolated-real-API-workspace-visual/workspace-empty-1440x900.png) |
| 文档阅读 / 编辑 | 1920×1080 | [document-reading.png](../../.local/final-02-evidence/workspace-visual/workspace-visual-acceptanc-f692d-gainst-an-isolated-real-API-workspace-visual/document-reading.png)、[document-editing.png](../../.local/final-02-evidence/workspace-visual/workspace-visual-acceptanc-f692d-gainst-an-isolated-real-API-workspace-visual/document-editing.png) |
| Agent 对话 / 编辑模式 | 1440×900 | [agent-conversation.png](../../.local/final-02-evidence/workspace-visual/workspace-visual-acceptanc-f692d-gainst-an-isolated-real-API-workspace-visual/agent-conversation.png)、[agent-editing-mode.png](../../.local/final-02-evidence/workspace-visual/workspace-visual-acceptanc-f692d-gainst-an-isolated-real-API-workspace-visual/agent-editing-mode.png) |
| 研究报告、引用 | 1280×720 | [artifact-research-report.png](../../.local/final-02-evidence/research-agent/research-agent-reviews-edi-b72d2-lation-does-not-admit-a-Run-research-agent/artifact-research-report.png) |
| Curator 整理方案 | 1280×720 | [curator-plan-artifact.png](../../.local/final-02-evidence/curator-plan-review/curator-plan-review-Curato-c1fbd-s-its-receipt-after-refresh-curator-plan-review/curator-plan-artifact.png) |
| 知识关系图 | 1920×1080 | [artifact-curator-relationship-map.png](../../.local/final-02-evidence/workspace-visual/workspace-visual-acceptanc-f692d-gainst-an-isolated-real-API-workspace-visual/artifact-curator-relationship-map.png) |
| 来源资料预览 | 1280×720 | [artifact-curator-source-preview.png](../../.local/final-02-evidence/curator-agent/curator-agent-Curator-rend-79054-ort-and-opens-a-source-Page-curator-agent/artifact-curator-source-preview.png) |
| 窄屏工作区、导航和 Agent | 900×700、640×800、390×844 | [全部窄屏截图目录](../../.local/final-02-evidence/workspace-visual/workspace-visual-acceptanc-f692d-gainst-an-isolated-real-API-workspace-visual/) |

实际检查了空态、阅读、编辑、Research 对话与引用、Curator 方案及地图、资料预览和三档窄屏。页面无水平溢出；输入区固定；展开的产物在切换窄屏并返回桌面后仍可见，原编辑器和未保存草稿仍挂载。已读取截图核对层级与边界。Proposal Diff 由真实 API 浏览器用例覆盖；其验收数据目录属于既有本地资料，本轮未改写。

## 测试证据

- **Vitest：** 26 个测试文件、96 项通过。
- **Playwright：** 所有非 Live 项目按项目串行运行，共 45 项通过。范围包含 Knowledge、Workspace、Session、Runtime 取消、Research、联网 Evidence、Curator 关系图与整理方案。两个旧用例从内嵌预览改为断言中央 ArtifactHost，保留来源正文、版本、授权隐藏、方案执行和刷新回读断言。
- **Live Provider：** `curator-live` 的 5 项真实模型测试未运行，避免在 UI 回归中发起付费模型调用；本阶段没有声称真实模型验证。
- **TypeScript / Vite：** `pnpm build` 通过（包含 `tsc --noEmit`）。Rollup 报告主入口约 2.99 MB、若干大 chunk；这是已知拆包优化项，不影响构建成功。
- **后端基线：** FINAL-02 无后端代码变更。沿用本轮基线回归记录：805 passed、9 skipped；跳过项来自数据库特定分支，PostgreSQL 对应路径另行运行。此回归不是由 UI 改动触发的重新测试。
- **OpenSpec：** `openspec validate --all --strict` 14 项通过，0 失败。
- **浏览器 Console / 请求：** 工作区视觉及 Curator API 用例断言页面异常为空，非预期失败请求为空；Playwright/Node 自身输出的 `NO_COLOR`/`FORCE_COLOR` 提示不是应用 Console 错误。

## 需求追踪

| 需求 | 实现 / 验证 |
| --- | --- |
| 统一 ArtifactHost 与中心视图状态 | `workspace-view-state` 单测；Research、Proposal、Editing draft、Curator plan/map、page preview API 浏览器用例 |
| 不丢编辑器和草稿 | `workspace-visual-acceptance.spec.ts` 在打开地图和改变视口时检查已挂载编辑器及本地草稿 |
| 历史产物重开与不可用隐藏 | Research、Proposal、Curator 刷新/历史入口用例与既有权限回归 |
| 单主滚动、固定输入 | 工作区长聊天滚动锚点浏览器断言，窄屏截图和输入可见性断言 |
| 响应式抽屉与单视图 | 900×700、640×800、390×844 的导航/Agent 切换及水平溢出检查 |
| 原有业务边界 | 无后端、API、数据库、权限、Agent 业务或持久化代码修改；BlockNote Schema 未改 |

## 已知限制

1. 本地 Deterministic TestModel 证明页面与 API 契约，不代表真实生成模型质量或模型流式性能。
2. 活动 Run 与打开/关闭旧产物的组合由组件生命周期隔离保障，Runtime 取消回归单独通过；本轮没有制造额外的真实模型长运行来重复验证该组合。
3. `curator-live` 五项、Supabase/生产数据、真实负载性能未验证。
4. 生产构建包含较大的编辑器/语言资源 chunk，列入后续性能阶段；本轮未进行拆包重构。

## Git 与收口边界

FINAL-02.1 功能切片已建立本地 Commit `914c67f`（`feat(frontend): unify workspace and polish agent composer`）。本轮人工验收已通过；规格同步、归档位置为 `openspec/changes/archive/2026-12-09-final-02-frontend-experience/`。未纳入本次功能 Commit 的用户环境改动 `AGENTS.md`、`.vite/`、`frontend/.local-evidence-proposal-results/`、`frontend/pnpm-lock.yaml` 保持未清理；项目进度及本报告在后续收口文档 Commit 中更新。

## FINAL-02.1 最终视觉与交互打磨

### 本轮调整

- Agent Composer 现在由一个共享表面承载资料范围、模式/联网/工具/运行状态和输入框；窄屏允许操作项自然换行，聊天主滚动区和固定输入区结构未变。
- 新用户的 Agent 面板默认宽度从 390px 调整为 420px；已有本地保存宽度继续沿用，用户手动拖动调整能力不变。
- 导航树、最近打开、知识库分组标题和操作项提高字号与对比度，新增“最近打开/知识库”间距分组。
- ArtifactHost 收敛重复的“工作区产物”眉题和部分重复子标题；提案、草稿、关系图的业务内容和操作保留。关系地图的筛选、页面、链接和标签层级使用更清楚的文字颜色、字号及轻分隔线。
- 空状态、会话消息、运行状态及页面保存反馈提高可读性；不改变 API、数据、Agent 业务规则或 BlockNote Schema。

### 视觉证据

新的截图保存在 Git 忽略目录 `.local/final-02.1-evidence/final2/`，包含 1920×1080、1440×900、1280×720、900×700、640×800 和 390×844 状态。代表截图：

- [1440×900 Composer](../../.local/final-02.1-evidence/final2/workspace-visual-acceptanc-f692d-gainst-an-isolated-real-API-workspace-visual/final-02.1-agent-composer-1440x900.png)
- [1280×720 Composer](../../.local/final-02.1-evidence/final2/workspace-visual-acceptanc-f692d-gainst-an-isolated-real-API-workspace-visual/final-02.1-agent-composer-1280x720.png)
- [390×844 窄屏 Agent](../../.local/final-02.1-evidence/final2/workspace-visual-acceptanc-f692d-gainst-an-isolated-real-API-workspace-visual/narrow-agent-390x844.png)
- [关系地图 ArtifactHost](../../.local/final-02.1-evidence/final2/workspace-visual-acceptanc-f692d-gainst-an-isolated-real-API-workspace-visual/artifact-curator-relationship-map.png)

与此前 `.local/final-02-evidence/` 中的工作台截图对照，Composer 从分散控件改为统一面板，导航层级更容易扫读；现有 ArtifactHost 不再重复外层标题/卡片，内容仍在中央工作区独立展示。窄屏截图检查了水平溢出和输入操作，均通过。截图使用隔离 Workspace API 与确定性 TestModel，不代表真实模型质量验收。

### 本轮验证

- TypeScript：`tsc --noEmit` 通过。
- Vitest：26 个测试文件、96 项通过。
- Playwright：工作区视觉验收 1 项、Curator 计划 2 项、关系图 1 项、Research Agent 3 项，共 7 项通过；视觉用例检查桌面及 900×700、640×800、390×844，断言 Composer 横向无溢出并确认会话输入可见。
- Vite production build：通过；保留既有大 chunk 提示，未处理拆包。
- OpenSpec strict：14 项通过，0 失败。
- 测试使用隔离服务；Playwright 启动输出中的 Node `NO_COLOR`/`FORCE_COLOR` 提示不属于页面 Console 错误。

### 边界

只完成 FINAL-02.1 视觉与交互收尾，不改 Agent Runtime、业务 API、权限、数据库、持久化和滚动架构。真实 DeepSeek/Provider 路径不属于本轮验证。已完成视觉人工验收并经授权 Sync/Archive。
