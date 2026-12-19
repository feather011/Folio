# Proposal

## Why

Folio can already freeze and read exact Page Revisions, and Retrieval can locate BlockNote ranges, but a successful Agent Turn has no durable, precise citation identity. Evidence Domain will let users verify a cited Page, Block, or text span without copying source bodies into another long-lived store or granting old references continued access.

## What Changes

- Add a Session-scoped Evidence Domain for explicitly retained or cited formal Knowledge sources.
- Reuse RET-01 source paths, Block IDs, half-open codepoint ranges, UTF-16 interoperability offsets, and fragment hashes; store Page/Revision identities without Knowledge foreign keys.
- Add stable Evidence and Citation identities, with message-local presentation numbering and support for one conclusion citing multiple Evidence records.
- Resolve exact historical Revisions through current authorization and availability checks in the same consistency boundary as the source read.
- Commit durable Evidence and Citation rows atomically with an eligible successful Session Turn; leave candidates run-scoped and transient until that commit.
- Keep claim graphs, scoring, fact verification, source-body duplication, and real Agent execution out of this change.

## Capabilities

### New Capabilities

- `evidence-domain`: Persist precise, authorized source references and message citations for successful Session Turns.

### Modified Capabilities

None. Existing Agent Governance and Session Domain requirements remain authoritative; this change adds a dedicated Evidence Domain contract without changing their reviewed behavior.

## Impact

- Backend domain and persistence: a new Evidence service/model and migration, integrated with `SessionDomainService.commit_successful_turn`.
- Source access: reuse exact Revision reads and authorization contracts from `ContextApplicationService` / Knowledge services and RET-01 source resolution.
- Frontend: extend future Session transcript rendering with citation anchors, stable IDs, and unavailable-source states; no Agent Run UI is introduced.
- Migration: update the SQLite-to-PostgreSQL offline migration utility and validate both dialects.
- Verification: unit, SQLite, PostgreSQL, migration, source-resolution concurrency, and transcript contract tests.
