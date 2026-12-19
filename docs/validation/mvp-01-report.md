# MVP-01 自动化验证报告

本轮用独立 SQLite 和回环地址上的临时 PostgreSQL 18.7 验证正式 Workspace。Playwright 通过 Chromium、Vite、FastAPI 和独立 SQLite 执行真实的知识库操作。Demo 的编辑、保存与 Markdown 往返也走实际服务，Agent 事件流使用 Mock。

| 检查 | 实际执行命令 | 通过 | 失败 | 跳过 |
| --- | --- | ---: | ---: | ---: |
| Pytest 全量 | `uv run --locked pytest -q --basetemp <临时目录>` | 38 | 0 | 0 |
| Vitest 全量 | `npm.cmd run test` | 9 | 0 | 0 |
| Playwright 全量 | `npm.cmd run test:e2e -- --trace on --output <临时目录>` | 7 | 0 | 0 |
| TypeScript | `npm.cmd exec -- tsc --noEmit` | 通过 | — | — |
| Vite 生产构建 | `npm.cmd run build -- --outDir <临时目录>` | 通过 | — | — |
| OpenSpec 严格校验 | `openspec.cmd validate --all --strict` | 5 | 0 | 0 |

后端测试用 `FOLIO_TEST_POSTGRES_URL` 指向一次性 PostgreSQL 容器，各测试使用独立 schema。迁移验证保留了已有 Demo 记录。Vite 构建报告了大体积产物警告。

## 与规格核对

| 场景 | 验证证据 |
| --- | --- |
| 本机身份和默认 Workspace | 错误令牌被拒绝，刷新进入同一 Workspace，退出清理会话。后端验证开发模式开关、伪造所有者、另一所有者及同一所有者下不同 Workspace 的边界。 |
| 创建、重命名和导航 | Folder 和 Page 在树中嵌套，重名节点以 ID 区分。刷新后仍能看到改名后的节点并打开正确的页面。 |
| 正文和版本 | 保存后刷新可以读回正文，版本历史只包含正文。两个浏览器上下文基于同一版本保存，后者收到 `409` 并保留草稿。 |
| 移动和循环防护 | 浏览器按 ID 选择重名目标并移动带子树的 Folder，刷新后检查层级和已保存正文。移动 Page 到根目录时保留草稿和选中状态。后端验证同 Workspace 约束、父级类型和非法移动。 |
| 删除 | 非空 Folder 和 Page 被拒绝。浏览器通过按钮与 Esc 取消时没有发出删除请求。确认后正文、节点和所有版本均无法读取。通过 SQL 查询确认该页快照行已清除，其他页面保留。 |
| 并发和回滚 | SQLite 和 PostgreSQL 均验证对向移动及创建子项与删除父级的竞争。测试在 SQL 写入后注入异常，验证父级、页面和已级联删除的快照均恢复到事务前状态。 |

## 验收与边界

可按 [README 的移动与删除步骤](../../README.md#移动和删除)在独立预览环境用临时笔记验收。浏览器截图和 Trace 保存在 Git 忽略的本机目录。本轮的浏览器矩阵为 Chromium 加 SQLite，PostgreSQL 覆盖到服务和事务层。公网认证、托管数据库、其他浏览器及大树压力测试仍待验证。
