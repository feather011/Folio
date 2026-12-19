# Tasks

## 1. Persistence and data migration

- [x] 1.1 Add Workspace-owned Session Goal/Instructions and the immutable context-independent RunInputSnapshot model, constraints, indexes, and Alembic expansion migration; verify SQLite and real isolated PostgreSQL schema/migration tests.
- [x] 1.2 Extend the SQLite-to-PostgreSQL offline migrator to copy published Context Goal/Instructions into bound Sessions and convert each historical Run's Context snapshot, Session overrides, frozen sources, mode, and search policy into its own historical RunInputSnapshot; verify fingerprints, ownership, exact Revision IDs, transcripts, and repeat-run safety on both database dialects.
- [x] 1.3 Add migration preflight that rejects active Runs and incomplete/ambiguous historical basis without mutating the source; verify active-Run refusal, failure rollback, and retry from a clean isolated fixture.

## 2. Workspace-owned Sessions and Run input

- [x] 2.1 Move Session application/API operations to Workspace ownership and persist versioned Goal/Instructions; verify create/list/rename/delete, owner isolation, configuration CAS, and empty defaults with Pytest.
- [x] 2.2 Implement Run input resolution for no-mention Workspace scope and explicit Page/Folder `@` selectors, resolving nested descendants and exact Revisions under the existing Workspace consistency boundary; verify deduplication, invalid/foreign/trash rejection, and concurrent Knowledge changes with SQLite and PostgreSQL tests.
- [x] 2.3 Create one immutable RunInputSnapshot at admission and reference it from Run and successful Turn; verify Session setting changes cannot alter admitted Runs, repeated submission remains idempotent, and failure rolls back Run/snapshot writes together.
- [x] 2.4 Adapt Runtime, Tool Gateway, history replay, and source revalidation to the context-independent snapshot; verify mode capability defaults, no implicit widening, exact source access, Retrieval stale-Revision fail-closed behavior, Run fencing, and atomic successful-Turn regressions.
- [x] 2.5 Remove Context-nested Session/Run APIs, Context services and active Context/Session selector persistence only after migration parity; verify old endpoints fail non-disclosively, Context tables are absent after contract migration, and no Alembic multiple head is introduced.

## 3. Unified workspace and Agent UI

- [x] 3.1 Integrate navigation, Page document, and a collapsible Agent panel in the Workspace shell using the existing Session, assistant-ui, Research, Citation, and Proposal components; verify Session/mode switching leaves the selected Page and draft mounted with Vitest.
- [x] 3.2 Add a stable-ID Page/Folder mention picker to the Agent composer and send selectors only with the current Run; verify keyboard/pointer selection, removal, duplicate names, empty/default scope, and loading/error states with Vitest.
- [x] 3.3 Add read-only-by-default Page display with explicit edit mode on the same mounted editor; verify edit switching preserves IndexedDB draft, conflict state, save, revision history, and navigation protection with Vitest.

## 4. End-to-end verification and handoff

- [x] 4.1 Add Playwright coverage for Workspace Session creation/reload, migrated Session history, per-Session Goal/Instructions, no-mention and `@`-restricted runs, folder expansion, Agent-panel collapse, and read/edit draft preservation against the real local API and isolated databases.
- [x] 4.2 Run backend, frontend, migration, PostgreSQL, Playwright, TypeScript, Vite build, and `openspec validate --all --strict`; resolve in-scope failures and attach an implementation-to-spec traceability report with any environment-only skips explicitly identified.
