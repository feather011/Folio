# Design

## Context

[数据库配置](../../../backend/folio/knowledge.py#L12)默认使用 `backend/folio.sqlite3`，可由 `FOLIO_DATABASE_URL` 或[应用工厂参数](../../../backend/folio/main.py#L23)覆盖。当前本机验收目录保留独立的 `workspace.sqlite3`，本次未连接运行实例核验其当前 DB 配置。PostgreSQL 使用同一 SQLAlchemy Engine 和现有 Alembic 业务迁移链。当前仓库认证仅有 [loopback 开发身份](../../../backend/folio/auth.py#L17)，托管身份映射和 Supabase 兼容性待验证。POC-02 的合成数据不代表生产质量。

`workspace_nodes` 保存标题、父级、当前 revision 和回收状态，`page_revisions` 保存不可变 BlockNote JSON。正文保存和恢复经同一 `_append_page_revision`。Page 创建、标题、Markdown apply 和回收站各有独立写入口。沿用 [Knowledge Workspace 主规格](../../specs/knowledge-workspace/spec.md) 和既有[字面搜索](../../../backend/folio/knowledge_tree.py#L316)。

## Goals / Non-Goals

**Goals:** 在统一 PostgreSQL 中让知识写入与索引意图原子提交；提供可追溯 Page/正文位置的单 Profile 混合检索、独立 Worker、安全的失效/清理和请求级覆盖降级；保留 SQLite 既有功能。

**Non-Goals:** Agent、Context Workspace、在线跨库同步、通用多 Provider、在 V1 实现双 Profile、在线模型升级或动态追赶、部署或变更现有搜索契约。未来模型升级仍采用用户已确认的动态追赶策略，V1 只预留兼容边界。本轮是 RET-01 规划；仓库未定义 RET-02～RET-06 与能力的对应关系，不将下列工程切片擅自映射到那些编号。

## Decisions

### 1. 同库事务与异步投影

知识表和下述五表在**同一 PostgreSQL 数据库**，共用 Engine/事务管理；知识写入口把现有 Session 传入索引意图服务，禁止内部另开 Session 假定原子提交。正文持久化/回收变更 + 期望输入 + queued intent 在同一事务提交或回滚。分块和 Ollama 调用在业务事务外执行，向量批写和激活各使用独立短事务。既有 SQLite 路径保留，不因 PostgreSQL 专属类型或扩展导入失败；SQLite 的 Retrieval 入口明确返回 `501 retrieval_unsupported`，基础搜索保持不变。

不选分离主库/投影：当前没有跨库可靠投递和回查协议，复杂度与失败边界更大。同库也不等于索引即时完成：严格一致性只允许返回已激活的当前输入，尚未就绪由整次字面降级处理。

### 2. 五表、身份与约束

表名为实施建议。服务生成 UUID 且永不复用。多行锁次序为 Workspace → Page → State → Job → Generation，同级按固定主键顺序。领取或续约可单独锁 Job，提交前不回头获取前序锁。

| 表 | 主键、关系和主要字段 | 约束、索引和生命周期 |
| --- | --- | --- |
| `page_index_states` | `(workspace_id,page_id,profile_key)` 主键；复合 FK 到 `workspace_nodes(workspace_id,id) ON DELETE CASCADE`；`lifecycle_seq`、`intent_seq`、`desired_revision`、`desired_title_hash`、`config_fingerprint`、`desired_input_fingerprint`、`active_generation_id` | V1 的 `profile_key` 为服务端固定值；Page 创建时建立，语义变更推进 intent，回收/恢复推进 lifecycle。active 指针经条件激活；用 `(workspace_id,page_id,profile_key,active_generation_id)` 同域 FK 或等价约束验证，防止跨 Workspace、Page 和 Profile 指向。 |
| `index_jobs` | UUID 主键、Workspace FK、Page ID、Profile、`kind`（index 或 cleanup）、目标 revision/lifecycle/intent/输入指纹、起因、状态、`not_before`、attempt、lease owner/until、单调 fence、错误分类与终态时间。按用途另填 `rebuild_from_intent_seq`、`retry_of_job_id` 或清理目标/完成时间 | 无业务 Page FK。每 Workspace/Page/Profile 至多一个非终态 index Job。清理按同域 Generation 或永久删除 Page 去重。只有全 Page 墓碑允许 Profile 为空。索引覆盖领取状态和到期时间，以及 Workspace/Page/Profile。 |
| `index_generations` | UUID 主键、Workspace FK、Page ID、Profile、不可变 `job_id` 与 `claim_fence`、目标 revision/lifecycle/intent、标题/配置/输入指纹、状态、计划 Chunk 数、完整性摘要、终态时间、`purged_at` | 同域 `(workspace_id,page_id,profile_key,id)` 与 `(job_id,claim_fence)` 唯一。每 Workspace/Page/Profile 最多一个 `active`。无 Page、Revision 或 Job 硬 FK。Job 元数据可独立到期。只有存在且持有效租约的 Job 能新建、批写或激活 Generation。 |
| `index_chunks` | UUID 主键；`generation_id` FK 到 Generation，`ordinal`、正文检索文本、`vector(1024)`、内容/输入哈希 | `(generation_id,ordinal)` 唯一；generation FK 可级联删除子行；按 generation/ordinal、关键词 `gin_trgm_ops` 和向量查询建索引。**内容 hash 不唯一**。Chunk 和向量是受保护的派生正文，清理时物理删除。 |
| `index_chunk_sources` | `(chunk_id,occurrence_ordinal,span_ordinal)` 主键；Chunk FK、Block ID、结构位置路径、原始文本槽路径、code-point `[start,end)`、片段 hash | 主键保存一个 Chunk 的多个出现位置和每个出现位置的多个范围；FK 随 Chunk 删除。Block ID、正文哈希均不是唯一身份；结构路径定位嵌套 block/表格 cell/inline 文本槽，约束 `0 ≤ start < end` 并在创建和读取时验证原始 revision。 |

**查询资格。** 查询同时要求服务端固定 Profile、活动 Page、state 指针和 active Generation 同域，且 revision、标题、生命周期、配置和输入指纹均匹配当前业务事实。真实输入变化立即清空指针、退休旧代次并持久记录清理。手动重建仅推进 intent、实际输入未变时，旧 active 可服务至替换。标题改回原值不会复活退休代次。指针与状态不一致计为未就绪。

**永久删除。** 删除事务先锁定受影响 Page，清空指针、退休 active、supersede 未完成代次、撤销执行并推进 fence，再创建不依赖 Page FK 的 `cleanup_page` Job，最后删除业务 Page。state 随 Page 级联删除。墓碑和 Generation 仅持有不可复用的身份，无原始标题和正文。任何创建、批写或激活都要求同域活动 Page 存在，墓碑清除后晚到执行仍被拒绝。仅应用和 Worker 的最小权限角色可访问投影。

#### 未来模型升级与动态追赶

- **V1 合约。** 固定 Qwen3-Embedding-0.6B，文档和查询向量均为 1024 维。Profile key 对应不可变模型、分块和输入配置，未来另一个配置使用新 key。State、Job、Generation、查询与普通清理均携带 Profile。V1 不建设 Profile 注册、双写、切换或升级 API。公开 API 继续使用 Workspace、Page、Revision 和 Block 身份，客户端不能选 Profile。
- **未来共存、扫描与新增 Page。** 建立候选 Profile 的独立配置与索引，先在写入协调边界内启用新旧 Profile 的意图写入，再扫描基线。启用后提交的新增 Page、正文、标题、回收、恢复和永久删除，在同一业务事务中更新相关 Profile 的最新意图或撤销可见性。基线按同域实际 revision、标题和生命周期合并，旧扫描不得覆盖新意图。扫描水位仅用于恢复进度。维度改变需要兼容的独立向量存储及索引。
- **未来覆盖与切换。** 逐页核对切换范围内全部当前活动 Page，包括追赶期间新建、改动或恢复的 Page，合法零 Chunk Page 也计入。候选 Profile 的完整代次需匹配当前 revision、标题、生命周期和配置。切换事务与同一范围的业务写入共享锁或版本屏障，重新确认覆盖并原子更新持久的服务端查询 Profile。请求在最终一致快照检验 Profile 与查询向量匹配，切换重试重新按新模型生成查询向量。一条响应只用一个 Profile。
- **失败及清理。** 候选失败或覆盖不齐时旧 Profile 继续按当前性规则服务。切换后仅当旧 Profile 保持最新完整覆盖才可直接回切，否则使用授权字面降级并重建。常规退休和失败清理仅针对同域具体代次，不影响另一 Profile。仅永久删除墓碑在确认真实 Page 缺失后清理全部 Profile。切换粒度、屏障和回切保留时长由未来升级设计确定。

### 3. 输入、分块与坐标

- 固定单一模型 Qwen3-Embedding-0.6B，1024 维，Ollama 窄接口。启用前配置**不可变权重/模型 digest**，分别固定文档和查询模板、Unicode 处理、分块版本及 tokenizer；所有值经规范序列化计算 `config_fingerprint`。可变 tag 名称不是权重身份。启动/请求时核验运行模型实际 digest；不匹配或不可获得时拒绝建立可激活 Generation，并报告配置错误。具体 digest 为部署前验证项，不虚构。
- 文档模板确定为 `Page title + section heading path + chunk body`，各部分采用带长度或转义的确定性边界，空路径使用固定根上下文；编码、分隔、版本由配置指纹固定。token 上限以**包含全部标题、上下文和模板的完整 Embedding 输入**计数；禁止模型静默截断。标题/模板是来源可解释的上下文，不冒充正文 Block 区间。
- 初始建议目标 300–500、硬上限 700 tokens；使用匹配固定模型的本地 tokenizer。按标题层级、原 Block 类型和自然边界分段，不跨 Page/无关章节，无固定 overlap。长表格按完整行拆分并重复表头作为结构上下文；单行超限按 cell/文本边界保留表头和来源，长代码按行并在必要时安全拆分单行，记录语言和每段内容；列表优先保持子树，超限按项拆分并保留层级上下文。若单个不可安全切分单位连同必要上下文不能容纳，明确失败并降级，禁止静默丢失内容。
- 每个正文来源 `(revision, block_path, block_id, text_slot_path, start_cp, end_cp, hash)`；路径由原 JSON 的 children、表格 row/cell 和 inline 索引构成，保证重复 block ID 及重复正文的不同出现位置不合并。区间对未经 Unicode 归一化的原文本按 code point 半开计数；构建检索规范化文本须保留到原文的映射，不能拿规范化偏移直接访问源。对 UI 的 UTF-16 半开偏移以原文前缀和片段的 UTF-16 code units 计算；边界不得切开代理对，并在可切分情况下保留组合字符/Emoji 图素完整。每次返回的 source 回读指定 revision 并验证路径、范围与哈希；校验失败不得伪造定位。
- Page 只有空正文时生成**零普通 Chunk 的完整 Generation**，不调用文档 Embedding；标题走实时关键词路径。只有孤立 Heading 时也不伪造普通 Chunk；该 Page 的活动标题与实际 Heading 通过授权后的实时字面路径发现。标题是元数据而非正文 Block 范围。首次有可索引正文后，标题进入每个 Chunk 的 Embedding 输入。
- 当前 Page 标题单独在业务表实时参与关键词；正文链接的 `titleSnapshot` 按来源 revision 进入正文 Chunk/Embedding。目标的**当前标题**通过 `page_links` 联合活动目标 Page 实时参与关键词，只允许在服务端确定的授权 Page 范围内读取；源 Page 标题/路径也实时读取。标签仅实时过滤，移动不改 Embedding。对超出授权范围的目标不得用其当前标题做匹配、排序或泄漏；正文中源 Page 自身已保存的快照仍按源内容权限处理。

### 4. Job 与 Generation 状态

| Job 状态 | 进入与退出 |
| --- | --- |
| `queued` | 业务事务预约最新意图。到期转 running。可合并未领取的自动任务，或将旧任务 supersede 并创建新任务。 |
| `running` | 领取设置 lease owner/until、递增 fence 并计一次尝试。成功进入 succeeded。可重试错误进入 retry_wait。租约过期且预算和目标仍有效时，同一 Job 换 fence 重领。过期且预算用尽转 failed，目标过时转 superseded。 |
| `retry_wait` | 撤销原租约，记录退避时间。到期按领取协议进入 running 并提升 fence，目标过时则 superseded。 |
| `succeeded` | index Job 与完整 Generation 激活同时提交。cleanup Job 在其派生目标已清除时成功。历史成功不授予查询资格。 |
| `failed` | 不可重试或预算耗尽。当前失败允许授权人工重试并创建唯一后继 Job。清理失败可由运维将同一清理 Job 从 failed 重排为 queued，使用同一目标及新的执行 fence 和尝试预算。该恢复路径仅适用于 cleanup。 |
| `superseded` | 目标被新输入替代、Page 被回收或删除、失败意图过时，撤销租约。终态 Job ID 不复用。仅执行代次更换时，旧 Generation superseded，同一 Job 可保持 running。 |

领取短事务用 `FOR UPDATE SKIP LOCKED` 和数据库时间条件锁 Job。重领时同事务处理旧 fence 的 building Generation，将其 supersede 并持久记录清理。若过期且已耗尽预算，则以同一短事务结束旧执行、清理残留并将 Job 标记 failed。旧执行尚未建代次时只需撤销或推进 fence。短领取事务提交后，Worker 按完整锁顺序用当前业务事实复核。初始独立 Worker 并发 1。防抖建议 2 秒，1 次初始尝试加最多 3 次自动重试，退避 2/10/30 秒。租约 60 秒、心跳 20 秒。崩溃重领计入同一预算。人工重试鉴权并限频。

| Generation 状态 | 进入与退出 |
| --- | --- |
| `building` | 一个 Job 的每个执行 fence 最多一个代次。不可变范围、输入与执行身份确定，批次提交后仍不可查询。 |
| `ready` | 验证 Chunk 序号连续、来源、摘要、向量数/维度及空白页特例。仅在激活事务内作为中间态。 |
| `active` | 同一事务退休旧项、激活新项、更新 state 指针、安排旧代次清理并设 Job succeeded。失败则整体回滚。 |
| `retired` | 输入变化、回收或被替换时立即退出查询。记录精确目标供清理。 |
| `failed` | 当前有效执行构建失败。残留派生数据进入清理。重试创建不同执行代次。 |
| `superseded` | 输入、Page 或 fence 过时。不可激活，残留派生数据进入清理。 |

**持久写入与激活。** 创建代次、每个 Chunk/来源批次和激活分别在短事务中按序锁住 Workspace、Page、state、Job、Generation。验证真实 Page 活动且同域，Job running、同 lease owner、有相同 fence，Generation 同域且不可变 `(job_id,claim_fence)` 匹配。锁取得后以 `clock_timestamp()` 或等价即时数据库时间校验 lease，回查实际 Page revision、标题和 state 的 lifecycle/intent/config/input。锁内检查失败时不写入。A 失去租约后，B 用新 fence 建 G2，A 的 G1 写入、续约、状态更新与激活均被拒，A 也不能转写 G2。按 `(generation_id,ordinal)` 幂等写入，重放的内容、向量和各来源须一致。激活额外验证全部预期内容。清理由独立持租约的 cleanup Job 执行。旧执行无清理权限。

**方案 B 与约束。** Index Job 在 `kind='index' AND status IN ('queued','running','retry_wait')` 时按 `(workspace_id,page_id,profile_key)` 部分唯一。业务变更锁 state，按新输入指纹及 intent 更新从未领取且无外部回执的自动等待任务，或先 supersede 并撤销旧任务再插入唯一当前任务。新意图提交后，旧任务不得进入 retry_wait。约束竞争在锁内重读并按同一规则合并。回填复用当前有效代次或已存在的同目标工作，不能自动刷新同一终态失败的重试预算。现有保存 API 的版本冲突继续防止重复保存，冲突不产生 Job。

- **手动重建。** 调用者读取服务器提供的 `intent_seq` 并提交 `expected_intent_seq`。按同域 `rebuild_from_intent_seq` 非空唯一。先查该前序版本的回执，有则返回原 Job ID 和当前状态，即使成功、失败或 superseded。无回执且版本过期返回 409 `index_intent_changed`。版本匹配但已有其它非终态任务返回 409 `index_in_progress`，可附授权后的当前 Job ID。否则推进 intent 并在同一事务写入任务和前序版本。状态缺失时 GET 返回 0，首次重建可在锁内从 0 初始化 state 与任务。新主动操作需取得新的意图版本。回执过期后，旧版本仍返回冲突，不能触发新工作。
- **人工重试。** 按非空 `retry_of_job_id` 唯一。鉴权后先查已有后继任务，有则返回同一 Job。否则仅对仍指向当前输入、未被替代的失败 Job 创建一个重试后继并重置预算。后继失败时可用新 ID 再重试。过期或状态冲突返回 409，已清除或不可访问的资源返回 404。保留后继回执至少至前驱删除，或二者同一事务删除。
- **方案 A 的适用条件。** 任意重复触发且不带已知服务端状态时，单靠指纹无法区别响应丢失和第二个明确命令，才需要独立请求键。V1 的前序意图和失败 Job ID 提供了这种区分，故 API 不增加 `Idempotency-Key`。

**派生数据清理。** 代次清理按 `(workspace_id,page_id,profile_key,generation_id)` 去重。永久删除按 `(workspace_id,page_id)` 去重。通过同一 Job 表记录确定目标。每次清理事务检验目标同域、非 active、未被 state 指向，且绑定的原执行 fence 无有效租约，才删除 Chunk、来源和向量并写 `purged_at`。目标已清理时可幂等成功。全 Page 墓碑必须确认业务 Page 缺失。晚到清理只操作原目标，不能清除其他代次。清理指向旧 fence 时不受新代次仍有 lease 的影响。

| 对象 | 工程默认 |
| --- | --- |
| succeeded Job | 终态后 30 天到期，仍被清理或重试回执依赖时延后。 |
| failed Job | 终态后 90 天到期，仍是当前意图无后继的待处理失败，或仍有派生数据待清理时继续保留。 |
| superseded Job | 终态且相关派生数据清理完后 7 天到期。 |
| active Generation | active 期间长期保留。关联 Job 可独立到期，保留其不可变身份和 fence。 |
| retired / superseded Generation | 派生数据立即安排清理，无固定窗口。元数据自 `purged_at` 起保留 30 / 7 天。 |
| failed Generation | 立即安排部分派生数据清理。元数据自 `purged_at` 起保留 90 天，当前待处理诊断保留至解决。 |
| 永久删除墓碑 | 全 Profile 派生数据清空、清理完成、旧 lease 已撤销或过期、真实 Page 缺失且 UUID 不复用后，从清理完成起保留 7 天才允许删除。条件不全继续保留。 |

30/90/7 天分别覆盖常规排障、待处理失败和短期竞态诊断。清理和保留事务检查依赖、目标、lease 和回执。日志只含状态、时间、计数、指纹和脱敏错误，不存正文、向量、令牌或模型请求。备份介质沿用既有数据策略。

### 5. 知识事务契约

业务写入和索引意图用同一 Session 和事务。实际输入或手动重建可推进 `intent_seq`。回收、恢复和永久删除推进或撤销 `lifecycle_seq`。首次 state 为 `lifecycle=1,intent=1`。业务回滚不推进。

| 路径 | 同事务索引意图 | 生命周期 / 旧 Generation |
| --- | --- | --- |
| 新建 Page（包括空白） | 写 revision 1、state 和 debounce Job；空白 Generation 校验完成为零 Chunk | 初始 lifecycle 1；无旧项 |
| 普通正文保存 | 更新 revision、推进 intent、合并 Job；链接索引与任务同步 | lifecycle 不变；旧输入立即失效 |
| 历史正文恢复 | 按现有机制追加新 revision，推进 intent、合并 Job | lifecycle 不变；旧输入立即失效，历史正文不改写 |
| Markdown 批量导入 | 每个实际创建的 Page 写 revision/state/Job；跳过项不创建任务；整个导入成功或回滚 | 每 Page 初始 lifecycle 1；无旧项 |
| Page 标题实际改变 | 更新 title、title hash、intent 并合并该 Page Job；目标改名无需为其他引用来源排队 | lifecycle 不变；该 Page 旧 Embedding 立即失效；引用当前标题关键词实时读取 |
| 标签创建、改名、删除、关联变动 | 只提交现有标签事务，不创建 embedding Job | 不变；过滤即时读取业务表 |
| Page/Folder 移动或祖先更名 | 只提交树操作，不创建子孙 embedding Job；若该节点是 Page 且其**自身标题**改变，适用上一行 | 仅路径变动不变；路径实时读取 |
| Page 或包含 Page 的子树回收 | 逐个受影响 Page 推进 lifecycle 和 intent，撤销可见性、fence 旧工作并合并/取消待建 Job；被提升且未回收的子项不变 | 回收 Page 立即失效，保留正文历史 |
| 回收站恢复 | 对本次实际恢复的每个 Page 推进 lifecycle/intent，重建并合并 Job，即使 revision 未变；被提升子项不动 | 旧生命周期永久失效，未就绪时进入范围降级 |
| 永久删除（清空范围） | 事务内按确认范围先撤销可见性、fence/cancel 任务并创建无 Page FK 的 cleanup intent，再删除 Page/历史；失败整体回滚 | 生命周期撤销不可逆；仅确认范围内 Page 被清理；保留安全墓碑及 Job |
| 手动重建/失败重试 | 验证 owner/当前 Page；手动重建推进 intent 并提交 Job；失败重试只对仍有效输入重新排队 | 真实输入未变化的现有 active 可继续满足检索；过期 job 不得复活 |
| Worker 完成 | 按锁序复核完整性、范围、生命周期、标题、revision、input fingerprint 与 fence；原子切换指针/状态并创建旧代次 cleanup | 不推进业务 lifecycle；复核失败仅 supersede，不能覆盖新状态 |

入口复核覆盖 [create_node / patch_node](../../../backend/folio/knowledge_tree.py#L377)、[save_page / _append_page_revision / restore_page](../../../backend/folio/knowledge_tree.py#L554)、[apply_import](../../../backend/folio/markdown_import.py#L369)、[标签写入与关联](../../../backend/folio/knowledge_tree.py#L280)、[delete_node](../../../backend/folio/knowledge_tree.py#L445)、[restore_trash](../../../backend/folio/knowledge_tree.py#L491)、[empty_trash](../../../backend/folio/knowledge_tree.py#L534)。回收批量路径在同事务取得同域受影响 Page，永久删除在业务 DELETE 前取得身份。Workspace 初始化与 Demo 不生成 Retrieval 意图。SQLite 保留既有迁移链、写入与字面搜索，不建五张投影表或运行 Worker。

### 6. API、范围与排序

**拟议接口（保持现有 `GET /api/workspaces/{id}/search` 原样）：**

- `POST /api/workspaces/{workspace_id}/retrieval/search`：JSON `{query, page_ids?: UUID[]|null, tag_id?: UUID|null, limit?: int}`；`query` 去除首尾空白后 1–120 字符；`page_ids=null/omitted` 表示调用方当前 Workspace 内服务端可授权集合，`[]` 明确空集；显式列表至多 1000 个去重 ID，超限 422。默认 limit 10、允许 1–50，超过返回 422；这些是工程默认，可在验证后调整。不得接受 owner、数据库身份、任意 Chunk/Generation 或跨 Workspace 参数。
- 先验证认证/Workspace，逐项验证显式 Page 和 Tag 归属，非法或无权资源按现有隐私规则 404，令牌错误 401。以可信身份范围 ∩ 可选 Page 范围得到授权范围 A；再应用 tag 筛选得到本次候选与覆盖范围 S。空 S 返回 200、0 eligible/0 indexed、无候选、不调用模型。对链接当前标题只解析 A 中有权且活动目标；tag 仅筛源 Page，不能借目标读取扩大 A。
- `GET /api/workspaces/{workspace_id}/retrieval/index-jobs/{job_id}` 返回授权后的脱敏状态。`GET .../pages/{page_id}/retrieval/index-state` 读取当前 intent 和适用的 Job ID，缺 state 返回意图版本 0。`POST .../pages/{page_id}/retrieval/rebuild` 接收 `{expected_intent_seq}`。`POST .../retrieval/index-jobs/{job_id}/retry` 通过失败 Job ID 重试。首次接受返回 202，成功识别重放返回 200 和原 Job 当前状态，冲突 409。返回 Job ID、状态、尝试次数、可重试标记和脱敏错误。底层身份、模型与 Profile 由服务端决定。
- SQLite 的端点在认证及 Workspace 校验后返回 501 `retrieval_unsupported`。输入无效返回 422，不可访问资源返回 404。模型出错也应以最终授权和覆盖快照确定响应。当前范围不完整则使用整次字面降级，范围完整且无法嵌入才返回 503 `embedding_unavailable`。数据库不可用返回 503，不能发出未经验证的候选。人工重试不再有效的非失败意图返回 409；已接受的相同重试按幂等规则返回现有结果。错误代码细节须测试，不修改旧 API。
- 对 S **全部** Page（不是 Top-N 候选）计算 `eligible_count` 和与当前正文、标题、生命周期及单配置匹配的 `ready_count`。只有两者相等时走混合；任一不完整时整个请求走范围内字面搜索，不混排，响应 `mode=literal_fallback`、`complete=false`、安全范围计数及原因；不返回其它人或其它 scope 状态。既有基础搜索代码当前会解析整个 Workspace 的链接标题，需提取可复用的**范围限定版本**，不能直接调用会泄露 A 外目标标题的原函数；旧 API 对完整 Workspace 的行为不变。空白 Page 零 Chunk Generation 可为 ready，标题参与关键词；孤立 Heading 通过受限原正文实时字面路径参与关键词，不能伪造 Chunk。
- 完整范围下分别产生关键词 Page/Chunk 候选（业务 Page 标题、Chunk 内容、A 内活动链接目标当前标题；标题和短词使用 literal 路径，pg_trgm 扩展长词候选）和 vector 候选，所有 SQL 分支先施加 Workspace、Page、tag、当前状态与有效 Generation 过滤。单中文字符不能因 trigram 门槛被丢弃。每个分支先按 Page 聚合，以该 Page 最佳 Chunk 或合法实时标题候选取得分支排名；再以 **Page ID 为融合身份**计算加权 RRF，保留各分支的真实命中来源。初始建议分支候选深度各 50、`RRF(page)=0.7/(60+rank_keyword)+0.3/(60+rank_vector)`，缺席分支贡献 0；稳定并列用 Page ID/Chunk ordinal。真实参数以独立语料和权限过滤后的 Recall/MRR/延迟评估后调整，POC 参数及样本不视作生产证明。Page 标题或实时链接标题匹配可产生 Page 级关键词候选，无需虚构正文 Chunk。
- 混合候选可在**同 Page、同有效 Generation**按 ordinal 扩展相邻 Chunk；默认左右各 1、上下文最大 3 Chunk/约 1500 tokens、严格按实际配置裁剪并返回来源，超过上限按顺序停止，不跨授权 Page。合并重叠的文本范围时保留所有来源 occurrence，不做固定索引 overlap。
- 响应建议 `{mode, coverage:{eligible_count,ready_count,complete}, items:[{page_id,revision,title,path,excerpt,source:{kind,spans?},scores?}]}`；不把原始内部 ID 或用户无权的目标信息作为授权凭据；title-only/Heading-only 与字面降级返回 Page/revision + 可验证实际来源，不伪造 Chunk。标题不是正文 revision 的历史字段：标题命中 source 标记 `page_title` 与当前标题哈希，revision 仅表示当时 Page 的当前正文版本，不声称该标题存于历史快照。链接目标当前标题命中 source 标记 `linked_target_title`，记录来源 Page/revision、已授权目标 Page 和当前标题哈希，分别复核两侧状态。候选非充分性结论。外部向量调用结束后，以新建短只读事务的同一一致快照（例如 PostgreSQL `REPEATABLE READ READ ONLY`）重算授权、覆盖和模式，在该快照内再执行排序、来源回读和实时元数据验证。变为降级时丢弃查询向量。需要尚未取得的向量时，先结束事务，再取得向量并复核一次，仍无法选择有效模式则返回 409 `scope_changed`。结果以该最终快照为准。

### 7. 部署、回填与验证

1. 用独立测试数据库先验证 SQLite 与 PostgreSQL Alembic 方言分支、既有资料和回退；PostgreSQL 检查 `pg_trgm`、`vector` 的安装权限、版本及非表所有者身份。目标 Supabase 的 extension、连接池、RLS/角色和具体版本均 **NOT VERIFIED**，须在获授权独立项目中另验；不声称已验证。现有 SQLite 用户先按下方业务迁移契约完成验证和切换，业务迁移成功与索引回填成功是独立条件。
2. 对已迁移并校验完成的 PostgreSQL 活动 Page 以稳定游标分页、幂等创建 state/job，同事务或可恢复批次记录进度；与并发写入按当前 intent/lifecycle 条件合并，确保新页和最新版本不漏。回填时任何最新输入未就绪均按范围降级。空白 Page 也需零 Chunk ready 处理。不中断或覆盖现有历史、回收和旧搜索。
3. Ollama Provider 对同一 Page 批量 embedding，建议每次最多 16 chunks、每个完整输入 ≤700 tokens、请求总 token 限额以实际模型和服务配置验证；按 Page 分批但绝不跨 Page 合批，返回数量/顺序/维度和模型身份全部验证。无法返回完整 Page 时零激活。
4. 部署前为业务和派生数据创建可恢复备份；逐步开启独立 Worker 与新 API，旧 API 保留。回滚先停 Worker/新 API、保留原主表和原搜索，再按经验证的迁移计划处理派生表；迁移 downgrade 仅针对可重建派生对象，不能丢失业务数据。生产执行需用户单独授权。
5. 用真实 PostgreSQL + 本机真实 Ollama 做集成并明确模型 fixture；单元/故障注入使用 Mock，Supabase 单独列为未验证或真实测试，不混称通过。向量查询先以带权限条件的精确搜索建立真值；ANN/HNSW 可作为经测量候选，不能只依据 POC 选择。记录原始结果及单字中文的 literal 慢路径。

## Risks / Trade-offs

- [异步索引与严格一致性] → 同库事务只原子提交意图；未就绪按整个授权范围回退，不承诺零延迟。
- [分词、固定权重与 POC 合成偏差] → 加权 RRF 数值仅为工程起点，保留原字面搜索，扩大独立评测后调整。
- [重复 Block ID、跨 Unicode 坐标与富文本] → 使用结构 occurrence + 原始文本槽 + 半开范围与哈希，无法确定来源则失败或排除，不猜测。
- [大范围索引、Workspace 锁与批量导入] → 短事务、分页回填、Page 内批次和负载测试；避免 Worker 持有 Workspace 锁等待模型。
- [物理清理与隔离 FK] → 允许无 Page FK 的 Generation/cleanup 墓碑，激活及写入重新校验真实 Page，幂等对账并测试删除后晚到；不依赖 ORM 级联立即清除。
- [反馈和模型故障] → 当前请求索引不全只走字面模式；已就绪但模型不可用明确 503。日志不记录正文、token、Embedding 请求原文。

## Migration Plan

**责任与门槛。** 未来获准 Apply 后，由本 change 的数据库实施者交付工具、操作手册及隔离验收，见 [迁移前置切片](tasks.md#0-sqlite--postgresql-业务迁移前置切片)。运维负责实际切换和回退。目标 PostgreSQL 先就绪业务 schema。投影开发可在隔离库并行。含 SQLite 数据的环境须先验收业务迁移和切换，再运行投影回填及启用 Retrieval。经确认无待迁数据的环境可跳过真实复制。真实数据的迁移、切换及恢复另行获准后执行。

### A. 业务数据迁移

1. **核对源与目标。** 确认源路径、业务 Alembic `0006` 或受支持版本、owner 映射、备份和目标身份。旧 schema 先在备份副本上升级并核验。用 Alembic 初始化专用目标 PostgreSQL，保证无其他业务流量。
2. **冻结与一致快照。** 使 Folio 写入进入维护窗口，包括默认 Workspace、Demo、知识写入、Markdown apply 和 Worker，等待在途事务结束。以独立 SQLite 连接尝试 `BEGIN IMMEDIATE` 并保持写锁，另一连接使用 Backup API 获取包含 WAL 已提交内容的快照。隔离验证 WAL 与 rollback journal，锁争用或写入保护丢失时中止。运行快照 `integrity_check`、`foreign_key_check` 和逻辑指纹。不可用活动库单文件复制代替。源保持冻结直至切换或放弃，若恢复过写入就必须重新冻结、取得并核验新快照。本地 IndexedDB 草稿不随数据库搬迁。
3. **按业务表复制。** 顺序为 `workspaces`、`trash_entries`、按父级拓扑的 `workspace_nodes`、`page_revisions`、`workspace_tags`、`page_tags`、`page_links`、`markdown_import_sources`、适用的 `demo_notes`。保留 UUID、owner、默认 Workspace 标志、时间、原始 BlockNote JSON、所有 revision、树、标签、链接快照、回收批次与原父级和导入来源。失效链接的目标无 FK，已经找不到的回收原父级可合法存在。比较规范化 UUID、UTC 和 JSON，保留字符串原样及数组顺序。历史 JSON 无法无损写入 JSONB 时停止并报告记录标识。认证配置和凭证、内存预览、Alembic 版本表、派生索引不复制。
4. **目标事务、重试与完整性。** 专用目标使用互斥保护，单个目标事务复制和核验。空目标容许 Alembic `0001` 自带的 `sample`，仅在其它业务表为空且该行精确匹配 seed 时按源 Demo 状态替换。发现修改后的 seed 或额外业务行即拒绝。逐表比对计数、主键集合和规范化摘要，额外验证 FKs、树无环、当前 revision、owner、默认 Workspace、回收及失效引用。失败整体回滚，对原快照从头重试。提交结果不明时只读全量比对，完整一致则复验视为已提交，原始空目标可重试，其余拒绝。报告仅保留计数及摘要。
5. **切换、回退和权威库。** 保持源冻结，目标先只读启动，用实际认证映射和非数据库所有者角色验收 owner、跨 owner 拒绝、历史、标签、链接、回收。读取既有 Workspace，避免默认 Workspace 写入。确认冻结与指纹未失效后才允许目标写入。开放写入前失败，确认目标无写入后恢复 SQLite 配置并解除冻结。开放后 PostgreSQL 成为权威库，保留的 SQLite 源保持离线或只读，旧实例不得恢复写入。故障先冻结并保护目标，优先前向修复。切回旧 SQLite 前须另行授权并验证反迁或完成对账，不能直接恢复其写入。保留源和备份。

参考 [SQLite Backup API](https://sqlite.org/backup.html)、[SQLite 事务](https://www.sqlite.org/lang_transaction.html)、[PostgreSQL 行锁](https://www.postgresql.org/docs/18/sql-select.html#SQL-FOR-UPDATE-SHARE) 和 [PostgreSQL 时间函数](https://www.postgresql.org/docs/18/functions-datetime.html#FUNCTIONS-DATETIME-CURRENT)。

### B. Retrieval 投影回填

先完成目标业务迁移及切换验收、投影 schema 和写入意图接入。扫描及 Worker 启动前先启用服务端写入意图，再按稳定主键分页活动 Page。每批同库事务重读当前事实，按 intent/lifecycle 合并，进度可恢复或安全重扫。以最终当前状态对账，包括扫描过程中创建或恢复的 Page 和合法零 Chunk Page。回填失败可独立恢复，不改业务正文和历史。未完整的请求范围整体字面降级，既有搜索保持可用。

## Open Questions

- 实施前验证 SQLite 冻结和快照语义、复制和恢复故障、五表唯一性与双 Worker 竞争、实际模型 digest、模板及上下文上限。
- 生产前验证目标 PostgreSQL 角色、扩展、连接池、身份映射、真实备份与切换演练、规模和保留成本。Supabase 为 NOT VERIFIED，7/30/90 天属工程默认值。
- 未来模型升级 Profile 的切换粒度及切换后的回退维持期限待未来设计确认；动态追赶为已确认策略，不是 V1 已实现功能。
- RET-02～RET-06 的名称及归属尚未在仓库/本次输入定义，等待用户提供；本 change 的测试切片不暗示这些编号的职能。
