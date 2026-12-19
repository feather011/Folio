# Tasks

## 1. Revision and Context persistence foundation

- [x] 1.1 Extend the Knowledge revision schema with a stable UUID `revision_id` while preserving `(page_id, revision_number)`, backfill existing SQLite/PostgreSQL rows, and verify upgrade, uniqueness, rollback safety, exact-ID reads, and that permanent Page deletion remains unblocked by opaque snapshot references in isolated dialect tests.
- [x] 1.2 Add framework-independent Context domain contracts for Focus selectors, per-mode Scope policies, immutable persisted/run snapshots, freshness reports, transient sources, and `ContextOverrides`; verify serialization, immutability, explicit-empty behavior, external-source exclusion, and that the domain has no Pydantic AI/Harness imports.
- [x] 1.3 Add Context, Focus selector, search policy/custom selector, snapshot, and snapshot membership persistence with Workspace-scoped foreign keys, uniqueness constraints and Alembic migration; verify SQLite and PostgreSQL migration tests, cross-Workspace rejection, and that no KB Page/Revision FK can block or mutate immutable manifests on permanent deletion.
- [x] 1.4 Add Context repository and authenticated Context CRUD/configuration service APIs using the existing owner dependency; verify invalid token, owner isolation, Workspace isolation, optimistic `config_version`, config read/write round trips, and explicit rejection of persistent upload/URL sources in CTX-01.

## 2. Focus and Scope resolution

- [x] 2.1 Add the transaction-aware `KnowledgeSourceAccess` operation to resolve active Page/Folder selectors in one Workspace and capture stable current Revision IDs; verify Folder-to-descendant expansion, nested Page descendants, trashed nodes, invalid kinds, and cross-owner denial.
- [x] 2.2 Implement independent Focus and per-mode Scope resolution with stable Page-ID deduplication, exact Page selectors, Folder expansion, and explicit empty sets; verify Page override over Folder mode, same-mode overlapping Folders, conflicting inherited modes rejected, duplicate explicit modes rejected, and no Scope broadening.
- [x] 2.3 Persist mode defaults and policy behavior (Research/Curator: Workspace + keyword/semantic; Editing: Workspace + keyword only), and verify custom, Focus-only, disabled, and independently toggled keyword/semantic policies without registering or changing Agent tools.

## 3. Immutable snapshot creation and explicit refresh

- [x] 3.1 Implement `SnapshotBuilder` in a shared Unit of Work that captures Context config version, unique opaque Page/Revision UUID mappings, Focus injection modes, and per-mode Scope membership; verify no formal body JSON is copied, KB deletion does not rewrite/block the manifest, and incomplete builds are never published.
- [x] 3.2 Add stable manifest fingerprints and identical-snapshot reuse; verify repeated refreshes with identical config/membership do not duplicate Page/Revision mappings, while a Page Revision or Folder membership change creates a distinct immutable manifest.
- [x] 3.3 Implement atomic publication with expected `config_version` CAS plus the RET-01 Workspace concurrency barrier: PostgreSQL `REPEATABLE READ` with Workspace shared lock then Context lock; SQLite `BEGIN IMMEDIATE` before reads. Verify real SQLite/PostgreSQL races for Page save, Folder move, Page create and permanent delete, bounded retry, coherent before/after manifests, and that CAS alone cannot publish mixed KB state.
- [x] 3.4 Implement `ChangeDetector` for config changes, Page Revision changes, Folder membership, trash/deletion, unavailable sources, and authorization changes using the same dialect-specific consistent Workspace view; verify read-only categorized results never mark a mixed state fresh.
- [x] 3.5 Implement explicit refresh preview/confirmation and unavailable-source handling; verify preview separately lists Context config, Focus, and per-mode Scope changes; confirm re-resolves, stale preview requires renewed review, and missing/trashed/unauthorized selectors block publication without silent removal.

## 4. Run snapshot, source reads, and safe boundaries

- [x] 4.1 Adapt the durable Context Snapshot manifest into a self-contained in-memory `FrozenRunSnapshot` at run preparation; carry Focus modes, per-mode allowlists, and actual transient text only in that run value, then verify manifest reuse and terminal transient cleanup without adding Session/Run persistence or changing the Agent execution engine.
- [x] 4.2 Implement single and batch `SourceAccess` exact frozen-Revision reads with fresh owner/Workspace/Page lifecycle authorization in one consistent transaction; verify all-or-nothing batches and that newer Revisions are never substituted and trash, permanent deletion, lost authorization, or missing Revision returns no body.
- [x] 4.3 Add the future Retrieval boundary adapter contract that compares every effective Page allowlist Revision UUID to the current active authorized Revision before calling RET-01; verify any mismatch fails the whole retrieval request with no candidates and no historical-index request.
- [x] 4.4 Implement run-scoped transient sources for current editor content, selection, and pasted text, including stable source IDs and terminal cleanup; verify text never enters Context tables, shared manifests, revisions, logs, or Retrieval indexing.
- [x] 4.5 Implement full/on-demand Focus assembly and server-supplied `ContextBudget` refusal before run start; verify trusted model limit/token-estimator provenance, refusal when unavailable, complete content when it fits, oversized-content error without partial truncation, and on-demand omission with clear notice that Agent-initiated reads require the later Tool Gateway.
- [x] 4.6 Implement the framework-independent `ContextOverrides` resolver contract for add/exclude and per-run policy overrides without Session persistence; verify invalid cross-Workspace overrides fail closed and applying overlays never changes shared Context or snapshot records.

## 5. Context Workspace UI

- [x] 5.1 Add Context list/create/edit and goal/instructions persistence to the existing Workspace shell; verify switching Context preserves the center Page and IndexedDB draft and does not affect existing Knowledge Base navigation.
- [x] 5.2 Add distinct Focus and Scope panels with Page/Folder selection, injection mode, per-mode Scope, keyword and semantic switches; verify defaults, Page-over-Folder mode inheritance, conflicting-folder refusal, selector overlap display, empty Scope, and accessibility labels in Vitest and Playwright.
- [x] 5.3 Add stale-source indicator, categorized Focus/Scope/config refresh preview, confirm/cancel, and unavailable-source recovery; verify cancellation leaves the current snapshot untouched, changed preview requires renewed confirmation, and the UI never implies stale snapshots bypass authorization.
- [x] 5.4 Add current-editor, selection, and pasted-text transient input interactions; verify source type/identity in the in-memory run contract, temporary-only labels, cleanup after terminal state, and no shared Context mutation or persistent external-source affordance.
- [x] 5.5 Add full-content budget error and on-demand labels; verify oversized/full budget-unavailable injection is not silently truncated and the interface states that on-demand reads are unavailable until Tool Gateway is implemented.

## 6. Integrated verification and specification conformance

- [x] 6.1 Add Pytest and Vitest coverage mapped to every Context and Agent Foundation delta scenario, including Page deletion with retained opaque snapshot IDs, injection conflict, batch-read all-or-nothing, auth revocation, stale refresh, current-only Retrieval mismatch, external-source exclusion, and transient cleanup; verify SQLite/PostgreSQL/contract-only evidence is distinguished.
- [x] 6.2 Run isolated PostgreSQL integration tests and SQLite regression tests for migrations, concurrent Context/KB changes during snapshot create/refresh/freshness, stable Revision identity, FK deletion behavior, authorization and snapshot reuse; verify no real user database is used.
- [x] 6.3 Run Playwright for create/configure Context, independent Focus/Scope, folder expansion, stale detection and refresh, editor/draft preservation, empty/disabled Scope, transient input, and failure states; record browser evidence and any unverified model-budget path.
- [x] 6.4 Run backend/frontend full regression, TypeScript, Vite production build, and `openspec validate --all --strict`; compare every delta requirement/scenario against code and test evidence before user acceptance.

## Workflow follow-up

- Do not implement Session persistence, Evidence, Proposal, Tool Gateway, or Research/Editing/Curator Agent execution in CTX-01.
- Do not Sync or Archive before user acceptance; preserve remaining external-source formats, Context deletion/retention semantics, production model budget, and Supabase compatibility as explicit follow-up decisions/verification.
