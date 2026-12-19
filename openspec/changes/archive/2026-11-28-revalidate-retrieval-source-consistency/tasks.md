# Tasks

## 1. Revalidate Retrieval responses against a fresh snapshot

- [x] 1.1 Add real-PostgreSQL concurrency tests for Page edit, trash, permanent delete, and Workspace ownership/authorization change while provider embedding is blocked; assert no stale or unauthorized candidate is returned.
- [x] 1.2 Move provider embedding outside database transactions; resolve authorization and coverage again in a fresh final snapshot, protect the response scope with shared locks, and apply whole-request fallback when current coverage is incomplete.
- [x] 1.3 Add tests for concurrent change during final assembly, bounded snapshot retry, exhausted retries returning `409 scope_changed`, empty scope provider short-circuit, and existing 401/404/501/503 behavior.
- [x] 1.4 Run Retrieval PostgreSQL integration tests and backend regression, record real Ollama integration results and remaining skip reasons, verify no Retrieval schema/migration change, and run strict OpenSpec validation plus implementation-to-spec review.

## Independent defect follow-up

The intermittent `IndexStore.claim()` test failure was not reproduced and has no confirmed cause. It is tracked separately in [`docs/defects/postgresql-index-job-claim-intermittent.md`](../../../docs/defects/postgresql-index-job-claim-intermittent.md), not represented as fixed by this Change.
