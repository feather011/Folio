# Design

## Context

RES-01 records the existing event-driven Core adapter, in-memory candidates, budget preflight, database fence and stream-disconnect cancellation. These contracts are shared by three modes and old history; no Agent loop replacement is permitted.

## Goals / Non-Goals

Recover provably safe transient failures without resetting resources, keep permitted evidence and independently verified candidates, and detach subscribers from process-owned execution. Do not provide distributed execution, arbitrary process-crash checkpoints, autonomous Knowledge writes, or claim model factual correctness.

## Decisions

- Classify errors by operation and outcome certainty. Retry only confirmed safe provider outcomes with a shared budget; unknown delivery/charge or authorization, CAS, lease and cancellation errors fail closed. Disable nested SDK retries when Runtime owns retry.
- Keep a Run-scoped ledger of requests, tool calls, elapsed time, usage and recovery counts. Validate resource configuration against the provider's known context capability, retain full-request preflight and output reserve. Normal/deep configuration defaults to 65536 total, 56 requests, 80 tools, 35 minutes only where provider compatibility is verified. The user confirmed a configurable default cost ceiling of USD 1 per Run. Token Plan accounting must distinguish conservative reservations from provider charges and refuse execution when a cost bound cannot be justified.
- Execute once inside the API process; subscriptions read a bounded in-memory event stream and persisted terminal state. Disconnect detaches, explicit cancel invokes the existing fence-aware cancellation. On process loss use lease recovery, never revive the old executor.
- Preserve only complete tool-call pairs, confirmed source identities and permitted transient-history rules. Page segments use exact source coordinates and are citable only if actually delivered.
- Page continuation offsets count Unicode code points over the frozen Revision's text slots in document order, not bytes or UTF-16 units. Each returned Evidence span retains its own Block path, text path, code-point endpoints and hash; the server reauthorizes and rereads the same frozen Revision for every segment.
- A partial candidate requires its own explicit, atomic, authorized persistence contract. An in-memory candidate or model success assertion alone is not proof; never change Knowledge without owner confirmation.

## Risks / Trade-offs

- In-memory event buffers cannot replay arbitrary data across process restarts; expose database state and durable history after restart, never claim checkpoint resume.
- Unknown provider responses may already be billed; stop instead of retrying blindly.
- Longer execution increases concurrent source changes; recheck current authorization and frozen Revision at each existing boundary and at commit.

## Migration Plan

Any durable partial outcome, budget snapshot or Run-state changes need a single Alembic head, SQLite/PostgreSQL and offline-migration compatibility; preserve historical rows and never change active Run ownership. Rollout requires isolated migration and concurrency tests before adoption.
