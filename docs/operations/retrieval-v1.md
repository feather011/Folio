# Retrieval V1 operator notes

Retrieval V1 is available only when Folio runs against PostgreSQL with the
`vector` and `pg_trgm` extensions already provisioned. SQLite continues to
serve the existing Knowledge Base and literal search; it does not host the
Retrieval projection. Supabase PostgreSQL compatibility is not verified.

## Required runtime configuration

Set these values in the local service environment (never commit credentials):

- `FOLIO_DATABASE_URL`: the PostgreSQL **business database** URL. Knowledge
  writes and index intents share this database and transaction.
- `FOLIO_RETRIEVAL_MODEL_DIGEST`: immutable digest returned by the exact local
  Ollama model `qwen3-embedding:0.6b-q8_0`.
- `FOLIO_OLLAMA_URL`: optional local Ollama URL; defaults to
  `http://127.0.0.1:11434`. Only loopback HTTP endpoints are accepted.
- `FOLIO_RETRIEVAL_TOKENIZER_JSON`: path to the Qwen3 tokenizer JSON pinned by
  `retrieval_tokenizer.py`; its SHA-256 is verified before chunking.

The Ollama provider verifies model identity and vector dimensions before a
non-empty embedding call, sends `truncate: false`, and batches one Page at a
time. A model, tokenizer, or configuration mismatch fails indexing closed.

## Schema and backfill

Provision PostgreSQL extensions before applying the Folio migration. Run the
usual Alembic upgrade against the selected PostgreSQL business database only
after the SQLite-to-PostgreSQL business-data cutover has been separately
approved and verified:

```powershell
alembic -c backend/alembic.ini upgrade head
```

Retrieval projection backfill is a separate, restartable operation; it does not
copy business data and does not rewrite Page revisions. It records a current
index intent for each active Page. Re-running an unchanged page is idempotent.

```powershell
$env:FOLIO_DATABASE_URL = '<approved PostgreSQL business database URL>'
Set-Location backend
uv run --locked python -m folio.retrieval_backfill --batch-size 100
```

Use `--after-page-id` to continue from the reported keyset cursor, and rerun a
complete sweep after concurrent cutover writes to reconcile skipped pages.
Do not run backfill against the existing local SQLite database.

## Worker

Run the worker as a separate process using the same PostgreSQL business
database, immutable model digest and tokenizer path:

```powershell
Set-Location backend
uv run --locked python -m folio.retrieval_worker_main --worker-id folio-retrieval-1 --poll-seconds 1
```

The worker starts only on PostgreSQL, validates the model profile and pinned
tokenizer on startup, and uses database leases/fencing. It heartbeats while
Embedding runs, writes bounded chunk batches, and activates a generation only
after its complete manifest and all source ranges validate. Automatic retries
are finite. The separate authenticated API exposes current index-job state,
manual rebuild, and retry of a failed job. No worker process was left running
by the implementation tests.

## Retrieval endpoints

- `POST /api/workspaces/{workspace_id}/retrieval/search`
- `GET /api/workspaces/{workspace_id}/retrieval/index-jobs/{job_id}`
- `GET /api/workspaces/{workspace_id}/pages/{page_id}/retrieval/index-state`
- `POST /api/workspaces/{workspace_id}/pages/{page_id}/retrieval/rebuild`
- `POST /api/workspaces/{workspace_id}/retrieval/index-jobs/{job_id}/retry`

Search scopes are resolved server-side from trusted owner identity, active
Workspace Pages, optional Page ID narrowing, and optional Workspace Tag. An
empty explicit scope returns no candidates. A partially indexed authorized
scope uses the existing literal search for the entire request; it never mixes
ranking modes or returns an old Revision. Results are candidate evidence, not
an answer-sufficiency decision.

## Validation boundary

Local isolated PostgreSQL and Ollama integration tests exercise actual model
calls and vector retrieval. They do not constitute production-load validation,
Supabase validation, or authorization for a real-data cutover. Keep Retrieval
disabled until the migration/cutover runbook is approved and rehearsed for the
target deployment.
