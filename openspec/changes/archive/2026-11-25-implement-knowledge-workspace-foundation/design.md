# MVP-01 Design

## Context

已验收的 Demo 在 `frontend/src/workspace.tsx` 中加载一条固定样例，使用 BlockNote 编辑器和 TanStack Query。在 `backend/folio/knowledge.py` 中，SQLAlchemy 已支持 JSON/JSONB、显式提交和比较版本后更新。MVP-01 复用这些运行过的能力。现有 `demo_notes` 包含用户验收时保存的编辑，验收用数据需要保留。

## Goals / Non-Goals

- 让正式 Workspace 从用户身份开始贯通导航、编辑、持久化和回读，并明确同一事务中必须成立的约束。
- 保持 SQLite 的本机运行方式，同时用实际 PostgreSQL 复测迁移、归属和并发行为。托管接入、历史界面和本期其他边界见 [proposal](proposal.md)。

## Decisions

### 模块与复用

| 层 | 计划涉及的模块与职责 |
| --- | --- |
| React | 复用 `frontend/src/workspace.tsx` 的布局与 BlockNote schema。加入本机令牌入口、知识树、节点操作和按 Page ID 挂载的编辑器。TanStack Query 管理服务端树和已保存页面，编辑器持有当前草稿。 |
| FastAPI | `backend/folio/main.py` 注册知识 API，新增窄身份依赖和知识路由。响应统一返回可识别的权限、移动、删除及保存错误。 |
| 应用服务 | 沿用 SQLAlchemy engine、BlockNote 数据结构和比较版本的思路。服务执行归属校验、树写入、正文版本事务。旧样例读取继续由 Demo 路径负责。 |
| 数据库 | 在 `backend/migrations/versions/` 增量增加 `workspaces`、`workspace_nodes` 和 `page_revisions`。`demo_notes` 仍由既有迁移和 Demo 使用。 |

### 身份与归属

本机令牌仅供本地开发。显式启用该模式时，开发前端与 API 绑定回环地址，后端配置一个令牌和稳定的所有者 UUID。其他运行模式禁用该令牌认证。前端让用户输入令牌，通过 `Authorization: Bearer` 发送，凭证仅在当前标签页的 `sessionStorage` 中延续到刷新，退出时清理令牌和查询缓存。令牌只存在于本机配置和该标签页，前端产物和日志均不包含它。

认证依赖在后端验证凭证，从可信认证上下文取得 `owner_id` 并传给应用服务。请求中的 `owner_id` 无法改变调用者身份。每次读写都按该身份和 Workspace 校验归属，包括默认 Workspace 初始化、节点列表、页面、历史版本以及创建和移动的父级目标。范围内的缺失资源与范围外 ID 使用同样的 `404`。后续身份提供方可接入同一服务端认证边界。

首次访问使用幂等的默认 Workspace 初始化请求。同一所有者可拥有多条 Workspace 记录，数据库只允许每位所有者有一个默认 Workspace。测试用两个分别配置所有者的应用实例共享数据库，验证每个请求只接触调用者有权访问的数据。

默认知识库入口开启受保护的业务路由。现有 Demo 以显式本机验证模式运行并保留独立 API。应用服务用相同的数据库连接机制，资料通过各自的表和路由访问。

### 数据关系与事务

```mermaid
erDiagram
    OWNER ||--o{ WORKSPACE : owns
    WORKSPACE ||--o{ WORKSPACE_NODE : contains
    WORKSPACE_NODE o|--o{ WORKSPACE_NODE : parents
    WORKSPACE_NODE ||--o{ PAGE_REVISION : stores
```

`OWNER` 代表身份依赖解析出的 UUID。本阶段无需账户表。Workspace 根由 `parent_id = NULL` 表示。Folder 和 Page 共用 `workspace_nodes`，字段为节点 ID、Workspace ID、父节点 ID、类型、名称，以及只对 Page 有值的当前正文版本号。`page_revisions` 用 `(page_id, revision)` 唯一定位快照，保存 BlockNote JSON 和产生时间。SQLite 用 JSON，PostgreSQL 用 JSONB。

| 决定 | 约束及理由 |
| --- | --- |
| 单父级知识树 | 用父级外键表达结构，索引 Workspace 和父节点查询。用组合外键约束父节点与子节点同属一个 Workspace，启用 SQLite 外键检查。允许同级名称相同。数据库、API 和前端选中状态均以唯一节点 ID 标识节点，名称用于展示和排序。移动选择中用附加标识区分同名项。 |
| 结构变更 | 创建、移动和删除在同一 Workspace 内串行核验并提交。PostgreSQL 锁 Workspace 行，SQLite 在结构读取前取得写事务。移动时从目标向上遍历，检查自环、后代和父级类型。对子项的直接引用使用限制删除，应用同时返回明确的非空错误。 |
| 页面版本 | 创建页面时写入第 1 版空正文。保存时以客户端基准版本对当前记录做条件更新，并在同一事务追加正文快照。失败时回滚两者。标题、父级和其他节点元数据保存在节点记录中，改名或移动不增加正文版本。历史 API 只读，本期无恢复入口。 |
| 删除 | 用户发起删除叶子 Page 后，界面明确提示页面和所有正文历史将永久删除，用户再次确认后才发送请求。取消或关闭确认框时保留数据。删除事务由正文版本外键级联删除该页历史，操作不可通过 Folio 恢复。非叶节点返回冲突并引导用户处理子项。 |

父级引用支持本期的树查询和节点移动。路径索引与手动排序留待有需求时设计。正文快照会占用更多存储，历史正文按单版本读取，知识树响应只携带导航元数据。

### 核心流程与 API

```mermaid
flowchart LR
    User[用户] --> UI[知识树或 BlockNote]
    UI -->|令牌和操作| API[FastAPI]
    API -->|已验证的所有者| S[知识应用服务]
    S -->|归属校验与事务| DB[Workspace 节点与正文版本]
    DB --> S
    S -->|成功或冲突| API
    API --> UI
```

- **进入与导航。** 验证令牌后，`POST /api/workspaces/default` 初始化或返回默认 Workspace，`GET /api/workspaces/{workspace_id}/nodes` 加载导航。点击 Page 后独立读取正文，Folder 仅展开子节点。切换页面前提示有未保存的草稿。
- **整理知识树。** 在 Workspace 的 `nodes` 路由创建节点，通过节点的 `PATCH` 或 `DELETE` 重命名、移动或删除。`PATCH` 省略父级表示保留位置，显式传 `null` 移到根。操作成功后刷新树，失败保留已保存状态。循环、父级类型冲突和非空删除返回 `409`。
- **保存。** `GET /api/workspaces/{workspace_id}/pages/{page_id}` 返回正文及版本。`PUT` 提交 BlockNote JSON 和基准版本。成功时更新页面缓存与编辑器版本。`409` 时显示错误并保留草稿，用户可先复制编辑内容，再明确确认加载最新版本。
- **版本读取。** 页面下的 `revisions` 路由提供版本列表，`revisions/{revision}` 返回指定正文快照。两个入口都沿用页面归属校验。版本号和生成时间随正文版本记录，标题和位置从当前节点读取。

## Risks / Trade-offs

- 两个合法检查同时执行可能形成树环。用 Workspace 级结构事务串行化，并用并发测试覆盖对向移动以及创建子节点与删除父节点竞争。
- 慢响应或缓存刷新可能覆盖另一个页面的草稿。用 Page ID 区分编辑器和查询键，后台回包只更新匹配页面，保存冲突不替换草稿。
- SQLite 与 PostgreSQL 实际约束不同。用两种本地引擎验证外键、迁移和事务；托管权限和多用户登录留给对应变更验收。

## Migration Plan

在 `0001` 之后新增迁移，保留 `demo_notes` 行、版本和正文。首次认证创建正式空 Workspace，不复制样例。用带已修改样例的数据库和全新数据库分别验证升级，并在一次性数据库验证回退。含正式笔记的数据库回退会移除本次新增表，需单独批准并备份。
