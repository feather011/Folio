# Design

## Context

The existing `context-workspace` main spec includes persistent external materials as an intended product capability, but repository code has no Context or external-source persistence service. CTX-01 narrows delivery to Context config, formal Page/Folder references, and per-run transient editor/selection/pasted text; persistent uploads, URLs, and other external-source ingestion remain deferred, and the main spec's broader intent remains intact. The Agent Foundation is implemented only to a contract boundary: `FrozenRunSnapshot` contains `context_id`, `workspace_id`, capture time and formal Page references; `ContextSnapshotPort.create_run_snapshot()` is not backed by a Context service. The current `FrozenPageRevision.revision_id` is a UUID, but `PageRevisionRow` currently identifies a revision by `(page_id, revision_number)` and has no UUID revision key. That schema/contract mismatch must be reconciled before a persisted snapshot can hold the required immutable Revision ID.

The archived Agent Foundation main spec currently says that each run captures the latest authorized Page Revision at run creation. That conflicts with the confirmed Context rule that the selected configuration and revisions remain frozen until explicit Context refresh. This change therefore includes a narrow `agent-foundation` spec delta: run creation freezes the current published Context snapshot; it does not change the Agent execution engine, mode selection, capability lifecycle, or stream protocol.

Knowledge reads and writes are owned by `KnowledgeTreeService`; it verifies the authenticated owner and active Workspace/Page on read. `read_revision()` currently takes a revision number and denies trashed Pages through the active-Page check. RET-01 searches only the current revision, validates current authorization and returns source evidence; it has no historical vector index. The app uses SQLAlchemy/Alembic and currently supports local SQLite; Retrieval is PostgreSQL-only. This design keeps Context on the existing application database and does not claim Supabase validation.

## Goals / Non-Goals

**Goals:**

- Persist reusable Context configuration and immutable shared snapshots with separate Focus and per-mode Scope.
- Resolve Folder/Page selectors into authorized Page/Revision references without copying formal Page bodies.
- Make runtime freeze, stale detection, explicit refresh, transient inputs, and per-read authorization explicit.
- Reuse the Agent Foundation snapshot port and Knowledge Service through narrow contracts.

**Non-Goals:**

- Implement or persist Session, Evidence, Proposal, Tool Gateway, Research/Editing/Curator execution, or Agent engine changes.
- Implement imported file/URL ingestion, generated summaries, historical vector indexes, or retrieval ranking changes.
- Change the accepted Folder/Page tree, revision-history, trash, or ownership semantics.

## Decisions

### 1. Keep Context domain framework-independent; compose through application ports

`context_domain` owns configuration and snapshot value types and imports no Pydantic AI or Harness types. `ContextApplicationService` accepts trusted `ActorIdentity`, verifies the Context belongs to the actor's Workspace, and coordinates repositories. Its ports are `ContextRepository`, `KnowledgeSourceAccess`, and `SnapshotRepository`. The composition root adapts the resulting Folio `FrozenRunSnapshot` to the existing `ContextSnapshotPort`; only the Agent runtime adapter imports Pydantic AI `RunContext`.

`KnowledgeSourceAccess` is a narrow addition to the existing Knowledge service boundary: resolve active selectors, enumerate descendant Pages, capture current stable Revision IDs, read an exact frozen Revision, and recheck authorization. It does not expose ORM rows or retrieval tables to the Context domain. Snapshot creation/refresh uses a single application Unit of Work so Context config version, active selectors, Workspace ownership, resolved tree membership, and current revisions are read consistently. Context and Knowledge repositories participate in the same database transaction; a selector/config race fails and is retried once or reported stale, never partially published.

```mermaid
flowchart LR
  UI[Workspace UI] --> API[FastAPI Context routes]
  API --> APP[ContextApplicationService]
  APP --> DOMAIN[Context Domain\nframework independent]
  APP --> CR[ContextRepository]
  APP --> SR[SnapshotRepository]
  APP --> KS[KnowledgeSourceAccess\nKnowledge Service adapter]
  KS --> KB[(Workspace / Nodes / Revisions)]
  CR --> DB[(Existing SQLAlchemy database)]
  SR --> DB
  APP --> PORT[ContextSnapshotPort adapter]
  PORT --> CORE[Pydantic AI Core RunContext]
  AGENT[Future Tool Gateway] --> APP
  AGENT --> RET[RET-01 service port\ncurrent Revision only]
```

### 2. Separate persisted selectors, Focus, Scope policies, and snapshots

Recommended relational model (UUID primary keys unless noted):

```mermaid
erDiagram
  WORKSPACE ||--o{ CONTEXT : owns
  CONTEXT ||--o{ CONTEXT_FOCUS_SOURCE : configures
  CONTEXT ||--o{ CONTEXT_SEARCH_POLICY : configures
  CONTEXT_SEARCH_POLICY ||--o{ CONTEXT_SCOPE_SOURCE : selects
  CONTEXT ||--o{ CONTEXT_SNAPSHOT : publishes
  CONTEXT ||--o| CONTEXT_CURRENT_SNAPSHOT : points_to
  CONTEXT_SNAPSHOT ||--o| CONTEXT_CURRENT_SNAPSHOT : selected_as
  CONTEXT_SNAPSHOT ||--o{ CONTEXT_SNAPSHOT_PAGE : freezes
  CONTEXT_SNAPSHOT ||--o{ CONTEXT_SNAPSHOT_FOCUS : marks
  CONTEXT_SNAPSHOT ||--o{ CONTEXT_SNAPSHOT_SCOPE_PAGE : allows
  WORKSPACE_NODE ||--o{ PAGE_REVISION : versions
```

The absence of an ER edge from `PAGE_REVISION` to `CONTEXT_SNAPSHOT_PAGE` is intentional: snapshot rows hold opaque historical IDs, not referentially constrained live KB records.

| Table | Purpose and key constraints |
|---|---|
| `contexts` | `id`, `workspace_id`, name, goal, instructions, `config_version`, timestamps. FK to Workspace; unique `(workspace_id,id)` is the ownership join key. Context deletion is soft/archive in this slice unless existing product semantics require otherwise; permanent deletion behavior remains a product follow-up rather than cascading into Knowledge. |
| `context_focus_sources` | Shared Focus selectors: Context, `node_id`, node kind, `injection_mode` (`full`/`on_demand`); unique `(context_id,node_id)`. IDs reference Page or Folder in the same Workspace, enforced by service validation and composite Workspace keys where the current schema permits. |
| `context_search_policies` | One row per Context and registered mode (`research`, `editing`, `curator`); `scope_mode` (`workspace`, `focus`, `custom`, `disabled`), independent keyword/semantic booleans; unique `(context_id,mode_id)`. Defaults follow confirmed product decisions. |
| `context_scope_sources` | Custom Page/Folder selector roots per policy; unique `(policy_id,node_id)`. A Page is exact; a Folder expands to active descendant Pages including nested subpages. |
| `context_snapshots` | Immutable manifest identity, Context/config version, content fingerprint, capture time, snapshot state and unique `(context_id,fingerprint)`. Only a complete snapshot may be referenced by the current-snapshot pointer. |
| `context_current_snapshots` | One pointer row per Context, `(context_id)` primary key and `(context_id,snapshot_id)` composite FK to a snapshot in the same Context. Updated only in the transaction that publishes a complete new snapshot; avoids a portable SQLite/PostgreSQL cyclic FK on `contexts`. |
| `context_snapshot_pages` | Unique `(snapshot_id,page_id)` to ensure one mapping per Page; stores opaque `page_id` and `revision_id` values, revision number and frozen display metadata. It deliberately has **no foreign key to `workspace_nodes` or `page_revisions`** and never stores formal body JSON. |
| `context_snapshot_focus` | Unique `(snapshot_id,page_id)` and one resolved `injection_mode`, links to `context_snapshot_pages(snapshot_id,page_id)` with an internal composite FK only; it has no KB Page FK. |
| `context_snapshot_scope_pages` | Unique `(snapshot_id,mode_id,page_id)`, records the resolved authorized Page allowlist for each mode, including the explicit empty set; links to its internal snapshot manifest only. |

Add a stable UUID `revision_id` to `PageRevisionRow`, backfilled for existing revisions and unique per revision, while retaining the current integer revision number and existing `(page_id,revision)` key/API. Expose `(page_id,revision_id)` uniqueness for live Knowledge lookups, but do not add a KB foreign key from snapshot membership. Snapshot Page/Revision IDs are immutable historical references; a hard Page deletion may remove both the node and its revisions without being blocked by a Context snapshot and without `SET NULL`/cascade updates to that snapshot. Selector rows carry `workspace_id` and use composite Context/Workspace and node/Workspace FKs where compatible with the existing KB schema; service authorization remains mandatory even with these constraints. `KnowledgeSourceAccess.read_revision()` accepts the UUID and resolves it only under the supplied authorized Page/Workspace; missing, permanently deleted, trashed, unauthorized, or unavailable identities return one generic unavailable-source result and no body. This migration aligns KB identity with the Foundation contract without changing revision restore semantics.

#### Focus inheritance and conflict resolution

Each configured Focus selector has a `full` or `on_demand` mode. A direct Page selector is an explicit Page setting and overrides inherited Folder settings. When multiple selected ancestor Folders contain the same Page, their inherited modes must agree; conflicting Folder modes are rejected during configuration or snapshot build unless that Page has a direct override. If the same Page is explicitly configured more than once with different modes, the write is rejected rather than relying on row order. SnapshotBuilder emits exactly one Focus row and one final mode per Page. A newly added descendant that introduces an inherited conflict makes refresh fail with the conflicting Page and Folder IDs; the existing snapshot remains current.

Snapshot references scale with the union of active Pages in Focus and all enabled mode Scopes (the default may be the full Workspace). Formal bodies are never duplicated. A canonical normalized manifest fingerprint over Context config version, resolved selector membership, Page IDs, stable Revision IDs, Focus modes and mode Scope/policy is unique per Context; identical refreshes reuse the immutable manifest. Runs and future Sessions reference this manifest rather than copying thousands of mappings. Snapshot resolution streams/limits work at the service boundary; implementation measures count, latency and storage on large synthetic Workspaces before setting operational limits.

#### Persisted Context Snapshot versus Run Snapshot

- `ContextSnapshot` is a durable, immutable manifest of resolved Focus/Scope configuration and opaque Page/Revision references. The Context points to exactly one current manifest. It contains no body text and no transient pasted/editor text.
- `FrozenRunSnapshot` is a fully materialized, immutable in-memory value created atomically from the current manifest when Agent Foundation prepares a run. It carries the snapshot ID/config version, capture time, Page/Revision UUID map, focus modes, per-mode resolved allowlists and that request's actual transient text/source IDs. It is not a persisted Session or Run record.
- Once the run value has been returned, the Agent uses that self-contained reference set. Formal Page reads still go through SourceAccess and may fail if a Page is trashed/deleted, the Revision is missing, or current authorization fails.
- A prior manifest is not a user-visible history feature. After a new current pointer is committed, a cleanup task may remove the superseded manifest as a whole after the snapshot-read transaction has materialized its run value. No Page delete updates a manifest. Since no Run/Session table exists, CTX-01 does not promise durable snapshot history or recovery of an interrupted run.

The persisted manifest fields are `id`, `context_id`, `workspace_id`, `config_version`, normalized `fingerprint`, `created_at`, and `schema_version`; its member rows contain `page_id`, `revision_id`, `revision_number`, and a display-title snapshot. Focus and Scope relations carry one final Focus mode per Page and one scope-membership row per `(mode,Page)`. `FrozenRunSnapshot` additionally contains `captured_at`, the current manifest ID, immutable Focus/Scope arrays, policy booleans, and zero or more `TransientSource(source_id,kind,text,display_label)` values. Run snapshot lifetime is request/Agent-run lifetime; terminal cleanup releases transient text in memory. Context snapshot lifecycle is `building` inside the transaction → `current` after atomic pointer publication → `superseded` when replaced → whole-manifest cleanup after any read transaction has materialized its run value. Only `current` manifests are available to new runs; no historical Context snapshot browser is part of CTX-01.

#### Permanent Page deletion and snapshot references

The existing KB `PageRevisionRow.page_id` has `ON DELETE CASCADE` to `workspace_nodes`. Context snapshot members MUST NOT add `RESTRICT`, `CASCADE`, or `SET NULL` foreign keys to either KB table. Permanent deletion therefore removes the live Page and its revisions according to existing KB semantics, while any Context manifest containing their IDs remains byte-for-byte unchanged until normal whole-manifest cleanup. A read of the dangling Page/Revision reference resolves to a generic `source_unavailable` result and returns no title/body beyond metadata already in the user's own Context. It must not cause the KB deletion to fail or use another Revision.

### 3. Make stale detection informational; explicit refresh publishes

Edits to a selected Page, Folder membership changes, selector/config changes, trash, deletion, permission loss, and changed search Scope make the current Context snapshot stale. Detection compares the stored fingerprint inputs with a current authorized resolution; it does not rewrite a snapshot. Refresh resolves all configured selectors in one consistent Unit of Work, verifies the owner and active nodes, captures current immutable Revision IDs, writes the complete manifest and atomically updates `current_snapshot_id`.

If a configured selector is missing, trashed, deleted, or no longer authorized, refresh returns its unavailable identifier(s), does not silently drop/repoint them, and leaves the current snapshot active. The owner must remove or replace the selection, then explicitly refresh. A run may still use a not-yet-refreshed snapshot for the exact frozen Revision while that Page remains active/authorized; each read reauthorizes. A run read of a trashed/deleted Page or unavailable Revision fails for that source and never substitutes a newer Revision.

#### Consistency and lock protocol

`Context.config_version` CAS protects concurrent edits to Context configuration only. It does not protect Knowledge nodes, revisions, parent paths, or lifecycle. Snapshot create, refresh, and freshness resolution MUST also use the Knowledge Workspace concurrency barrier already used by RET-01 and Knowledge mutations:

1. Start one transaction before reading Context selectors or Knowledge state. Use a consistent database snapshot; do not combine separately committed calls from `KnowledgeTreeService`.
2. On PostgreSQL, use `REPEATABLE READ`; lock the owned Workspace row `FOR SHARE` and then the Context row in a deterministic lock order. Snapshot publication takes the Context row for update while retaining the Workspace shared lock. Every Knowledge mutation keeps its established Workspace `FOR UPDATE` lock first, so Page save/rename/trash/delete and Folder move/create cannot change the resolved Page set during capture. Revalidate owner, Context `config_version`, active Pages and Revision IDs before commit. Treat PostgreSQL serialization/deadlock conflict as a whole-operation retry once; then return a typed retryable `snapshot_changed` error without publishing partial state.
3. On SQLite, execute `BEGIN IMMEDIATE` before the first Context or Knowledge read, using the existing `KnowledgeTreeService._require_workspace(lock=True)` semantics. Resolve and publish within that transaction; SQLite's writer reservation serializes KB writers. Retry a bounded `SQLITE_BUSY` once, then fail without updating the current pointer.
4. Freshness detection uses the same consistent read/Workspace barrier, but performs no writes. It reports only from that one transaction.

Lock order is Workspace then Context, matching the existing KB mutation order (Workspace first). Never hold these locks while waiting on a model/provider, token service, browser, or other external I/O. A successful refresh's commit is the publication point. Page edits, Folder moves, new Page creation, trash, and permanent deletion either commit before the snapshot is resolved or wait until after it; tests must force both orderings.

Refresh preview separately reports: Context config changes (goal/instructions and policy), Focus membership or Revision changes by Page, each mode's Search Scope additions/removals, and unavailable formal selectors. Preview is advisory. Confirm reruns resolution under the publication transaction and publishes only the newly resolved result; if anything changed since preview, return a refreshed preview and require another confirmation.

### 4. Separate exact Revision reads from RET-01 current-only search

Direct source reads may retrieve the exact frozen historical Revision if the Page is still active, the Revision remains retained, and the caller is currently authorized. Snapshot capture is not an authorization grant. RET-01 accepts only current Page revisions; a future Tool Gateway MUST compare every Page in the effective search allowlist against the frozen `revision_id`. If any is mismatched/unavailable, it returns a typed stale-snapshot outcome and no mixed candidates for that request. It must not ask Retrieval to search an old Revision, and CTX-01 adds no historical vectors. A new run may read a refreshed snapshot only after explicit user refresh.

### 5. Keep Session override handling as an immutable in-memory seam

Define a framework-neutral `ContextOverrides` value containing included/excluded formal Page/Folder selectors, transient inputs, and optional per-run search-policy overrides. `OverrideResolver` applies these to the shared Context manifest, validates every selector through `KnowledgeSourceAccess`, deduplicates Page references, and yields an immutable effective run snapshot. CTX-01 does not create Session tables, APIs, conversation history, or durable override rows. Future Session persistence owns those; the service receives an override value and cannot mutate shared Context by applying it.

### 6. Keep transient content run-scoped and explicit

`TransientSource` contains a generated stable source UUID, one of `editor_current`, `editor_selection`, or `pasted_text`, captured text, and non-sensitive display metadata. The immutable run snapshot holds the actual text for the lifetime of that run. It is not written to Context tables, shared snapshot manifests, Page revisions, search indexes, logs, or analytics; it is discarded when the run completes/cancels or fails. Durable transient/session history is outside CTX-01. Formal Page body text is fetched only on demand through `KnowledgeSourceAccess`, not copied into Context snapshots.

Persistent external material is a separate product concept from transient text. CTX-01 does not store uploads, URLs, external directories, or persistent pasted-source records in Context. This is a staged delivery boundary, not a deletion or reversal of the main spec's intended external-material capability. The UI must label run-scoped paste/editor inputs as temporary and must not show them as saved Context materials.

### 7. Use Focus injection modes and fail rather than truncate

`full` sources are fetched as exact frozen revisions using a batch exact-revision read operation. The operation revalidates the actor and every Page in one consistent authorization transaction and returns either all requested bodies or a generic unavailable-source result; it does not return a partial set. The application computes the complete input estimate against the selected model's usable context budget, including system instructions, user prompt and reserved output. If all content cannot fit, it returns a typed `context_budget_exceeded` with source IDs and does not start a run; there is no partial truncation and no auto-summary. `on_demand` sources are omitted from initial prompt material. CTX-01 can save and display this mode and provide the exact authorized SourceAccess contract, but until the later Tool Gateway registers a read tool, the Agent cannot actually request on-demand content. The UI must disclose this limitation; this change does not implement the Gateway.

`ContextBudget` is server-produced from the selected model's configured maximum input tokens, a model-compatible token estimator, reserved output capacity, and the actual assembled system/user/run prompt. Client input cannot set or raise it. Provider/model metadata alone is insufficient if it omits tokenizer compatibility or output reserve. If a trusted model configuration and compatible estimator are unavailable, full-content injection fails closed before run start; byte/character count MUST NOT be presented as exact token count. V1 does not add a tokenizer/provider framework; it exposes a narrow `ContextBudget` contract for the selected runtime. The exact model budget is deferred until a production model is selected.

### 8. Keep Focus, Scope and retrieval switches orthogonal

The UI shows Focus as “materials the Agent should prioritize or read” and Scope as “Pages a search tool may search.” Search scope modes are full Workspace, Focus-resolved Pages, custom Page/Folder selectors, and disabled. `disabled` and the independent keyword/semantic flags are consumed by later Tool Gateway registration; CTX-01 stores/returns policy and does not register tools. Page-read/tree-browse capabilities remain independent. Background RET-01 indexing is unaffected by Context policy.

### 9. Model empty, overlapping and changed Folder selections explicitly

Folder selectors expand through the same Workspace tree service into active Pages. Page selectors include only the selected Page, not its descendants. The resolver deduplicates by Page ID after expansion; if a Page is both Focus and Scope it has one revision mapping with independent Focus and mode-scope relations. An intentionally empty custom Scope stays empty and returns no proactive search candidates. A newly added Folder descendant is a membership change and makes the snapshot stale; no run receives it until refresh.

### 10. Use a bounded three-pane configuration flow

The existing `KnowledgeWorkspace` is the frontend shell. CTX-01 adds a Context list/configuration state to the left navigation, a Focus/Scope material manager and stale/refresh controls, while retaining the center editor and its local draft. The right Agent pane continues to show accessible material independently from editor focus. Context switches preserve the editor and draft per the main spec. A refresh preview lists added, changed, and unavailable source counts/identifiers; confirm creates a new snapshot, cancel leaves it untouched. No Session conversation UI or Agent execution capability is added here.

### 11. Give each resolver one responsibility and stable input/output types

| Component | Responsibility | Depends on |
|---|---|---|
| `ContextService` / `ContextApplicationService` | Authenticate by trusted actor, enforce Workspace ownership, persist shared Context configuration, coordinate transactions and snapshot publication. | Context repository, Unit of Work, `SnapshotBuilder`, `ChangeDetector`. |
| `ScopeResolver` | Expand Page/Folder selectors into active Page IDs for Focus and each mode policy; preserve explicit empty scopes and deduplicate overlaps. | `KnowledgeSourceAccess`, immutable Context config. |
| `OverrideResolver` | Apply a future Session's include/exclude and per-run policy overlay without modifying shared rows or widening Workspace access. | Shared snapshot manifest, ScopeResolver, `KnowledgeSourceAccess`. |
| `SnapshotBuilder` | Capture a complete Page/stable-Revision manifest and Focus/Scope membership under one Unit of Work; fingerprint/reuse identical manifests and atomically publish. | Context repository, ScopeResolver, `KnowledgeSourceAccess`, snapshot repository. |
| `ChangeDetector` | Compare current authorized resolution with the published fingerprint and return `fresh`, `stale`, or `unavailable` plus change counts/IDs without mutation. | Context repository, ScopeResolver, `KnowledgeSourceAccess`. |
| `SourceAccess` (`KnowledgeSourceAccess` adapter) | Resolve selected nodes and read exact frozen revisions after rechecking owner, Workspace, active state and Revision retention. | Existing Knowledge service/repository and request actor. |

The domain-facing contracts carry Folio IDs and immutable values only. A concrete Python shape is:

```python
class ContextService(Protocol):
    def create(self, actor: ActorIdentity, command: ContextCreate) -> ContextView: ...
    def update(self, actor: ActorIdentity, context_id: UUID,
               expected_config_version: int, command: ContextUpdate) -> ContextView: ...
    def refresh(self, actor: ActorIdentity, context_id: UUID,
                expected_config_version: int) -> SnapshotView: ...
    def freshness(self, actor: ActorIdentity, context_id: UUID) -> FreshnessReport: ...

class ScopeResolver(Protocol):
    def resolve(self, actor: ActorIdentity, workspace_id: UUID,
                selectors: tuple[SourceSelector, ...]) -> ResolvedPageSet: ...

class OverrideResolver(Protocol):
    def apply(self, actor: ActorIdentity, snapshot: FrozenRunSnapshot,
              overrides: ContextOverrides) -> EffectiveRunSnapshot: ...

class SourceAccess(Protocol):
    def read_exact_revision(self, actor: ActorIdentity, page_id: UUID,
                            revision_id: UUID) -> FrozenPageContent: ...
    def read_exact_revisions(self, actor: ActorIdentity,
                             refs: tuple[FrozenPageRevision, ...]
                             ) -> tuple[FrozenPageContent, ...]: ...
```

These are Folio-owned contracts, not Pydantic AI types. `read_exact_revisions()` validates every reference and returns all contents or fails without partial content; it runs in one fresh PostgreSQL `REPEATABLE READ`/Workspace shared-lock transaction or one SQLite `BEGIN IMMEDIATE` transaction. Methods that resolve/save Context state share the same Unit of Work. `OverrideResolver` is a contract-only seam in CTX-01 because there is no persisted Session. `ContextService.refresh()` is the only operation that publishes a changed shared snapshot.

### 12. Place configuration in the existing three-pane flow

Context list/create/edit lives in left navigation. A Context detail shows Goal and Instructions, then two clearly separate panels:

1. **Focus**: add Page/Folder, select full-content or on-demand, add current editor/selection/pasted text only to an upcoming run.
2. **Search Scope**: choose Workspace, Focus, custom Pages/Folders, or disabled; configure keyword and semantic switches independently per mode.

Staleness appears as an indicator with a reviewable diff separated into Context config, Focus sources, and each mode's Search Scope, including added/removed/changed/unavailable counts and names; the user explicitly confirms refresh. The confirm action repeats resolution and requires review again if the preview changed. The center Page and unsaved draft remain mounted when switching Context. The right pane displays the effective authorized sources for its run. Editor/selection/pasted text is labeled “temporary for this run,” never as a saved Context source. Session-local overlays are shown as temporary and are not editable through shared Context settings. On-demand mode is labeled as configuration-only until the later Tool Gateway is available.

## Mature-project references and transfer boundaries

- Claudian's public repository describes editor selection and inline editing and separates chat, editor features, execution contracts, providers, and composition. Its “vault as working directory” access model is intentionally not copied; Folio keeps server authorization and explicit selected sources. See [Claudian README and architecture](https://github.com/YishenTu/claudian) and its `src/features/chat`, `src/features/inline-edit`, `src/core/execution`, and `src/composition` source areas.
- Open Notebook documents reusable Sources linked to multiple Notebooks and explicit `Not included / Insights only / Full content` levels. Folio adopts reusable Context and explicit full/on-demand source treatment; it excludes generated Insights/Summaries in V1. See [Notebooks, Sources, Insights and Notes](https://github.com/lfnovo/open-notebook/blob/main/docs/2-CORE-CONCEPTS/notebooks-sources-notes.md) and [AI Context & RAG](https://github.com/lfnovo/open-notebook/blob/main/docs/2-CORE-CONCEPTS/ai-context-rag.md).
- Folio owns Context tables, authorization, selector expansion, stale detection, refresh, snapshot identity, override resolution and budget refusal. Pydantic AI Core is reused for run execution and typed `RunContext`; the Context domain imports no framework type. Harness Capability is not introduced by CTX-01.

## Snapshot and authorization sequences

```mermaid
sequenceDiagram
  actor Owner
  participant UI as Workspace UI
  participant API as FastAPI
  participant CS as ContextApplicationService
  participant KB as KnowledgeSourceAccess
  participant DB as Shared SQLAlchemy transaction
  Owner->>UI: Save Context / Focus / Scope
  UI->>API: authenticated request (Context ID)
  API->>CS: actor from trusted auth + command
  CS->>DB: begin; verify Workspace + Context/config version
  CS->>KB: resolve Page/Folder selectors in Workspace
  KB->>DB: expand active Page set + current Revision IDs
  CS->>DB: deduplicate; fingerprint; insert/reuse immutable manifest
  CS->>DB: atomically publish current_snapshot_id; commit
  API-->>UI: Context config + snapshot ID + freshness state
```

```mermaid
sequenceDiagram
  actor Owner
  participant UI as Agent Pane
  participant App as AgentRunApplicationService
  participant CS as ContextSnapshotPort adapter
  participant KB as Knowledge Read Service
  participant RET as RET-01 Retrieval service
  Owner->>UI: Start run with Context + transient text
  UI->>App: context_id, mode, prompt, transient input
  App->>CS: create_run_snapshot(trusted actor, context_id, overrides)
  CS-->>App: immutable manifest refs + run-scoped transient text
  App->>KB: read full Focus revisions / budget check
  KB->>KB: reauthorize every Page and exact Revision
  alt all full sources fit and are available
    KB-->>App: complete contents; no truncation
    App->>App: build Core RunContext from Folio contract
  else unavailable source or budget exceeded
    KB-->>App: typed refusal; do not start run
  end
  opt later Retrieval call
    App->>RET: query + server-derived Page allowlist
    RET->>KB: compare frozen revision IDs with current authorized IDs
    alt exact current revisions
      RET-->>App: current-only candidates
    else mismatch / revoked / trashed
      RET-->>App: no candidates; stale-snapshot outcome
    end
  end
  App-->>UI: run stream; transient text released at terminal state
```

```mermaid
sequenceDiagram
  actor Owner
  participant UI as Context settings
  participant CS as ContextApplicationService
  participant KB as KnowledgeSourceAccess
  participant DB as Shared transaction
  Owner->>UI: Click Refresh and confirm preview
  UI->>CS: refresh(actor, context_id, expected_config_version)
  CS->>DB: begin + lock Context configuration version
  CS->>KB: resolve all configured selectors/current revisions
  alt a configured source is unavailable
    KB-->>CS: unavailable source IDs
    CS->>DB: rollback; preserve old current snapshot
    CS-->>UI: actionable unavailable-source result
  else all selectors resolve
    KB-->>CS: normalized Page/Revision map
    CS->>DB: fingerprint and insert/reuse complete snapshot
    CS->>DB: compare config version; update current_snapshot_id; commit
    CS-->>UI: new snapshot ID and freshness state
  end
```

## Risks / Trade-offs

- [Existing revision identity is an integer composite key while Foundation expects UUID] → Add a stable UUID column/backfill in a reversible Alembic migration; retain integer version semantics and test both SQLite and PostgreSQL. Do not start snapshot implementation before verifying migration behavior on existing databases.
- [Workspace-wide manifests can create many Page/Revision references] → Persist only normalized IDs and snapshot membership, reuse identical fingerprints, never copy bodies, and measure storage/refresh latency at increasing Page counts before selecting limits.
- [A snapshot can become stale immediately after refresh] → Snapshot remains a historical run selection; direct reads reauthorize and return exact revisions, while current-only Retrieval fails closed on mismatch.
- [Full content can exceed the model input budget] → Require reliable runtime budget input; fail before run with source IDs, never truncate silently, and use on-demand source reads as the user-controlled alternative.
- [Current KnowledgeTreeService methods open their own Session] → Add a transaction-aware narrow source-resolution/read path or repository adapter that shares the Context Unit of Work; avoid composing multiple independent reads into a falsely “consistent” snapshot.
- [SQLite and PostgreSQL have different locking/concurrency behavior] → Use optimistic Context `config_version` compare-and-swap plus transaction uniqueness; add dialect-specific concurrency integration tests. Supabase remains unverified.
- [Transient content may contain sensitive unsaved editor text] → Keep it only in the in-memory immutable run snapshot, exclude it from logs, shared Context persistence and analytics, and clear it on every terminal path.

## Migration Plan

1. Add stable `page_revisions.revision_id` UUID with unique constraint and backfill existing rows; keep existing revision number and composite lookup behavior.
2. Add Context selector, policy, immutable snapshot and snapshot-membership tables plus foreign keys/indexes through Alembic. Do not rewrite existing Knowledge data.
3. Implement domain/service ports, authenticated APIs, Context UI, and strict authorization/freshness tests.
4. Verify SQLite upgrade and PostgreSQL upgrade against isolated databases; test downgrade only where safe, and document that deleting snapshots/config is not part of normal rollback.
5. Enable Context routes only after migration and service tests pass. Existing knowledge and Agent demo routes remain unchanged.

## Open Questions

- External source formats beyond the confirmed pasted-text transient input remain governed by the existing product brief's open question; CTX-01 does not decide file/URL ingestion.
- Exact production model context-window budgets remain unknown until a production model is selected; full injection without a reliable budget fails closed.
- The contract for archived Context removal/retention and deletion of Context configuration has no confirmed product rule; this change preserves Context records and snapshots until that lifecycle is decided. Knowledge source records are never deleted as a side effect of Context removal.
