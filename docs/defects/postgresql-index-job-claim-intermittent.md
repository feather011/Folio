# Defect: intermittent PostgreSQL IndexJob claim returned no lease

**Status:** Open — root cause not confirmed
**Severity:** P2 test reliability; no production data loss or permission failure has been demonstrated
**First observed:** 2026-11-28
**Affected test:** `backend/tests/test_retrieval_persistence.py::TestPostgresIndex::test_activation_rollback_and_exact_cleanup_preserve_other_profile`

## Symptom

One full PostgreSQL backend run reported that `IndexStore.claim()` returned `None` when the test expected to claim the queued Profile A rebuild job after completing work for Profile A and Profile B. The original failure run did not preserve the database state, server time, schema, or lock-wait evidence. The failure has not been reproduced since.

## Evidence so far

- The focused test passed 100 consecutive runs in the recorded diagnostic loop.
- A later full backend run against a fresh isolated PostgreSQL 18 database passed **203 tests**, including the affected test. Three opt-in Ollama tests were not part of that run and are unrelated to this symptom.
- PostgreSQL test fixtures create one randomized schema per test, migrate that schema, and drop it with `CASCADE` during teardown. Extension objects are installed in the disposable database's public schema. No cross-test business-row reuse has been found.
- The affected test now captures a diagnostic if the symptom recurs: queued Job profile/status/`not_before`/Workspace/Page/kind, PostgreSQL clock time, blocking PID information, and `search_path`.
- No assertion was weakened and no production claim behavior was changed.

## Reproduction and next action

Run the focused PostgreSQL test and the full backend suite with `FOLIO_TEST_POSTGRES_URL` pointing to a disposable PostgreSQL database that has `vector` and `pg_trgm` installed. If the focused test fails, retain its emitted state diagnostic and compare the due Job's `not_before` with `clock_timestamp()`, plus the recorded blockers and schema. If only the full suite reproduces it, keep the actual full-suite order and capture the same diagnostic before changing any fixture or ordering.

Until a failure is captured, do not attribute the symptom to database time, locking, data pollution, or execution order, and do not modify production claim semantics. This record is independent of the RET source-consistency repair; that repair does not claim to fix this test flake.
