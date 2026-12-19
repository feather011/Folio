# Retrieval V1 implementation validation

This report records local validation for the RET-01 Apply change. All PostgreSQL writes were limited to disposable schemas in the isolated `folio_ret01_work` database; no real business database was migrated or changed.

## Environment evidence

- PostgreSQL 18.7 with `vector` 0.8.7 and `pg_trgm` 1.6.
- Ollama 0.40.16 with `qwen3-embedding:0.6b-q8_0`; configured digest was checked against the installed model manifest.
- Qwen tokenizer JSON was fetched from a pinned upstream revision into the ignored `.local/ret-01-batch2/` directory and its SHA-256 verified at load.
- Real Ollama probe returned 1024-dimensional vectors, reported a 32768-token context, accepted `num_ctx=1024`, and rejected a non-truncated over-limit input.
- The isolated PostgreSQL probe verified the extensions, vector dimensions, cosine operator and trigram operator.

## Test evidence

| Check | Result |
| --- | --- |
| Full Pytest (`backend/tests`) | **187 passed**; isolated SQLite and PostgreSQL, actual local Ollama tests enabled |
| Real PostgreSQL/Ollama lifecycle flow | Passed; create → index → hybrid search → whole-request literal fallback → reindex → trash/restore → permanent cleanup |
| Real PostgreSQL worker lease heartbeat | Passed; 600 ms Embedding call completed under a 150 ms lease with active heartbeats |
| Retrieval chunker/source tests | Passed; pinned tokenizer, 300–500 target, 700 hard limit, heading boundaries, long code/table cell, duplicate Block IDs, Unicode ranges |
| Vitest | **39 passed** |
| Playwright Chromium | **27 passed** across demo, workspace and KB acceptance projects |
| TypeScript + Vite production build | Passed; bundle advisory remains (main JS ~1.998 MB before gzip) |
| OpenSpec strict validation | **5 passed, 0 failed** (`openspec validate --all --strict`) |
| `git diff --check` and Python compileall | Passed; Git emitted line-ending normalization warnings only |

The real retrieval end-to-end test indexes a Page with the installed Ollama model, queries the PostgreSQL projection, verifies adjacent source mapping and single-character Chinese retrieval, edits the Page and observes whole-request literal fallback, then reindexes, trashes/restores and permanently deletes it.

## Remaining verification limits

- Supabase managed PostgreSQL behavior and migration permissions are not verified.
- Production workload, larger Page counts, throughput, p95 latency and resource saturation are not verified.
- The business-data SQLite to PostgreSQL migration and Retrieval backfill have only been exercised with synthetic isolated fixtures. No real-data cutover was performed.
- Retrieval currently has no frontend interface; existing Knowledge Base search remains separate and unchanged.
