# Folio

**面向个人知识管理的 AI 工作台。** 在一个本地工作区里整理笔记、检索资料，并通过三个 Agent 研究问题、修改文档和整理知识。

![Folio 研究报告工作台](docs/media/workspace-research.png)

上图来自隔离浏览器测试，使用合成资料和测试模型。

## 可以做什么

| 模块 | 功能 |
| --- | --- |
| 知识工作台 | 文件夹、BlockNote 页面、标签、内部链接、搜索、版本历史和回收站 |
| Research | 在授权范围内检索和阅读资料，生成带引用的回答或研究报告 |
| Editing | 基于冻结版本生成局部编辑、整页改写或新文档候选，用户审核后确认 |
| Curator | 巡检、比较资料并生成待确认的整理建议和操作方案 |

## 系统架构

```mermaid
flowchart LR
    UI[React 工作台] --> API[FastAPI]
    API --> Knowledge[知识与版本服务]
    API --> Runtime[共享 Agent Runtime]
    Runtime --> Agents[Research / Editing / Curator]
    Agents --> Gateway[Tool Gateway]
    Gateway --> Retrieval[关键词与语义检索]
    Gateway --> Knowledge
    Agents --> Evidence[来源账本 / 引用]
    Agents --> Candidate[编辑候选 / 整理方案]
    Candidate -->|用户审核确认| Knowledge
    Knowledge --> DB[(PostgreSQL / pgvector)]
    DB --> Worker[索引 Worker]
    Worker --> Ollama[Ollama Embedding]
    Worker --> DB
    Runtime --> Model[外部模型 Provider]
```

**技术栈**  Python、FastAPI、Pydantic AI、SQLAlchemy、PostgreSQL、pgvector、Ollama、React、TypeScript、BlockNote、Docker Compose。

- **Agent 执行**：复用 Pydantic AI 的模型与工具循环，由 Folio 管理 Run 准入、预算、取消、租约和流式状态。
- **检索与溯源**：支持关键词、语义与混合检索；来源身份关联页面版本和正文位置，便于回看依据。
- **审慎写入**：编辑和整理先形成候选，确认时重新校验权限和版本，通过领域服务写入。
- **故障处理**：对明确可恢复的请求错误进行有限重试，对超时、额度和部分完成等情况保留相应状态。

更详细的模块划分与调用链见 [架构概览](docs/architecture/overview.md)。

## 本地启动

推荐环境为 Windows、Docker Desktop、Python 3.12、Node.js 24、uv 和 Ollama。本项目定位于本机个人使用，不应直接暴露到公网。

在仓库根目录使用 PowerShell：

```powershell
ollama pull qwen3-embedding:0.6b-q8_0
python deploy/init_local.py
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
docker compose -p folio-personal build migrate web
docker compose -p folio-personal up -d --no-build --wait --wait-timeout 180
```

在 [http://127.0.0.1:5280/](http://127.0.0.1:5280/) 打开工作台。令牌由初始化程序生成，保存在本机 `.env`。模型 Provider 默认关闭，需要使用 Agent 时自行在本机配置 Provider、模型和密钥。

模型摘要校验、初始化细节、备份恢复及升级步骤见 [本地安装手册](docs/operations/local-delivery.md)。页面编辑及知识库操作见 [工作台使用指南](docs/workspace-guide.md)。

## 测试与实际边界

```powershell
# 后端
Set-Location backend
uv sync --locked
uv run --locked pytest -q

# 前端，回到项目根目录后执行
Set-Location ../frontend
npm.cmd ci
npm.cmd test
npm.cmd run build
```

Playwright 和 PostgreSQL 测试需要额外的隔离环境与依赖，详见 [验证记录](docs/validation/v1-delivery-acceptance.md)。

一次真实 MiniMax-M2.7 实验覆盖 30 个案例、90 个 Agent 环节，其中 **84 个正常结束、5 个部分完成、1 个失败**。这是运行状态统计，不是事实准确率。Research 的引用语义仍需人工核对，模型也可能遗漏条件或作出不受资料支持的推断。编辑和整理候选应由用户审核后确认。历史质量验收尚未通过，详见 [交付与限制](docs/validation/agent-quality-final-delivery.md)。

## 目录

```text
backend/    FastAPI、Agent Runtime、领域服务、数据库迁移和测试
frontend/   React 工作台和前端测试
deploy/     本机部署与初始化工具
docs/       架构、操作指南和验证记录
openspec/   规格与变更记录
eval/       评测数据与工具
```
