# Design

## Context

See `proposal.md` for the observed stale-snapshot gap. The current Retrieval implementation creates one `REPEATABLE READ` Session around scope resolution, ranking, source lookup, and the synchronous Ollama query-embedding call. The archived RET-01 design requires the provider call to finish before a fresh short response snapshot is opened.

## Goals / Non-Goals

**Goals:**
- Make the response snapshot fresh after any external embedding call.
- Revalidate trusted Workspace ownership, selected active Pages, current coverage, ranking inputs, revision sources, and display metadata as one snapshot.
- Keep knowledge writes, Worker behavior, and the Retrieval request/response contract otherwise unchanged.
- Ensure bounded behavior when a concurrent update prevents a stable snapshot.

**Non-Goals:**
- Do not add Retrieval API features, new tables, migration, UI, Tool Gateway, or Agent search toggles.
- Do not expose historical vector generations or relax current-only Retrieval.
- Do not alter the archived RET-01 specification; this Change makes its already-specified response consistency executable.

## Decisions

1. **Separate preflight, provider, and response phases.** A short preflight snapshot validates the request and determines whether the query vector is needed. Close that Session before calling Ollama. Empty scopes short-circuit without a provider request. If preflight indicates incomplete coverage, the final response path can skip embedding and use literal fallback.

2. **Use one fresh final response snapshot.** After provider work, open a new PostgreSQL `REPEATABLE READ` transaction. Re-resolve owner, Workspace, Page whitelist, tag intersection, current active status, and latest-index coverage. Run ranking, source range/hash resolution, and live title/path lookup only in this snapshot. If any authorized active Page is not ready, discard the query vector and return whole-request literal fallback from the same snapshot.

3. **Protect the final snapshot from Folio writes.** Before reading the response scope, acquire a shared lock on the Workspace row and shared locks on selected active Page rows. Existing Knowledge Base mutations take the Workspace write lock first; this keeps ownership, selected Page lifecycle, revision, title, and membership stable while response data is assembled. Future authorization relations must be included in the same lock/revalidation contract. No lock is held during Ollama or other external I/O.

4. **Bound conflict retries.** If a concurrent transaction changes a locked row after the `REPEATABLE READ` snapshot starts, PostgreSQL may raise `SerializationFailure`. Retry final-snapshot assembly once with a new Session and the already-computed query vector. If stability still cannot be established, return `409 scope_changed` with no candidate. A revoked Workspace/Page continues to use the existing non-disclosing unavailable-resource response rather than being retried into an authorization leak.

5. **Keep the final response linearizable.** The final transaction is the response's authorization/source linearization point; its shared locks prevent relevant Folio writes until the response snapshot has been fully assembled and committed. Any preflight data is advisory only and is never used to populate candidates.

## Risks / Trade-offs

- [Workspace shared locking briefly delays same-Workspace writes] → Acquire it only after provider calls, keep the final DB transaction short, and measure with PostgreSQL tests; never hold it while embedding.
- [A provider result may become unnecessary after preflight] → Recompute scope and coverage in the final snapshot; discard the vector and return literal fallback or an unavailable-resource error.
- [Repeated concurrent writes can prevent a response] → One retry bounds load and latency; fail closed with `409 scope_changed`.

## Migration Plan

No schema or data migration. Existing deployment can roll back the code change without changing stored data. No production database or service is modified as part of this Change.
