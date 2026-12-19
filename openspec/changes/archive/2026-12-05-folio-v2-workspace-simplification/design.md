# Design

## Context

The current frontend mounts `ContextWorkspaceManager` from `KnowledgeWorkspace`; it owns Context CRUD, Goal/Instructions, Focus/Scope policies, transient input, refresh preview, and embeds `SessionPanel`. Session and Runtime APIs are nested under `/workspaces/{workspace}/contexts/{context}/sessions`. `SessionRow` and `AgentRunRow` have composite Context foreign keys. `SessionTurnRow` records a Context Snapshot ID, while AgentRun already stores frozen source and search-policy JSON. Context snapshots store source IDs/Revision IDs, not Page bodies. `PageEditor` already persists drafts and revisions but has no independent read/edit state.

## Goals / Non-Goals

**Goals:**

- Remove Context as an active product and runtime parent while retaining auditable historical Run inputs.
- Use Workspace-owned Sessions with per-Session Goal/Instructions and Run-scoped source mentions.
- Establish the workspace shell as the single home for navigation, documents, and Agent modes.
- Preserve current authorization, revision, retrieval, evidence, proposal, history, and draft guarantees.

**Non-Goals:**

- Persistent external-source ingestion, web search, new-note proposals, or a redesigned Research strategy.
- Changes to Knowledge Page/Revision semantics, Retrieval indexing, Agent framework, or proposal approval rules.

## Decisions

### 1. Replace Context Snapshot with immutable RunInputSnapshot

Add a generic `run_input_snapshots` record containing `id`, `owner_id`, `workspace_id`, `session_id`, `schema_version`, canonical non-body basis JSON, fingerprint, and creation time. It has ownership-aware foreign keys to Workspace and Session and no foreign keys to Page or Revision. Each Run references exactly one snapshot; a successful Turn references that same ID. The snapshot stores Session Goal/Instructions, mode/capability IDs, server search policy, source selectors, resolved Page/Revision identities and non-sensitive provenance. It never stores formal Page bodies or run-scoped transient text.

The snapshot is the canonical source basis. Remove duplicate Context identity fields and duplicate selector/source basis columns from Run/Turn where equivalent data is now represented by the immutable snapshot; keep operational Run status, fencing, and queryable mode fields that serve runtime admission. Database constraints enforce that Run and Turn snapshots belong to the same Workspace/Session.

Historical migration creates a context-independent snapshot for each existing Run from its exact Context Snapshot, Session override, frozen sources, mode, capability, and search policy data. Historical Context/Session selectors remain in those snapshots only. For new Runs, no `@` means the authorized current Workspace set captured at admission; explicit `@` means only the deduplicated active Page set resolved from the mentioned Page/Folder IDs. Both freeze Revision IDs under the Workspace consistency boundary. Every later source read still revalidates current access and lifecycle.

Alternative considered: retain Context tables invisibly as the active Runtime root. Rejected because it preserves the removed aggregate and keeps Context foreign keys throughout Session and Run. Alternative considered: duplicate all basis JSON directly in AgentRun and Turn. Rejected because it creates two mutable copies; the shared immutable snapshot gives one identity for execution and history.

### 2. Move Session configuration and routes to Workspace ownership

`SessionRow` directly references owner and Workspace, stores Goal/Instructions plus a configuration version, and no longer stores `context_id`. Session source selectors, frozen Focus/Scope tables, Context search-policy tables, and Context APIs are removed after migration. New Run search policy comes from the already confirmed server-side mode defaults; no advanced Context configuration UI remains.

New routes are rooted at `/api/workspaces/{workspace_id}/sessions/{session_id}`. Run admission takes only authenticated Workspace/Session identity, submission ID, user message, and optional typed mention IDs/kinds. The server resolves selectors; it ignores client-supplied owner, Page Revision, capability implementation, and underlying index identity. Old Context-nested Session/Run routes are removed at cutover and return the existing non-disclosing unavailable-resource response.

### 3. Resolve mentions through existing Knowledge and Retrieval services

The mention picker reuses the Workspace node tree/title lookup and stable Page IDs. Folder expansion uses the existing Workspace tree service and includes nested descendant Pages, deduplicated by ID. Empty or invalid selections fail closed. Search tools remain independently registered according to the confirmed Research/Editing/Curator defaults; explicit selectors narrow their service-level Page allowlist. No current editor Page, backlink, search result, or title alone expands scope.

Current-only Retrieval remains unchanged: a candidate at a Revision different from the snapshot is rejected or the operation fails closed; it is never replaced with a current Revision. Exact Page reads use the existing authorized source service. The Workspace database consistency boundary protects initial resolution; per-read authorization protects revocation after admission.

### 4. Integrate existing UI components into one workspace shell

Refactor `KnowledgeWorkspace` into navigation, document, and collapsible Agent areas. Move Session list, mode selector, assistant-ui thread/composer, streamed events, Research output, citations, and proposal review into the right panel. Keep `PageEditor` mounted while toggling BlockNote editability; default to read-only, and preserve IndexedDB recovery, conflict handling, history, and save behavior. Switching Session or mode must not change the selected Page or editor draft.

The UI shows real status and tool events already delivered by Runtime. It adds no simulated Agent output or new workflow entry point. Figma's specific frame was not readable during proposal because the connected design tool failed to open the file session; visual implementation must use the supplied approved workspace design once the link/tool access is available.

### 5. Migrate Context data with an expand/copy/contract sequence

1. Preflight: take an operator-managed backup, verify the schema revision, and require the app/Run executors to be quiesced with no active Run. Abort if an active Run exists; never convert it into a resumable task.
2. Expand: create Session Goal/Instructions fields and `run_input_snapshots`; add new snapshot references while retaining legacy tables/columns.
3. Copy: for each Session, copy Goal/Instructions from its bound Context's *published* Snapshot (not unrefreshed mutable config). For each historical Run, materialize its Context Snapshot + Session overrides + Run-specific sources/mode/policy as a generic immutable basis. Historical Turns point to that basis. Contexts without Sessions are not copied into active product configuration.
4. Switch: deploy code that reads/writes only Workspace-owned Session and RunInputSnapshot contracts. Verify counts, ownership, fingerprints, exact Page/Revision identities, transcript loading, and route authorization before contract cleanup.
5. Contract: remove Context FKs and legacy config/selector/snapshot tables in a later ordered Alembic revision after parity verification. Update the SQLite-to-PostgreSQL offline migrator in the same sequence. Keep exactly one migration head.

If any copy validation fails, abort before contract cleanup and retain legacy tables. Rollback uses the pre-migration database backup; downgrade after destructive contract cleanup is not promised as a lossless reconstruction for Contexts with no Sessions.

### 6. Request and lock flow

```mermaid
sequenceDiagram
  participant UI as Workspace UI
  participant API as FastAPI
  participant S as Session/Run services
  participant K as Knowledge consistency boundary
  participant DB as PostgreSQL or SQLite
  participant Core as Pydantic AI Core
  UI->>API: submit(message, optional @ node IDs, submission ID)
  API->>S: authenticate owner + admit Session Run
  S->>K: resolve Workspace or @ Page set + exact current Revisions
  K->>DB: lock Workspace boundary; authorize and resolve active tree
  DB-->>S: frozen source IDs/Revisions
  S->>DB: atomically create Run + immutable RunInputSnapshot
  S-->>API: accepted Run ID/status
  API->>Core: execute with frozen instructions and registered tools
  Core->>S: tool request
  S->>K: reauthorize source and enforce Run allowlist/fence
  K->>DB: short read transaction
  DB-->>K: exact authorized body/result
  K-->>Core: tool result
  Core-->>UI: streamed status and response events
  API->>S: commit successful Turn with snapshot reference
  S->>DB: one atomic Run/Turn/Evidence/Proposal transaction
```

Keep the existing lock order: Workspace consistency boundary → Session → Run; tool reads use Workspace authorization and Run fence in the existing order. No model or external call holds a database transaction.

## Risks / Trade-offs

- [Large Workspace produces a large per-Run source manifest] → Store identities and Revision IDs only, reuse compact canonical serialization, measure admission size/latency, and fail with a clear bound instead of truncating.
- [Historical Context snapshots may contain legacy/incomplete configuration] → Convert from stored immutable values only; mark unverifiable basis fields unavailable and keep it display-only, never synthesize them from current config.
- [SQLite and PostgreSQL migration behavior differs] → Keep portable JSON/UUID types, use shared SQLAlchemy constraints where possible, and run isolated integration migration tests on both databases.
- [Page changes after Run admission make current-only Retrieval stale] → Preserve RET-01 fail-closed behavior; use exact authorized read where the tool contract permits, otherwise return a stale/unavailable result.
- [Workspace shell refactor could lose editor work during Session changes] → Keep editor mounted and add browser tests that switch modes/Sessions with IndexedDB drafts pending.

## Open Questions

None. The legacy scope migration rule was confirmed: only historical Runs retain old Focus/Scope overrides; new Runs use Workspace default or explicit per-Run `@` selectors.
