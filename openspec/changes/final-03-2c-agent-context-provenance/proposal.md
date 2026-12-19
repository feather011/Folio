# Proposal

## Why

Real FINAL-03.2B runs failed when tool results grew beyond the complete-request budget and when a Proposal did not declare all model-visible sources. The system needs bounded model context and server-bound provenance while preserving authorization and exact source identities.

## What Changes

- Bound replaceable tool-result material before model requests while preserving native tool-call/result pairing, the current user request, source ledger and 24,000-token hard budget.
- Classify model-visible formal source entries and automatically bind their verified Page/Revision identities to Proposal candidates, including metadata dependencies.
- Revalidate the full dependency set at successful Turn commit; reject safely if new dependencies appear after the candidate was formed.
- Measure representative tasks and compare against frozen baseline without changing evaluation data.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `agent-runtime`: Bounded tool-result context and server-owned Proposal provenance binding.

## Impact

Agent request preparation, tool results, source ledger, Proposal candidate creation and tests. Existing authorization, Citation, transaction and database contracts remain in force; no schema migration is planned.
