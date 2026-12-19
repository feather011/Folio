# Design

## Context

The reviewed Agent Governance main spec requires one-page whole-proposal review, explicit user acceptance, permission checks, base-version checks, and regeneration after a stale base. Knowledge uses immutable BlockNote JSON revisions and a Workspace-first CAS write path; `KnowledgeTreeService.save_page` appends a revision and RET-01 indexing intent in the same transaction. SES-01 currently has no Proposal persistence or review API. The exact new behavior is in `specs/proposal-domain/spec.md`.

## Goals / Non-Goals

**Goals:** Preserve complete candidate documents until explicit review; generate a faithful review representation; apply through Knowledge's existing revision append and index-intent transaction; scope all reads/writes to authenticated owner and Workspace.

**Non-Goals:** Agent proposal generation, Page creation or metadata changes, automatic merge, partial acceptance, patch application, bulk edits, Proposal search, or changing the Knowledge editor's BlockNote persistence format.

## Decisions

### Proposal record and lifecycle

Use a `proposals` table with application-generated UUID, owner/workspace/session/turn IDs, opaque `target_page_id` and `base_revision_id`, nullable full candidate JSON, document schema version, safe rationale (nullable), status (`pending`, `accepted`, `rejected`), status version, `content_cleared_at`, timestamps, and nullable accepted revision UUID. `content_cleared_at` is a content-retention marker, not another Proposal status: accepted/rejected outcome remains auditable after purge. Add `proposal_sources` for every formal Page/Revision dependency, independently of optional Evidence links; source rows hold opaque IDs and verified locator/provenance metadata only, no source body or title snapshot. Add a digest over the validated canonical candidate and approved provenance for create retries; do not hash raw transient input. Add a unique constraint to identify one proposal per originating Turn and target Page unless the request explicitly gives a stable proposal key; on replay return the existing identical proposal and reject a different durable payload. Use Session/Turn foreign keys and no Knowledge FK, so Page deletion is not blocked. Accepted/rejected proposals are terminal and cannot append another revision.

The source text of the base is not copied into Proposal storage. Review reads the exact base Revision and candidate under current owner authorization and revalidates all `proposal_sources` in the same read boundary. The candidate is the complete future document; `base_revision_id` is its formal write precondition. A dedicated diff adapter compares BlockNote structures for display and reports additions, removals, moves, text, marks, and link-target changes; storage always remains full BlockNote JSON. If the target or any required source is unavailable or unauthorized, the review response is non-disclosing and unavailable.

### Candidate validation and durable provenance

Before persistence, call the same BlockNote canonicalization/schema validation used by Knowledge saves, then enforce a configured maximum serialized document size and allowed block/inline content rules. Internal links must keep stable Page IDs and are revalidated by the Knowledge write path on acceptance. Candidate source dependencies are an explicit complete manifest of Page/Revision IDs plus source locators. Optional Citation/Evidence links are display/support relations and do not substitute for that manifest. If the source pipeline cannot establish complete provenance for formal-source-derived candidate content, reject the candidate. Rationale is bounded plain text and passes SES-01 retention classification; unknown, transient-derived, or sensitive content is omitted or rejected rather than stored. Candidate creation is allowed only as part of a successful Turn's approved durable commit envelope; it is not an independent public “generate proposal” endpoint. The Run Manager remains future work.

### Accept transaction and same Knowledge write path

Proposal acceptance is initiated by the authenticated user. The application service opens one write UoW and follows Workspace → Context → Session → Proposal ordering. It verifies actor ownership and active target Page, locks the Page/Workspace consistently through the Knowledge service boundary, checks `status=pending`, then checks the Page's current stable Revision UUID equals the proposal base UUID. It calls a narrow `append_revision_in_uow(db, ...)` Knowledge application port that performs existing BlockNote validation, revision CAS, immutable revision append, page-link maintenance, and RET-01 intent recording without committing. It then marks Proposal accepted and stores the resulting Revision ID; only the outer UoW commits. No direct ORM insert of PageRevision from Proposal code.

The Knowledge API currently exposes `save_page` which owns its transaction and checks a numeric editor version. The implementation must add/reuse a transaction-aware application port while preserving existing public API semantics. The port will additionally compare exact `revision_id` so UUID identity is authoritative. A lock or CAS loss maps to a stale proposal response. Simultaneous accepts of proposals for one base revision serialize on Workspace/Page and at most one succeeds. If the response is lost after commit, retry observes terminal accepted state and returns the stored result, without another Page revision. Conflicting reject/accept is resolved by the same Proposal row lock and status-version CAS.

```mermaid
sequenceDiagram
  participant UI as Review UI
  participant PS as Proposal service
  participant KS as Knowledge revision port
  participant DB as Shared SQLAlchemy UoW
  UI->>PS: Accept proposal (actor, proposal ID, expected status version)
  PS->>DB: Begin; authorize; lock Workspace → Context → Session → Proposal
  PS->>DB: Check pending state and exact current Revision UUID = base UUID
  PS->>KS: Append candidate as immutable Revision in same UoW
  KS->>DB: Validate document; append revision; maintain links; record RET intent
  PS->>DB: Mark accepted; store new Revision UUID; commit once
  alt stale or any write fails
    PS->>DB: Roll back; leave Page and Proposal unchanged
  end
```

### Preview and editor draft protection

The frontend reuses the current IndexedDB draft lookup keyed by owner/workspace/page. Before sending accept, it blocks on an unresolved draft and offers explicit save, copy/export, or discard paths that already exist; no silent discard. The draft check is only a local usability guard. The server always performs active-page authorization and exact Revision CAS, protecting other tabs/devices. After a successful accept, invalidate the page query, load the new Revision, and leave unrelated drafts untouched.

Claudian's Inline Edit and VS Code's review surface are references for selection-aware diff and accept/reject interaction; Folio will reuse its BlockNote editor, draft store, and History diff conventions. The diff is rendered from the frozen base and complete candidate, not used as a patch. No full three-column Agent workspace is part of this Change.

### Lifecycle and unresolved target deletion policy

Deleting a Session cascades Proposal rows and candidate bodies. An accepted Page Revision remains Knowledge-owned and is not reverted if Proposal history is deleted. A Proposal never blocks Knowledge deletion. Target trash preserves candidate bytes but blocks preview and application until restoration and revalidation. Permanent deletion of target or any recorded supporting formal source clears candidate, rationale, and other sensitive copies in the same Knowledge deletion transaction; it leaves only non-sensitive audit/status metadata with `content_cleared_at`. Access revocation blocks content preview/application without itself purging content. Clear-content updates do not change the Proposal's pending/accepted/rejected state. The common Workspace write lock serializes deletion and acceptance.

No product decisions remain open for this Change. The implementation must verify that every Knowledge permanent-delete entry point funnels through the cleanup hook; current inspection identified `KnowledgeTreeService.empty_trash` as the physical purge operation.

### Combined successful Turn transaction and integration order

The future Run Manager owns the single successful-Turn transaction and composes Session, Evidence, then Proposal persistence adapters. Each domain service receives the shared SQLAlchemy Session, performs authorization/validation and flush only, and never commits. The durable digest includes normalized approved Evidence/Citation/Proposal business content and source identities, but excludes generated database IDs, random display IDs, and timestamps. The run ID remains the idempotency lookup key; ownership is checked before replay lookup, and replay lookup precedes history-version CAS. On an identical replay, return the Turn and originally stored child identities without reinserting records. A Proposal content-clear marker is monotonic: replay never restores purged candidate/rationale data. Any domain failure rolls the entire commit back. Evidence has no dependency on Proposal; Proposal may reference Evidence via a narrow same-Turn stable-ID contract. Therefore implement and migrate EVD first, then PRP. Keep one Alembic head by chaining the PRP migration after EVD, and serialize shared changes to `session_service`, ORM registry, migration utility, and turn-commit envelope. Domain schemas and most unit tests can be developed independently before that integration window.

```mermaid
flowchart LR
  UI[Future Review UI] --> API[Proposal API]
  API --> PS[Proposal Application Service]
  PS --> KS[Knowledge Revision Port]
  KS --> KB[(Knowledge + RET intent)]
  PS --> PDB[(Proposal tables)]
  RM[Future Run Manager / outer UoW] --> SS[Session commit adapter]
  RM --> ES[Evidence persistence adapter]
  RM --> PS
  SS --> PDB
  ES --> PDB
  subgraph Shared transaction owner
    RM
  end
```

## Risks / Trade-offs

- **Knowledge save currently owns its transaction** → add a narrow transaction-aware port and test it against existing `save_page`; never duplicate writes or nest commits.
- **Candidate JSON is durable content** → admit only successful-Turn approved payloads; validate and size-limit before storage; preserve authorizing provenance; unresolved deletion retention remains a review gate.
- **Diff may hide structural changes** → test BlockNote block, mark, table, code, and internal link changes; keep raw candidate unchanged.
- **Local draft check races other tabs** → treat the server Revision CAS as authoritative and return conflict without mutating either Proposal or Knowledge.
- **Two changes share turn transaction/migration files** → apply EVD before PRP; establish a single Alembic chain and serialize shared-file integration.

## Migration Plan

Create Proposal tables in an Alembic revision descending from the EVD revision after the EVD Change is integrated. Register model and extend `sqlite_to_postgres.py`; verify both empty-schema upgrade and populated migration with complete Session/Turn/Proposal provenance in isolated SQLite and PostgreSQL. Do not migrate real data in this phase. Pre-feature downgrade can remove empty schema; once rows exist, refuse downgrade unless the operator explicitly exports/preserves Proposal data.

## Open Questions

No unresolved product decisions remain. The primary implementation risk is ensuring cleanup is invoked from every physical Knowledge deletion path and tested within the same transaction.

## References

- Folio Agent Governance main spec: `openspec/specs/agent-governance/spec.md`.
- Folio Knowledge CAS, revision append and RET intent: `backend/folio/knowledge_tree.py`.
- Folio SES-01 atomic Turn and lock order: `backend/folio/session_service.py`, `backend/folio/session_models.py`.
- Claudian Inline Edit and word-level review reference: [official repository](https://github.com/YishenTu/claudian).
- VS Code agent change review reference: [Review and revert agent changes](https://code.visualstudio.com/docs/agents/run/review-code-edits).
- These references inform interaction only; Folio retains owner authorization, full-document storage, revision CAS, and explicit user acceptance.
