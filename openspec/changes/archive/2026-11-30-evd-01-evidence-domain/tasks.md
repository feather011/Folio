# Tasks

## 1. Evidence schema and source locator

- [x] 1.1 Add Evidence record, span, Citation, and link models with opaque Knowledge IDs and Session-owned foreign keys; verify schema constraints on SQLite and PostgreSQL.
- [x] 1.2 Add Alembic migration after `0010_session_domain` for Evidence tables and required same-Turn message uniqueness; verify one linear migration head and upgrade/downgrade behavior on isolated databases.
- [x] 1.3 Implement locator validation for Page, whole Block, and multi-span fragment Evidence using RET-01 paths, half-open codepoint ranges, hashes, and derived UTF-16 offsets; verify duplicate Block IDs, Unicode, boundary, and malformed-locator tests.
- [x] 1.4 Implement canonical Evidence deduplication only within one Turn by exact ordered source locator rather than body hash alone; verify same-Turn duplicates reuse an ID, identical text at distinct paths stays distinct, and later Turns receive independent Evidence IDs.
- [x] 1.5 Enforce same-Session/same-Turn ownership across Citation message anchors, Evidence links, and owning Turn using composite keys/foreign keys; verify cross-Turn and duplicate-anchor inserts fail on SQLite and PostgreSQL.

## 2. Durable evidence and citations

- [x] 2.1 Implement an Evidence persistence port that receives the caller-owned SQLAlchemy UoW, validates frozen formal-source membership and retention eligibility, and only flushes; verify no internal commit and rejection of transient or unknown provenance.
- [x] 2.2 Extend the successful-Turn durable envelope to atomically persist explicitly retained/cited Evidence, spans, structured Citation anchors, and Evidence links; verify success idempotency digest includes only approved durable descriptors.
- [x] 2.3 Add rollback and lifecycle handling so any Session/Turn/Evidence/Citation write failure leaves no partial durable set and Session deletion cascades only Session-owned Evidence rows; verify fault-injection rollback and Knowledge deletion remains unblocked.
- [x] 2.4 Implement authorized Citation/Evidence resolution through one exact-Revision Knowledge consistency boundary; verify all-or-nothing spans, non-disclosing unavailable results, and current title/path only after authorization.

## 3. API contracts and integration verification

- [x] 3.1 Add owner-scoped read contracts for Citation and Evidence with stable IDs, per-message derived display numbering, and no numeric-Markdown identity parsing; verify cross-Session, cross-Workspace, cross-Turn, and forged-ID rejection.
- [x] 3.2 Extend the SQLite-to-PostgreSQL migration utility for Evidence, spans, Citations, links, and source identities; verify empty migration and populated round trip with exact locator values.
- [x] 3.3 Add real PostgreSQL concurrency tests for concurrent source revocation/trash/delete versus resolution and Turn commit, preserving Workspace → Context → Session lock order; verify reads are complete from one authorized snapshot or fail closed.
- [x] 3.4 Add deterministic service/API contract tests and OpenSpec-to-implementation traceability for every Evidence requirement; verify no test invokes a real Agent Run and no test double is reported as Run integration.

## Workflow follow-up

- After implementation and user acceptance, Sync the accepted Evidence capability and Archive this Change using the project OpenSpec workflow.
