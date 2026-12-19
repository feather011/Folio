# Tasks

## 0. Confirmed contracts

- [x] 0.1 Encode the confirmed Context deletion block, permanent Session deletion, explicit source Revision freeze, and selective History Persistence Policy in domain/API contracts; verify no implementation path defaults to cascade, hidden transient persistence, implicit recapture, or wholesale model-history retention.

## 1. Session domain and persistence

- [x] 1.1 Add framework-independent Session, overlay, source provenance, retention, Turn, and immutable run-input values; verify no SQLAlchemy/Pydantic AI imports and validation rejects unsupported modes, malformed source maps, unknown retention as persistable, and duplicate Page mappings with different Revisions.
- [x] 1.2 Add Session, selector/frozen Page, search override, custom Scope/frozen Page, Turn, Turn source delta, business message/source, and optional model-history persistence models; verify owner/Workspace/Context constraints, Context delete restriction, opaque Knowledge identities, one-to-one/unique/order constraints, and Session-only child cascades in SQLite and PostgreSQL.
- [x] 1.3 Add Alembic `0010_session_domain` with portable constraints and indexes; verify SQLite/PostgreSQL upgrade, downgrade safety, FK `RESTRICT`, and Session deletion leaving Context/Knowledge untouched.
- [x] 1.4 Extend SQLite→PostgreSQL offline transfer for 0009/0010 and all Session tables in dependency order; verify synthetic 0009→0010 transfer of snapshots, frozen sources, turn basis, omissions and native-history states, digests, empty source, target conflicts, retry verification, and injected rollback.

## 2. Authenticated Session service and overrides

- [x] 2.1 Implement trusted-owner Session create/list/get/rename/permanent-delete with immutable Context binding; verify foreign owner/Workspace/Context denial, confirmation boundary, and Context/Knowledge/other Session isolation.
- [x] 2.2 Implement the reusable Context-deletion guard and atomic Session-creation protection without adding a Context deletion endpoint/UI: PostgreSQL follows Workspace → Context → Session lock order with real concurrent connections; SQLite uses `BEGIN IMMEDIATE` with bounded busy failure. Verify both logical-status and physical-delete primitives are rejected while Sessions exist, neither race leaves a Session bound to a deleted Context, and no cascade occurs.
- [x] 2.3 Implement durable Session Page/Folder Focus additions/exclusions and per-mode search overrides; on explicit selector add/update freeze active descendant membership and exact Page Revisions under the Knowledge consistency boundary. Verify no automatic recapture on Page edit, Folder move/new child, Context refresh, or unrelated flag change.
- [x] 2.4 Implement deterministic effective-source resolution over CTX-01 `ContextOverrides`: Session addition Revision overrides the Context Revision; exclusions win; identical Page/Revision refs dedupe; multiple selector Revisions for one Page reject atomically; verify explicit update recaptures only that selector and preserves Context snapshot data.
- [x] 2.5 Implement custom Session Scope Page/Folder selectors with frozen member/Revision sets, explicit-empty semantics, mode-specific search policy, and RET-01 current-index boundary; verify stale indexed Revision is not accepted for a different frozen Revision and no historical Retrieval generation is assumed.
- [x] 2.6 Implement immutable Run-input preparation contract with Context Snapshot ID/fingerprint, config versions, overlay deltas, effective search policy, mode and allowlisted capabilities; verify changes after preparation do not mutate that input and no model call or Context refresh occurs.
- [x] 2.7 Add FastAPI routes and non-disclosing errors using trusted auth; verify request IDs cannot set owner/capability implementation, all selectors are re-authorized, and ownership checks precede idempotent result disclosure.

## 3. Linear successful history and native message adapter

- [x] 3.1 Implement a narrow adapter for locked Pydantic AI Core 2.77.0 with explicit serializer/package versions and digest; verify deterministic TestModel round trips for ordered text, complete tool-call/return groups, retries/errors, and unsupported-version rejection.
- [x] 3.2 Implement History Persistence Policy value validation and filtering contract: transient editor/selection/paste text and derived content never persists through messages, tool results, logs, digests or native history; formal source bodies are not duplicated; sensitive and unknown-provenance results default to omission. Verify whole affected content and/or whole model-history bundle is omitted conservatively, with no partial tool protocol.
- [x] 3.3 Implement atomic successful Turn commit for business retention records, source references, optional complete native history/explicit omitted state, frozen basis metadata, sequences, activity and eligible title; verify injected write failure rolls back every row and field and no DB transaction is held over model/tool execution.
- [x] 3.4 Implement authorization-first Run-ID idempotency and history-version CAS; verify same ID/same digest returns prior Turn before stale version check, different digest conflicts, foreign owner cannot probe Run ID, new stale commits write nothing, and competing successful commits serialize per Session.
- [x] 3.5 Implement source-aware transcript reads and model-history availability states; verify source-bound display rechecks current authorization and availability, unavailable sources are withheld without substitution, omitted/corrupt/incompatible native history does not block business transcript, and no history read expands Knowledge Scope.
- [x] 3.6 Implement first-successful eligible user-message auto-title, rename precedence and successful-activity ordering; verify failed/cancelled or retention-omitted content never enters title/activity text.
- [x] 3.7 Define the future Run Manager active-Run admission interface without implementing it; verify Session Domain exposes immutable preparation/commit contracts only and does not claim to prevent multiple active Runs.

## 4. Session management UI

- [x] 4.1 Add the minimal Session panel for the selected Context; verify create/select/list ordering, empty state, fixed Context binding, and center Page/IndexedDB draft preservation.
- [x] 4.2 Add rename, permanent-delete confirmation, mode switching and persistent source/search overrides; verify refresh persistence, deletion of Session-owned records only, and changes affect later inputs without altering shared Context.
- [x] 4.3 Render the safe linear business transcript with explicit omitted/unavailable states and model-history availability; verify no sensitive/transient content is displayed, no fake model output or Run controls appear, and incompatible native history does not break transcript UI.

## 5. Integrated verification and conformance

- [x] 5.1 Add Pytest for owner/Workspace isolation, Context binding/deletion race, explicit Revision freeze, override precedence/exclusion/dedup/conflict, transient exclusion, selective history states, source revocation, linear order, atomic commit, idempotency-before-CAS, Session delete isolation and SQLite/PostgreSQL migration; distinguish real DB from contract tests.
- [x] 5.2 Add Vitest for retention-state presentation, Session list/mode/override state, conflict handling, permanent-delete confirmation/cancel, and empty/history/unavailable/error states.
- [x] 5.3 Add Playwright for Context-bound Session create/switch/refresh, rename, confirmed delete, activity ordering, mode/override persistence, safe history/omission rendering, and center-editor draft preservation; verify there is no Run execution UI.
- [x] 5.4 Run relevant backend/frontend regression, isolated PostgreSQL and SQLite suites, locked Core deterministic adapter tests, TypeScript, Vite build, `openspec validate --all --strict`, and requirement-to-code/test review; verify no Run Manager, Tool Gateway, Evidence, Proposal, history compression, or historical Retrieval index was implemented.

## Workflow follow-up

- Apply only after this revised proposal is approved. After implementation and user acceptance, Sync and Archive through the project OpenSpec workflow.
