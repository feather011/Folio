# Proposal

## Why

Folio's governance already requires whole-Page review before Agent-authored knowledge changes, but there is no durable Proposal domain to hold a candidate independently from the current Page or to apply it with the existing revision CAS. A dedicated domain will make review explicit and preserve the current Page until the owner accepts a current proposal.

## What Changes

- Add a Proposal for one existing Page, scoped to its owner, Workspace, Session, and originating successful Turn.
- Store the complete candidate BlockNote body and the exact base Revision ID; do not mutate the Page while the Proposal is pending.
- Provide authorized base/candidate/diff reads and whole-proposal accept or reject operations.
- Record the complete formal-source dependency manifest separately from optional Evidence/Citation links; revalidate the target and every required source during preview and acceptance.
- On acceptance, require the target Page to remain active and its current Revision ID to equal the Proposal base; apply by appending a new immutable body Revision through the Knowledge write path and its same-transaction Retrieval intent.
- Reject stale application without changing the Page; require a new proposal and review, consistent with Agent Governance.
- Persist eligible proposals in the same outer transaction as their successful Turn; domain services receive the shared unit of work and never commit independently.
- Keep create-Page proposals, metadata changes, patch merges, auto-merge, conflict resolution UI, Agent execution, and Proposal history search out of scope.

## Capabilities

### New Capabilities

- `proposal-domain`: Persist and review one-Page BlockNote body proposals, then accept or reject them under current ownership and base-Revision checks.

### Modified Capabilities

None. `agent-governance` remains the high-level rule that knowledge changes require whole-proposal review and stale proposals require regeneration. This Change defines the dedicated Proposal behavior without changing that reviewed policy.

## Impact

- Backend: a Proposal service/model/migration and a narrow call into `KnowledgeTreeService` for CAS-protected revision append.
- Persistence: new Proposal rows reference Page and Revision IDs without blocking Page deletion; SQLite-to-PostgreSQL offline migration must include the new schema.
- Frontend: a future review surface for full-body diff, accept, and reject; no Agent run/send interface is added.
- Tests: authorization, revision conflict, atomic revision append/index intent, and database migration coverage.

## Confirmed lifecycle

- Trash preserves but hides candidate content; restore revalidates authorization and base Revision.
- Permanent deletion of the target or any recorded formal source clears candidate body, rationale, and sensitive copies while retaining non-sensitive Proposal metadata.
- Authorization revocation blocks preview/application. Session deletion removes Session-owned Proposal data without reverting accepted Knowledge.
