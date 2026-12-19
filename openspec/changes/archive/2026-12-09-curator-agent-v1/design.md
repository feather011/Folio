# Design

## Context

See `proposal.md` for the motivation and `specs/curator-agent/spec.md` for user-visible behavior. The current Runtime already freezes the owner, Workspace, mode, capabilities, `@` selectors, effective Page/Revision basis, and independent search policy per Run. Curator currently receives tree browsing, exact Page reading, keyword and semantic retrieval, plus Evidence candidate staging; it does not receive web tools, Proposal tools, draft tools, or direct Knowledge writes. Knowledge services already own tree operations, tags, internal links, trash, Retrieval authorization, and immutable Page revisions.

## Goals / Non-Goals

**Goals:**

- Turn the existing Curator mode into a task-oriented, evidence-backed knowledge maintenance workflow.
- Keep a visible boundary between deterministic findings, model judgments, and user-confirmed operations.
- Reuse current Runtime, Tool Gateway, Retrieval, Knowledge, Evidence/Citation and Proposal contracts.
- Make plan review resilient to refresh and concurrent edits without persisting duplicate document bodies.

**Non-Goals:**

- Background or scheduled scans, automatic cleanup, Page deletion/merge, multi-Agent orchestration, web research, or a general graph database.
- Direct model writes to Page bodies, tree nodes, tags, or Page links.
- Replacing Retrieval ranking, the Knowledge tree, current Proposal review, or the shared Agent UI.

## Decisions

### 1. Three implementation slices with explicit gates

| Slice | Responsibility | Persistence | Depends on |
| --- | --- | --- | --- |
| CUR-01 · Inspection | Scoped inventory, deterministic checks, content understanding, health report | No curation tables; normal successful Run history and existing source references only | Current Runtime and Knowledge read services |
| CUR-02 · Recommendations | Similar/duplicate comparison, topic groups, tag/Folder/link recommendations, browseable relation view | Findings remain Run-bound; no executable mutation state | CUR-01 finding contract |
| CUR-03 · Review and execution | Stage bounded plans, review/select actions, confirm, apply, report outcomes | Minimal plan/action records and migration support | CUR-01/02 contracts, Knowledge write UoW |

CUR-01 and CUR-02 can be implemented and accepted before any mutation path exists. CUR-03 is the only slice that may add tables and offline migration support.

### 2. Reuse the frozen Run basis and current Knowledge state

The Curator Run uses the current Run admission and Context Engineering path. With no selectors, the server-derived scope is all active Pages in the authenticated Workspace; `@` Page/Folder selectors narrow it and freeze exact Page/Revision references. Search remains the existing independent keyword and semantic tools, and retrieval remains current-index-only with its existing fail-closed behavior. Page titles, paths, tags, and trash state are resolved live through authorized Knowledge services for presentation and confirmation checks.

Scanning is paged and bounded. The response carries `scope_count`, `scanned_count`, and a completion state. A bound stops work and marks coverage incomplete; it never changes the displayed scope to imply complete coverage. Authorization is checked again on every content read. When a frozen Revision becomes unavailable, the scan records an unavailable item without leaking its metadata.

### 3. Separate deterministic analysis from model judgment

Deterministic checks are service-side and have explicit predicates: untagged active Pages, Pages with no valid inbound/outbound links, broken link targets, exact normalized content identity, repeated titles, and tree anomalies that the schema can prove. Exact duplicate detection uses a versioned canonicalization/hash contract and still displays Page identities; a hash match is a comparison candidate, not permission to merge.

The model receives only authorized bounded excerpts and source identities. It may classify themes, explain why Pages may be related, compare conflicting or overlapping content, suggest tags/locations/links, and identify gaps. Model scores are advisory. The UI labels each item as deterministic or semantic and shows the supporting Folio Page/Revision references. Semantic similarity never becomes an exact-duplicate fact.

### 4. Keep the knowledge map derived, not separately stored

The first map is a navigable set of groups and edges derived from current Page links and Tags, with a separate visual treatment for unaccepted semantic suggestions. It is not a persisted graph projection and does not create Page links. This reuses `PageLink` and PageTag data and avoids introducing graph storage, a graph engine, or an independent synchronization problem. A free-form force-directed graph is deferred until the list/edge map proves insufficient.

### 5. Use a narrow Curator tool vocabulary

Curator tools should speak business language, not expose ORM rows, table names, retrieval generation IDs, or raw BlockNote JSON. Candidate tool groups:

- `inspect_knowledge(scope, checks)` → bounded coverage and deterministic findings.
- `find_related_pages(question, page_ids)` → current authorized Retrieval candidates with Folio provenance.
- `compare_pages(page_ids)` → bounded current/frozen revision excerpts and comparison references.
- `stage_curation_plan(summary, actions)` → validates and stores a candidate plan only.

Read tools resolve through the existing Tool Gateway. The plan schema accepts only server-defined action types and Page/Folder/Tag IDs within the frozen basis. No tool named `apply_*`, `delete_*`, or equivalent is available to the model. Tag, Folder, rename/move operations are invoked after UI confirmation by an authenticated application endpoint. Body and Page-link suggestions go through a one-Page Proposal and its existing separate whole-Proposal acceptance. This avoids treating body edits as ordinary metadata operations.

### 6. CUR-03 persists plans, not source bodies

Proposed minimal model, finalized against existing naming and migration patterns during Apply:

```mermaid
erDiagram
    CURATION_PLAN ||--|{ CURATION_ACTION : contains
    SESSION ||--o{ CURATION_PLAN : owns
    RUN ||--o{ CURATION_PLAN : stages
    WORKSPACE ||--o{ CURATION_PLAN : scopes
    CURATION_PLAN {
      uuid id PK
      uuid owner_id
      uuid workspace_id
      uuid session_id
      uuid run_id
      string status
      json scope_basis
      string basis_fingerprint
      datetime expires_at
      datetime created_at
    }
    CURATION_ACTION {
      uuid id PK
      uuid plan_id FK
      string action_type
      json operation
      json target_basis
      string status
      string result_code
      datetime completed_at
    }
```

`scope_basis` holds selector and stable Page/Revision IDs, not copied bodies. `target_basis` is a server-produced precondition containing only the current identities/metadata needed for the specific operation (for example, node kind, parent ID, title fingerprint, Page current Revision, and relevant tag/link membership). Evidence references use stable Page/Revision/Block/span identities already supported by SourceLedger/Evidence; no Retrieval Chunk identity is persisted. Foreign keys and retention must not prevent Page permanent deletion. Owner and Workspace checks remain in every plan/action endpoint even where composite foreign keys exist.

CUR-03 should stage a plan in the same successful Turn transaction that persists its assistant result, using a narrowly extended Run commit participant. Confirmation records idempotent action outcomes. A logical action is independently atomic and idempotent; selected actions execute in a visible sequence. This avoids promising a large cross-tree transaction while still preventing one stale action from partially mutating itself. A plan can truthfully end partially applied when another action conflicts; it cannot be silently rebased.

### 7. Treat content changes and metadata changes differently

Tags and tree placement are metadata owned by Knowledge services. A confirmed action may add/remove tags, create an approved tag, or rename/move nodes if the captured basis remains current and every target remains authorized. It must not delete nodes, empty trash, merge Pages, or alter Page body content.

Suggested Page links are body changes because the current link index is derived from Page content. Curator may stage a single-Page Proposal candidate for a link change, but the owner must accept that Proposal separately. An action card cannot bundle and implicitly accept it.

Each action targets one Page, Folder, or Tag. A plan may contain many actions; each is confirmed and applied independently. A `set_page_tag` action may create the named Workspace Tag and attach it to one Page in one Knowledge transaction. Repeating it returns the original result. Group operations are deferred, so one stale target cannot create a partially applied batch.

### 8. Keep review identity and conflict handling simple

The plan and its operation payload are immutable after staging. The owner can select which pending action to confirm; edits to a proposed action require staging a new plan rather than mutating the old one. At confirmation Folio validates owner, Workspace, action status, target lifecycle, scope, current permissions, captured state, and any proposed Tag/Folder existence inside the relevant short Knowledge transaction. A changed target returns a stale result and requires rerunning/reviewing that action. Repeated confirmation of the same action returns its original outcome.

Pending plans have a bounded expiry. Applied/rejected/expired plans retain minimal non-content outcome metadata for support and replay safety, then follow a documented retention policy. No background curation worker is introduced; expiration is enforced on access and by the existing maintenance path if one is suitable.

V1 uses a 14-day pending-plan expiry, lazily enforced on plan read/confirmation. At expiry, action payloads become non-executable and are cleared; outcome identity/status may remain with the Session history. Session deletion removes its Curator plans and action payloads. No separate cleanup worker is added.

## Module and call-flow diagrams

```mermaid
flowchart LR
  UI[Curator in Agent panel] --> RM[Run Manager]
  RM --> CE[Context Engineering: freeze scope and revisions]
  CE --> TG[Tool Gateway: allowlisted read and analysis tools]
  TG --> RR[Retrieval: keyword / semantic]
  TG --> KS[Knowledge read services]
  KS --> DET[Deterministic inspection]
  RR --> MODEL[Pydantic AI Core Curator Run]
  DET --> MODEL
  MODEL --> LEDGER[Run Source Ledger / Evidence references]
  MODEL --> PLAN[Staged Curation Plan]
  PLAN --> UI
  UI -->|owner confirms one action| API[Authenticated curation application service]
  API --> KSWRITE[Knowledge write UoW]
  KSWRITE --> DB[(PostgreSQL or SQLite Knowledge DB)]
  MODEL -->|body/link candidate only| PROP[Existing single-Page Proposal]
```

```mermaid
sequenceDiagram
  participant U as Owner
  participant UI as Agent UI
  participant R as Run Manager / Tool Gateway
  participant K as Knowledge + Retrieval services
  participant M as Model
  participant P as Curation Plan service
  U->>UI: Start Curator task with optional @ scope
  UI->>R: Submit request and selectors
  R->>K: Freeze authorized Page/Revision scope
  R->>K: Deterministic scan + bounded retrieval/read
  K-->>R: Findings and authorized provenance
  R->>M: Findings, source references, allowed tools
  M-->>R: Grouping, comparisons, recommendations
  R->>P: Validate and stage plan (no Knowledge write)
  P-->>UI: Findings and pending action cards
  U->>UI: Confirm one action
  UI->>P: Confirm action ID
  P->>K: Reauthorize, compare captured basis, apply in short UoW
  K-->>P: Applied / stale / unavailable
  P-->>UI: Idempotent outcome
```

## Risks / Trade-offs

- [A large Workspace may exceed one Run's useful scan budget] → Page through a bounded scan, surface exact coverage, and allow a later narrower Run; do not report incomplete work as a complete audit.
- [Semantic similarity can be mistaken for duplication] → Label semantic findings as candidates, show side-by-side sources, and prohibit automatic merge/delete.
- [Curator metadata writes expand the Agent mutation surface] → The model only stages allowlisted operations; a separate authenticated owner action revalidates all targets and calls Knowledge services.
- [A plan may become stale quickly] → Bind target preconditions, fail stale actions closed, and require refreshed review instead of rebasing.
- [Current Context/Governance main specs contain legacy Context language after V2 simplification] → This change relies on current Run-frozen selectors and Knowledge authorization; do not broaden the Curator change into unrelated spec retirement. Track any required broad spec cleanup separately.
- [Folder and tag schemas have no user-defined hierarchy] → Suggestions use existing flat Workspace Tags and Folder tree; do not invent nested tag semantics.

## Migration Plan

CUR-01 and CUR-02 require no schema migration. CUR-03 adds only plan/action storage if the actual Session successful-Turn transaction cannot retain the bounded review candidate without a durable record. If added, use one Alembic revision on the existing single head, support SQLite and PostgreSQL, and update the SQLite-to-PostgreSQL offline data migration utility. Rollback removes only curation-plan records/tables; it does not reverse already confirmed Knowledge operations. Existing Tags, Page links, Pages, and Revisions remain unchanged.

## Open Questions

None. The single-target action contract, atomic tag creation/assignment, and 14-day pending-plan expiry are proposed V1 defaults for architecture review.
