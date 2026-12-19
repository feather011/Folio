# AQ-05 Design

## Context

`curator_inspection.py` processes at most 500 frozen Pages in batches of 100 and returns at most 20 findings. It reads frozen data inside the service for deterministic checks; this is not evidence that a model has read the whole Page. `tool_adapter.py` exposes inspection, `read_page`, bounded `compare_pages`, recommendations and `stage_curation_plan`. Existing recommendations are Run-local; only a successfully committed plan yields a user-confirmable Artifact. `curation_service.py` owns confirmation and revalidation.

## Goals / Non-Goals

**Goals:** Choose a bounded task-relevant path, distinguish actual levels of coverage, support direct plan staging and keep the existing Artifact authoritative.

**Non-Goals:** New agents, queues, graph databases, automatic background scans, automatic merge/delete, broader scope or a larger tool/Token budget. The model still selects relevant material and interprets it; deterministic counters do not prove relevance or semantic quality.

## Decisions

1. **Reuse current Run and tools.** Inspection is a deterministic fact source; select Pages for actual read or 2–5 Page comparison according to the task and findings. Alternative: send all bodies to the model; rejected because it breaks bounds and conflates coverage. Do not force a semantic read for a purely structural task.
2. **Coverage is operation-derived.** Extend the existing Run-scoped state or result metadata only as needed to distinguish authorized frozen `(page_id, revision_id)` sets: structural inspection, delivered excerpts, delivered full bodies, and action targets/proposed vs confirmed actions. Count distinct Pages and label truncation and unavailable scope. Derive from successful delivered operations, not model claims, search snippets, or undelivered bodies; never promote metadata to evidence. Exact representation and existing UI adaptation are determined during Apply without a new persistence system.
3. **Direct plan is optional, not an auto-write.** `stage_curation_plan` can be reached with verified sources and allowlisted actions without a prior `recommend_organization`. Keep mixed-task recommendations, no-op and insufficient-evidence paths. `finish_curator_answer` and the successful Turn own the truthful receipt. No plan or confirmation entry appears on failed commit.
4. **Preserve safety.** All source reads and proposal actions use Gateway's frozen scope and current authorization. User confirmation rechecks destination, source and target basis; failure, cancellation and repeated confirmation retain existing atomicity/idempotency. No write is performed during analysis.
5. **Validation and evaluation.** First use deterministic operation/permission/rollback tests on SQLite and PostgreSQL; browser test real API with isolated fixtures. Record tool counts and actual coverage without claiming model quality. Compare frozen development tasks and the independent holdout only under AQ-06's separately authorized Provider and budget; no holdout tuning.

```mermaid
flowchart LR
 U[用户任务与冻结范围] --> I[有界结构巡检]
 I --> R[按需读取或小批比较]
 R --> A[模型分析与证据选择]
 A --> S[可选建议]
 A --> P[可选待审方案]
 S --> T[成功 Turn]
 P --> T
 T --> C[服务端权威回执与覆盖]
 C --> V[用户确认并重新校验]
```

## Risks / Trade-offs

- [模型可能选择不相关资料] → 展示真实阅读范围和来源；语义质量由 AQ-06 评分，不以计数代替。
- [节选与全文边界误判] → 仅对实际送达的精确 Revision 和范围计数；缺少可靠信息时保守标为未知或部分。
- [大库只扫描上限以内] → 明示范围、上限和部分原因，不宣称全库语义覆盖。
- [重复调用或来源失效] → 在当前 Run 内复用经授权的结果；读取和最终提交仍检查有效性。

## Migration Plan

优先保持现有存储和 API 兼容，以增量可选结果字段与旧记录安全回退实现；若实施发现必须迁移数据库或改变持久化契约，先更新规格并评估现有记录。回滚代码时保留已保存方案及其现有审批语义；不处理用户数据。
