# Proposal

## Why

Recoverable execution failures currently discard useful progress or terminate a Run, while disconnecting the subscriber cancels active execution. Resource and failure semantics need an explicit end-to-end contract without weakening existing authorization, provenance or atomicity.

## What Changes

- Introduce bounded, classified recovery with one accounting boundary across retries.
- Support exact, bounded large-document reads and evidence eligibility only for delivered spans.
- Configure finite runtime resources with provider-compatible limits and a 35-minute default deadline.
- Decouple local Run execution from subscriptions; allow safe reconnection and explicit cancellation.
- Preserve independently validated candidates only with an explicit partial outcome and existing review protections.
- Provide redacted diagnostics and exercise deterministic failures through real domain boundaries.

## Capabilities

### New Capabilities

- `agent-execution-resilience`: bounded recovery, accounting and reconnectable local execution.

### Modified Capabilities

- `agent-runtime`: change disconnection, resource and execution recovery semantics.
- `session-domain`: define partial candidate outcome without weakening successful Turn atomicity.

## Impact

Runtime, API and local lifecycle, database migration and offline migration, SourceLedger and Gateway, frontend status, tests and documentation. No new agent loop or distributed queue. No provider/model requests or historical AQ rescoring are authorized.
