# Folio KB-05 · 知识库质量审查

2026-11-25。审查基线发现 1 个 P0 与 2 个产品 P1 问题，当时暂不具备冻结条件。修复、验收证据和最终冻结结果见 [KB-05 实施与验收报告](kb-05-implementation-report.md)。

## 基线与阶段交接

- 本地 `main` 在 `aface10`，暂存区为空。本轮开始时记录了完整工作区清单和 77 个产品、迁移及测试文件的 SHA-256。复查哈希全部一致，产品代码保持审查时原样。
- KB-00 至 KB-04 已人工验收。KB-04 的六条 Markdown 要求已合入知识库主规格，8 项任务完成，变更已归档。 [阶段进度](../product/knowledge-base-progress.md) · [知识库主规格](../../openspec/specs/knowledge-workspace/spec.md) · [KB-04 归档](../../openspec/changes/archive/2026-11-25-add-kb-markdown-transfer/tasks.md)
- 测试采用临时 SQLite、一次性本地 PostgreSQL 18 容器及独立浏览器 Workspace。各实验使用合成笔记，没有用实际验收库写入数据。本机证据位于 Git 忽略目录 `.local/kb-05-audit-5e0c317e/`。

| 检查 | 基线运行 | 结果 |
| --- | --- | --- |
| 后端全量 | `uv run --locked pytest -q --tb=short --basetemp <证据目录>/pytest --junitxml <证据目录>/pytest.xml` | 111 通过，SQLite 43、PostgreSQL 43、其他 25 |
| 前端单测 | `npm.cmd run test` | 31 通过 |
| Chromium 全量 | `npm.cmd run test:e2e -- --trace retain-on-failure --output <证据目录>/playwright --reporter=line,html` | 18 通过 |
| 类型及生产构建 | `npm.cmd run build -- --outDir <证据目录>/build` | 通过。主包约 1.98 MB，gzip 598 KB，Vite 报告体积提示 |
| 规格 | `openspec validate --all --strict` | 8 项通过。原 MVP-01 变更有重复条款归档提示 |

Demo 浏览器用例使用 Mock Agent。正式 Workspace 用例连接真实本机 API。草稿配额失败和请求失败是受控注入，回收站、保存响应、迁移、索引和树更新均来自真实实现。专项审查结果保存在 `browser-findings.json`、`backend-findings.json` 和 `editor-perf.json`。

## 审查维度

| 维度 | 核对及结论 |
| --- | --- |
| 功能完整性 | Chromium 回归覆盖登录、默认 Workspace、空树、重名与嵌套节点、保存刷新、草稿恢复、历史对比和恢复、搜索和标签、链接、回收站确认、Markdown 单页和 ZIP 往返。同一身份跨窗口移走页面、超深目录与同名导入分支存在下列问题。 |
| 数据可靠性 | 页正文和反向引用在同一事务保存，版本 CAS 阻止并发覆盖。历史恢复重建引用并添加快照。软删及恢复保留回收树和关联，按确认范围永久删除。导入故障注入会回滚批次，并发重复应用只成功一次。草稿写入失败与页面失效组合存在 P0。 |
| 数据模型与安全 | 核对 FastAPI 从本机令牌取得 owner、服务再验证 Workspace，节点和标签用同 Workspace 条件定位，树和标签的复合外键防止错配，版本和导入来源有唯一主键。引用目标故意保留失效 ID 和标题快照，服务过滤有效目标。SQLite 开启外键，PostgreSQL 写入使用 Workspace 行锁。本机用例覆盖错误令牌、其他用户或 Workspace、回收项和暂存批次。托管认证、RLS 及非本机代理部署仍在验证范围之外。 |
| 产品体验 | 检查桌面 1280 × 800、窄屏 390 × 640、空白页、保存状态、失效页面、危险操作确认、Markdown 预览键盘导航。普通失败大多有恢复入口，首次页面读取缺原位重试，窄屏长标题会横向溢出。 |
| 性能 | 实测现有 SQLite 工作区读取、正文搜索、标签、反向引用、ZIP 及大页编辑。主要增量成本来自全文读取扫描和完整树响应。见下方测量。 |
| Agent 准备 | 正式知识库具备稳定身份、按权限读取已保存正文及版本、页面关系和操作溯源基础。后续接入仍需 Context 级授权边界，见下方说明。 |

## 问题分级与建议处置

| 编号 | 等级 | 可复现证据 | 建议决定 |
| --- | --- | --- | --- |
| KB05-01 | P0 | 合成草稿写入遇到浏览器配额异常。另一会话把对应 Page 移入回收站，当前会话保存返回 404，知识树刷新后编辑器卸载。本机草稿副本为 0，恢复回收项只得到已保存的版本 1。 | 冻结前修复。保留当前草稿及复制入口，直到安全交接或明确放弃，恢复页面后重新核对版本。 |
| KB05-02 | P1 | 根目录页的单页导出最初返回 200。创建另一条 25 层文件夹分支后，单页导出返回 422，同一页正文仍返回 200。单页走了整库路径规划。 | 冻结前修复。单页使用独立的文件名规划，完整 ZIP 继续执行自己的限制。 |
| KB05-03 | P1 | Folio ZIP 清单里的两个同名 Folder 有不同路径，目的地只已有一个同名 Folder。选择「改名并新建」后预览两项均为 `reuse`，两篇子页落到同一父级，警告为零。 | 冻结前修复。一个目标 Folder 在单批中最多被一条源分支复用，其余按所选策略预览和执行。 |
| KB05-04 | P1 · 规格 | 知识库主规格仍有「只删无子项」旧条款。回收站和 KB-03 的已验收行为仍在活动增量内，MVP-01 另有重复条款提示。 | 冻结前完成语义核对和规格同步，保护后续已验收条款。 |
| KB05-05 | P2 | 首次 Page GET 注入 503，页面显示错误。再次点同一节点无请求，切换到另一页再返回可恢复。 | 纳入本次小修，复用原查询提供重试。 |
| KB05-06 | P2 | 390 px 窄屏打开 117 字符连续标题时，主区可视宽 390 px，内容滚动宽 1,313 px。 | 纳入本次小修，页面标题换行，保留知识树省略显示。 |
| KB05-07 | P2 | 250 页至 5,000 页时，本机 SQLite 正文搜索中位从 19.8 ms 增到 264.5 ms，树接口从 9.3 ms 增到 201.2 ms。现有语义仍通过，缺少实际大库的交互延迟预算。 | 暂缓索引和树虚拟化。保留基线，等实际容量和使用数据支持后做专项优化。 |
| KB05-08 | P3 | 预览使用进程内短期暂存，Markdown 支持子集内往返。第三方工具、其他浏览器、超大库和多进程未实测。 | 作为已知限制保留，超出本次冻结的本机单用户范围。 |

代码定位见 [草稿保存失败](../../frontend/src/page-editor.tsx#L82) · [页面选择与错误](../../frontend/src/knowledge-workspace.tsx#L105) · [单页导出路径](../../backend/folio/markdown_transfer.py#L22) · [导入复用分支](../../backend/folio/markdown_import.py#L306) · [长标题样式](../../frontend/src/styles.css#L75) · [回收站增量](../../openspec/changes/archive/2026-11-25-add-workspace-trash/specs/knowledge-workspace/spec.md)。

## 性能实测

本机 SQLite 合成 Workspace，每页约 2.7 KB 已保存文本，100 个标签，查询的单一标签命中 10 页，反向引用有一个来源。API 经 FastAPI TestClient，含 JSON 解码，五次请求中位数，非压测。

| 页数 | 知识树 | 正文搜索 | 标签与关键词 | 反向引用 |
| ---: | ---: | ---: | ---: | ---: |
| 250 | 9.3 ms | 19.8 ms | 10.9 ms | 8.0 ms |
| 2,000 | 28.9 ms | 106.6 ms | 20.6 ms | 12.2 ms |
| 5,000 | 201.2 ms | 264.5 ms | 44.9 ms | 21.4 ms |

250 页 Workspace 导出快照中位 32.4 ms。250 文件 ZIP 约 41 KB，后端解包中位 9.9 ms。完整浏览器转换和往返已有功能证据，以上时间覆盖快照读取和 ZIP 解包。Chromium 对约 89 KB 和 1 MB 的两种草稿各输入五次，`localStorage.setItem` 分别为 0.1–0.4 ms 和 2.6–3.0 ms。此测量只计实际存储调用，编辑器渲染、序列化和冷启动需另行测量。

## Agent 接入条件

- Page ID 跨重命名、移动和回收恢复保持稳定。读接口返回已保存版本，历史版本可供标注引用时的正文快照。回收站恢复保留历史，永久删除的快照随当前语义删除。
- 现有 `KnowledgeTreeService.read_page`、`read_revision` 与 Workspace、活动节点校验可以作为读能力的基础。未来 Context Service 要先验证 Context 与 Workspace 归属，再对每次访问核对显式资料集合和当前授权。Workspace 全库搜索、树或反向引用只能在 Context 允许的子集内消费。
- 内链和反向引用提供稳定关系。后续引用证据可带 Workspace、Page ID、正文版本及必要标题；已删除目标需要按当时授权或当前可用性标注。
- 当前正式 Workspace 与 Demo Agent 路由隔离，Demo 工具读取样例笔记。正式 Agent 尚需自己的授权和提案服务。任何知识修改都应经用户审核与版本冲突检查。共享权限、撤销后历史可见性和永久删除后的证据保留仍待产品确认。 [产品决定](../product/product-brief.md) · [Context 主规格](../../openspec/specs/context-workspace/spec.md) · [Agent 治理主规格](../../openspec/specs/agent-governance/spec.md)

## 修复后验收清单

1. 用两个会话验证草稿在并发删除、配额失败和版本冲突后的保留、复制、恢复及归属隔离。
2. 验证单页导出和 Workspace ZIP 独立生效，验证同名分支的跳过与改名、跨目录链接、重复导入与事务回滚。
3. 验证窄屏长标题、错误原位重试、危险操作确认和 KB-00 至 KB-04 主流程。
4. 复跑完整自动化与严格规格校验，处理全部 P0/P1，记录 P2/P3 决定。人工验收通过后冻结、同步并归档。

修复规格和实施顺序见 [KB-05 Proposal](../../openspec/changes/archive/2026-11-25-harden-knowledge-base-before-freeze/proposal.md) · [设计](../../openspec/changes/archive/2026-11-25-harden-knowledge-base-before-freeze/design.md) · [任务](../../openspec/changes/archive/2026-11-25-harden-knowledge-base-before-freeze/tasks.md)。
