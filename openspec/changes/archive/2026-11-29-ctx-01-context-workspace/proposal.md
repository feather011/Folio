# Proposal

## Why

Folio already has an Agent runtime contract that accepts a run-frozen Context snapshot, but it has no persisted Context domain to assemble that snapshot. Users need reusable, explicitly configured workspaces that distinguish prominent Focus material from the broader Scope available to search, while preserving the Knowledge Base's current authorization and revision rules.

## What Changes

- Extend the existing Context Workspace capability with persistent Context configuration, independently managed Focus sources and search Scope, and explicit stale-state detection/refresh.
- Define an immutable persisted Context Snapshot manifest and a separate in-memory Run Snapshot that pins formal Page IDs to saved Revision IDs, carries only run-scoped transient text, and remains subject to authorization on every formal read.
- Define mode-specific keyword and semantic search policies, folder expansion and deduplication, and fail-closed behavior for empty, stale, deleted, unavailable, or unauthorized sources.
- Specify a frontend flow for Context configuration, Focus/Scope selection, stale-source review, and explicit refresh without changing the current editor page or draft.
- Define a narrow Session override seam for temporary inclusion/exclusion and policy overrides. Full Session persistence and Session UI remain out of scope.
- Keep uploaded files, URLs, and other persistent external-material ingestion out of CTX-01. The existing main spec still defines that broader product capability; CTX-01 will deliver only formal Page/Folder sources and run-scoped editor/selection/pasted text.

## Capabilities

### New Capabilities

None. This change extends the existing `context-workspace` capability.

### Modified Capabilities

- `context-workspace`: clarify persistent Context configuration, separate Focus and search Scope, freeze immutable source revisions per run, detect changes and refresh explicitly, and define transient-source/authorization behavior.
- `agent-foundation`: clarify that a run freezes the Context's current published snapshot; the run does not independently adopt a newer Page Revision before the owner explicitly refreshes Context. Agent execution and streaming behavior remain unchanged.

## Impact

- Expected backend areas: new Context domain/application services and SQLAlchemy/Alembic persistence using the existing application database; integration with `KnowledgeTreeService`, authenticated Workspace ownership, and the Agent Foundation `ContextSnapshotPort`.
- Expected frontend areas: existing Workspace shell and Agent context panel, with Focus and Scope configuration, source freshness indicators, explicit refresh, and transient editor inputs.
- No Agent engine changes, Retrieval schema/API changes, historical vector indexing, Session persistence, Evidence/Proposal persistence, Tool Gateway, or Research Agent are included.
- Existing SQLite Knowledge Base operation remains supported. PostgreSQL behavior uses the same application boundary. Supabase compatibility is not asserted by this proposal.

## Reference Basis

- [Claudian](https://github.com/YishenTu/claudian) demonstrates attaching the current editor context and selection to an Agent interaction; Folio adopts this user-facing context affordance, but replaces vault-wide process access with explicit server-authorized sources.
- [Open Notebook's source and notebook model](https://github.com/lfnovo/open-notebook/blob/main/docs/2-CORE-CONCEPTS/notebooks-sources-notes.md) separates reusable source records from notebook membership and gives sources explicit context-inclusion levels. Folio applies the separation between reusable Context, Focus, and Scope without copying its generated Insights/Summary feature, which is explicitly excluded from V1.
- Repository evidence: `openspec/specs/agent-foundation/spec.md`, `backend/folio/agent_runtime/contracts.py`, `backend/folio/agent_runtime/application.py`, `backend/folio/knowledge_tree.py`, and `backend/folio/retrieval_api.py`.
