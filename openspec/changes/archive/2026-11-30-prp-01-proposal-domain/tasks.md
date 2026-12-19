# Tasks

## 1. Apply preconditions and data contract

- [x] 1.1 Record the user-confirmed lifecycle policy for trash, restore, permanent deletion, revoked access, stale base, and Session cascade consistently across proposal/spec/design/tasks.
- [x] 1.2 Add Proposal model and Alembic migration after the accepted EVD migration, with no Knowledge foreign keys, Session/Turn ownership, status-version constraints, and candidate-size enforcement; verify one migration head and SQLite/PostgreSQL constraints.
- [x] 1.3 Extend SQLite-to-PostgreSQL migration for complete Proposal provenance, validated candidate BlockNote JSON, Evidence references, status, and accepted Revision identity; verify empty and populated migration fixtures.

## 2. Proposal creation and review

- [x] 2.1 Implement canonical BlockNote candidate validation and safe-rationale eligibility using existing Knowledge and SES-01 retention rules; verify rich content, internal links, malformed JSON, size limits, and transient/sensitive rejection.
- [x] 2.2 Implement owner-scoped creation of pending one-Page proposals only through the successful-Turn persistence port; verify creating a proposal does not alter the Page and replay is idempotent only for the same approved durable payload.
- [x] 2.3 Implement authorized base/candidate reads and structural diff presentation contracts; verify block, mark, table, code, and internal-link changes are represented while the stored candidate remains unchanged.
- [x] 2.4 Implement whole-proposal rejection and terminal-state guards; verify reject leaves Knowledge unchanged and repeated terminal actions cannot re-apply a proposal.
- [x] 2.5 Implement same-operation terminal idempotency and opposite-operation conflict, including successful-Turn replay after candidate clearing; verify stable original IDs and no rehydration of cleared content.

## 3. Atomic acceptance and client review

- [x] 3.1 Add the transaction-aware Knowledge revision append port that validates the candidate, compares exact base Revision UUID, appends immutable history, maintains links, and records RET intent without committing; verify existing `save_page` behavior remains unchanged.
- [x] 3.2 Implement Proposal acceptance in the shared UoW using Workspace → Context → Session → Proposal ordering; verify page/Proposal/RET intent atomicity, rollback injection, two proposals racing on one Page, accept-vs-reject, and response-loss retry.
- [x] 3.3 Record complete formal source dependencies separately from Evidence/Citation links and revalidate all target/supporting sources during preview and acceptance in a consistent UoW; verify revoke/trash/delete races fail closed.
- [x] 3.4 Wire permanent Knowledge deletion to clear sensitive Proposal copies for target/supporting Page IDs across direct Page, subtree and empty-trash paths in the deletion transaction; verify metadata remains and every deletion path is covered.
- [x] 3.5 Add frontend review contracts for full-document preview, unavailable sources, explicit accept/reject, and terminal retry semantics; block acceptance while target-page draft/autosave is unresolved; verify Vitest states.
- [x] 3.6 Add Playwright coverage using isolated real APIs for review, source authorization, target trash/restore/permanent deletion, stale-base conflict, accept/reject retries, refreshed Page revision, and local-draft protection; verify no fake Agent-send entry point is exposed.

## 4. Joint integration and verification

- [x] 4.1 Normalize the successful-Turn durable digest over approved Evidence/Citation/Proposal business payloads only, excluding generated IDs/timestamps; verify ownership-before-replay, replay-before-history-CAS, original identity return, and no resurrection after permanent clearing.
- [x] 4.2 Integrate Proposal persistence into the single successful-Turn transaction after EVD persistence without changing SES-01 ownership, idempotency, or history CAS; verify injected failures roll back the full Turn/Evidence/Proposal group.
- [x] 4.3 Run SQLite and real PostgreSQL unit/integration suites plus existing Knowledge, Retrieval, Context, Session regressions; verify counts and distinguish deterministic contract fixtures from live database evidence.
- [x] 4.4 Verify target-unavailable refusal, Session cascade, accepted Knowledge revision survival after Session deletion, migration round trip, and every Proposal requirement against implementation.

## Workflow follow-up

- Implement EVD-01 first. Serialize shared Session commit, model registration, Alembic chain, migration utility, and integration test edits; domain-only schema/tests may proceed independently before the shared integration window.
- After implementation and user acceptance, Sync and Archive this Change only after EVD-01 is integrated and both Changes validate together.
