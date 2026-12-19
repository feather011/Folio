# Workspace 回收站验证

## 结果

| 检查 | 执行命令 | 结果 |
| --- | --- | --- |
| 后端全量 | `uv run --locked pytest -q --basetemp <临时目录>` | 50 项通过，覆盖 SQLite 和临时 PostgreSQL 18.7 |
| 前端单测 | `npm.cmd run test` | 9 项通过 |
| 浏览器全量 | `npm.cmd run test:e2e -- --trace on --output <临时目录>` | 8 项通过，使用 Chromium 与独立 SQLite |
| 类型检查和构建 | `npm.cmd exec -- tsc --noEmit`、`npm.cmd run build -- --outDir <临时目录>` | 均通过，构建有大体积产物警告 |
| OpenSpec 严格校验 | `openspec.cmd validate --all --strict` | 6 项通过 |

## 规格核对

- 两种删除方式通过后端及浏览器验证。默认保留直接子项，整棵删除会把节点和后代登记为同一条目。取消确认时浏览器没有发写请求。
- 恢复覆盖原位置、原父级在回收站时回到根目录、已提升子项保持当前位置，以及正文和快照回读。
- 双数据库测试验证了跨所有者和 Workspace 拒绝、活动树隐藏、正文写入拒绝，以及归档、恢复和清空发生中途失败时回滚。
- 清空覆盖重新确认和数据库级正文历史清理。浏览器等确认框打开后，从另一请求加入条目，旧确认返回 `409`，更新范围后才完成清空。
- 对原 5194 预览创建只读备份副本并迁移到 `0004`。比对通过的内容包括原 Workspace ID、父子关系、完整正文历史和 Demo。真实 Chromium 用原令牌进入同一 Workspace 并打开回收站。

浏览器端到端使用独立本机数据库，Demo 的 Agent 路径沿用 Mock。托管数据库、其他浏览器和大规模子树的性能仍待验证。
