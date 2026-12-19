# Folio V2 Workspace Simplification — Traceability

Date: 2026-12-04

This report maps the approved `folio-v2-workspace-simplification` Change to the implementation and verification performed in this worktree. It records only tests actually executed here.

## Requirement and evidence map

| Requirement area | Implementation evidence | Verification evidence | Result |
|---|---|---|---|
| Context-free Workspace Sessions | `backend/folio/session_api.py`, `session_service.py`, `session_models.py`; Workspace-scoped routes are mounted in `backend/folio/main.py`. | `backend/tests/test_session_api.py`, `backend/tests/test_workspace_run_scope.py`; `frontend/tests/folio-v2.spec.ts` creates and switches Sessions, reloads, and reads migrated transcript history through the running API. | Pass |
| Context cutover and legacy history | `backend/migrations/versions/0017_workspace_context_contract.py` materializes immutable per-Run inputs before dropping Context and selector tables. `backend/folio/sqlite_to_postgres.py` targets the verified 0016 staging schema; its FK validation accounts for historical Context FKs still present at 0016. | `backend/tests/test_workspace_run_input_migration.py` checks preserved Run/Turn/message history and absent Context/selector tables; `backend/tests/test_sqlite_to_postgres.py` exercises 0008/0009/0010/0012 sources, parity, retries, and target constraints; `uv run --locked alembic heads` reports one head, `0017`. | Pass |
| Session Goal/Instructions and frozen Run basis | `backend/folio/session_service.py`, `run_service.py`, `session_models.py`; Run input snapshots hold Session configuration, capabilities, selectors, and exact Page/Revision references. | `backend/tests/test_workspace_run_scope.py`; Playwright verifies Goal/Instructions persistence after reload. | Pass |
| Default Workspace scope and explicit `@` scope | `backend/folio/session_service.py` resolves no-mention scope from active Workspace Pages and Page/Folder mentions to a deduplicated descendant set; `run_tool_gateway.py` enforces the frozen set and current source access. | `backend/tests/test_workspace_run_scope.py`, `test_agent_tool_gateway.py`; Playwright submits a Workspace-wide Run and a Folder-restricted Run and asserts the actual request payload and committed history. | Pass |
| Unified navigation and Agent panel | `frontend/src/knowledge-workspace.tsx`, `session-panel.tsx`, `workspace-api.ts`. | `frontend/tests/folio-v2.spec.ts` verifies Agent collapse/reopen without losing the selected Page, Session, or draft. | Pass |
| Read-by-default and explicit editing | `frontend/src/page-editor.tsx` keeps the Page mounted while changing read/edit mode and delegates draft persistence to existing editor state. | Playwright edits a Page, waits for local draft persistence, exits and re-enters edit mode, then verifies the text remains. | Pass |
| Removed Context product routes/UI | `backend/folio/main.py` mounts Workspace Session and Runtime routers in workspace mode; the Context router is not mounted. The V2 shell has no Context selector. | `backend/tests/test_session_api.py::test_context_nested_apis_are_not_mounted_for_an_authenticated_workspace`; `test_workspace_run_input_migration.py` checks dropped Context tables; Playwright asserts the Context Workspace label is absent. | Pass |

Legacy Context ORM/service modules remain in the source tree to support historical schema fixtures and migration inspection; they are not mounted as current Workspace API routes. Active V2 Session/Run data and selectors use the context-independent Run input contract.

## Executed verification

| Command / suite | Actual result |
|---|---|
| `uv run --locked pytest -q --tb=short -rs` with `FOLIO_TEST_POSTGRES_URL` pointing to the isolated `folio_test` database on PostgreSQL 18.7 | **443 passed, 30 skipped, 0 failed** in 239.37s. SQLite and PostgreSQL parameterized cases ran. PostgreSQL has `vector` and `pg_trgm`; tests use isolated schemas. The Research fixture supplies a fixed test-only Retrieval profile digest; it does not claim a live Embedding check. |
| Research, Proposal, and concurrency subset: `uv run --locked pytest tests/test_research_runtime.py tests/test_research_save.py tests/test_proposal_domain.py -q --tb=short` with isolated PostgreSQL enabled | **29 passed, 2 skipped**. This caught and verified the missing test-only Retrieval profile configuration for PostgreSQL Research runs. |
| Full browser regression: `npx playwright test --reporter=line` | **38 passed** in Chromium. Workspace and Research use their configured isolated SQLite databases and deterministic Pydantic AI TestModel. API requests are real; no Mock API is used. |
| `npm test -- --run` | **18 files, 59 tests passed**. |
| `npm run build` | TypeScript check and Vite production build passed. Existing warning: main JavaScript chunk is 2.03 MB minified (613.19 kB gzip), above the 500 kB advisory threshold. |
| `openspec validate --all --strict` | **12 passed, 0 failed** after updating the final task checkboxes and traceability report. |
| `uv run --locked alembic heads` | One head: `0017`. |

The 30 skipped tests are explicit opt-in or platform-specific cases: the pinned Qwen tokenizer fixture was not configured, live Ollama and Retrieval Worker tests are opt-in, and some parametrized cases require a different database dialect. The main regression suite exercised real PostgreSQL transactions, migrations, constraints, and row-lock paths. A live Ollama embedding call was not part of this V2 validation.

During full Playwright editing interactions, React emitted a repeated `flushSync was called from inside a lifecycle method` console warning. It did not fail browser assertions, but this warning was not root-caused in this closeout and remains a frontend dependency/integration item to investigate. The Vite production build also retains its existing large-main-chunk advisory noted above.

## Browser evidence and scope

The final V2 Playwright run passed against the actual local FastAPI Workspace service with isolated SQLite data. It verifies migrated Session history, Workspace Session creation/switching, Session settings persistence, default and Folder-mention Run scope, Agent-panel collapse, read/edit transition, draft preservation, Research and Proposal UI regressions, plus existing Knowledge flows. The Playwright command output is the run evidence; no screenshot was produced because the test passed and screenshots are captured only on failure.

Only the V2-relevant Playwright project was run. Historical projects testing the retired Context Workspace product surface are outside this Change's V2 acceptance scope.
