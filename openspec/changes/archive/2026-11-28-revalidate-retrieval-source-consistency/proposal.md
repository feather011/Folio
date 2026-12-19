# Proposal

## Why

The Retrieval V1 route currently holds a PostgreSQL `REPEATABLE READ` snapshot while it calls Ollama, then returns candidates assembled from that same snapshot. A Page edit, trash/delete, or ownership change committed while the provider is working can therefore be invisible to source validation, contrary to the archived Retrieval design and the main `knowledge-retrieval` requirement to revalidate before returning candidates.

## What Changes

- Move external query embedding outside database transactions.
- Re-resolve the authenticated Workspace/Page scope and index coverage in a fresh PostgreSQL snapshot before ranking and source resolution.
- Revalidate the completed response against a new consistent snapshot before it is returned; use a bounded retry when the source or authorization state changed, then fail safely with `409 scope_changed` if stability cannot be established.
- Add PostgreSQL concurrency tests for concurrent Page edit, trash, permanent delete, and authorization revocation during retrieval, plus bounded retry exhaustion.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `knowledge-retrieval`: make the already-specified source revalidation, snapshot, and bounded retry behavior explicit and testable.

## Impact

- Affects `backend/folio/retrieval_api.py` and PostgreSQL Retrieval API tests only; no schema migration, new dependency, Agent Tool Gateway, or Retrieval UI.
- Existing Knowledge Base write transactions, permission rules, candidate format, hybrid/fallback algorithms, and Page-level index lifecycle remain unchanged.
- The change does not resolve SQLite-to-PostgreSQL business migration, Supabase compatibility, production performance, or future multi-Profile upgrade.
- The unrelated intermittent PostgreSQL Job-claim test failure was not reproduced and is tracked as an open defect in `docs/defects/postgresql-index-job-claim-intermittent.md`; this change does not claim to fix it.
