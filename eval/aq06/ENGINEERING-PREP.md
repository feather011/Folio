# AQ-06 集成候选与离线验收准备

## 候选及移交

集成候选为 `87ad27ef8007d166974d15d9155a61cbbbbf4c40`；相对 `a6db3da` 仅更新浏览器测试夹具，生产代码未变。完整依赖、冻结文件、模型预算、索引和源码指纹见 [candidate-fingerprint.json](candidate-fingerprint.json)。AQ-01 审计资料保留于 `docs/agent-quality/`；AQ-02 22/22、AQ-03～05 各 10/10 是工程任务状态，不能代表真实模型质量通过。AQ-02 原 3.5 的会话历史和来源续问、原 4.5 的 Editing 范围模型对照已明确移交 AQ-06 1.1/1.2；AQ-04 普通/深度策略的真实质量、引用与效率对照同样属于后续 AQ-06。当前 AQ-06 仍为 0/5，未将本阶段离线准备误记为完整验收。

独立 dev schema `aq06-candidate-dev01` 已用 PostgreSQL 18.7、Ollama 0.40.16 和锁定 Qwen embedding 建库并复查：8/8 页面索引就绪、8 chunks，索引摘要 `adff372a6da58a0f9ace77ace5d5efa6315938c4c0d3a2e111414672800c6a1d`。留出集只核对文件 Hash，未运行任务或根据结果调参。实际运行前仍须重新核查索引与配置。

## 最新候选工程结果

- 后端全仓一次运行：983 passed、13 skipped，用隔离 SQLite／真实 PostgreSQL、锁定 tokenizer、真实 Ollama 和 Retrieval Worker；13 项是 SQLite 不支持的语义检索、进程竞争及行锁分支，PostgreSQL 对应分支执行。耗时 763.44 秒。运行期间 E2E 夹具有唯一的测试文件修复，生产代码未变。
- Vitest 100 passed；TypeScript 与 Vite build 通过，保留大 bundle 告警。
- Playwright 八个必要主流程：14 passed，包括 Workspace、会话、取消、Research 与 Curator；使用真实本地 API、隔离数据和 TestModel，不是正式模型质量验收。最初 workspace-session 与 agent-runtime 各有一次失败，根因为共享 E2E TestModel 仍输出旧 `citations` 字段，被 ResearchInlineAnswer 拒绝；保留原日志，更新夹具后原断言分别 2 passed 和 1 passed。重复批次不与最终 14 项相加。
- `eval/aq02` 离线评测工具 31 passed；OpenSpec 严格校验 25 passed、0 failed。
- Docker Compose 从当前生产源码构建独立项目 `folio-aq06-smoke` 与新卷；PostgreSQL、迁移、Web、API 和 Ollama Worker 启动并通过健康检查。通过真实 API 创建合成 Page、保存正文，重启该隔离项目的 API 后读回 Revision 2 和正文。首次构建因默认 PyPI 下载超时失败，按部署文档切换已记录的镜像源后构建成功；未删除任何卷或修改其他项目服务。

## 历史观察性基线

18 次尝试和 19 个预期 Run 的逐项结果见 [V1-OBSERVATION-REVIEW.md](V1-OBSERVATION-REVIEW.md)。10 次运行或链路未完成；正常终态有事实错误。文档记录 Codex 离线初评，不等于冻结规程要求的独立人工审核。历史缺少的确认回读、授权和安全证据仍是未核，实际完整合格率尚不能宣称。旧模型没有不可变构建号，旧基线不具有严格配对资格。

## 下一步授权边界

[费用计划](PLAN.md)提出候选开发集 18 次尝试／19 个 Run 的预算方案。尚未取得该批正式授权，未调用生成模型，账户额度与模型实际可用性尚未验证。独立留出评测、真实模型质量、效率及人工安全核查均未完成，禁止标记最终通过；后续 Sync、Archive 也须另行授权。
