# Proposal

## Why

Folio's existing Agent is a single-note demo built on the OpenAI Agents SDK, while the approved product architecture requires a long-lived, permission-aware Agent foundation that can support later Context, Session, Evidence, Proposal, Run, and specialized Agent modules. The repository currently has no durable Agent domain boundary; establishing the smallest shared runtime and service contracts now prevents later features from depending directly on framework internals or bypassing Folio authorization.

## What Changes

- Establish a Python modular-monolith Agent Foundation using the approved direct dependencies `pydantic-ai==2.77.0` and `pydantic-ai-harness==0.77.0`; do not fork or copy framework source.
- Define Folio-owned runtime, request identity, scoped dependency, event-stream, error, and mode-selection contracts. Pydantic AI owns model/tool execution primitives; Harness capabilities are opt-in integrations, not Folio's source of truth or authorization system.
- Treat typed `RunContext` and restricted dependency objects as code-organization aids, not security sandboxes. Capability attachment is server-side and allowlist-controlled; Folio services perform authorization on every data operation.
- Define the boundary between a run's frozen Page Revision and RET-01's current-effective-version-only index. A Tool Gateway must fail closed on a version mismatch rather than silently substitute current or historical content.
- Set explicit module dependency rules so framework adapters depend inward on Folio application services and domain contracts, while domain services never depend on framework classes.
- Preserve the six approved global decisions as constraints for subsequent modules: run-level Context freeze with explicit refresh; optional research plan; persist only retained/referenced evidence; whole-Page proposal acceptance or rejection; user-initiated knowledge maintenance; auto-recommended but user-switchable Agent mode.
- Record the RET-01 source revalidation mismatch as a prerequisite risk to Retrieval-backed Agent tools. The mismatch is repaired and verified by the independent `revalidate-retrieval-source-consistency` change; do not implement the repair or a Tool Gateway in this Foundation change.
- Include a separate, non-implementing proposal for the smallest RET-01 source-revalidation fix and its race tests.
- Keep Context/Session/Evidence/Proposal implementation, Run/Tool Gateway/Context Engineering, Research Assistant, Editing/Curator, frontend integration, and end-to-end V1 acceptance in their approved later sequence.

## Capabilities

### New Capabilities
- `agent-foundation`: Folio-owned contracts and dependency boundaries for safely running and extending Agents.

### Modified Capabilities
- None. Existing Context Workspace and Agent Governance behavior remains authoritative; downstream changes will add implementation-specific deltas when those domains enter scope.

## Impact

- OpenSpec only in this proposal phase: `openspec/changes/agent-foundation/`.
- Apply is expected to add the small Agent Foundation package under `backend/folio/`, wire it into the existing FastAPI modular monolith, and replace the demo runner while preserving its sample-note user behavior and mock path.
- Existing Retrieval application entry points are the only permitted knowledge-retrieval boundary for later Agent tools. Current source revalidation behavior does not meet the archived requirement during concurrent Page changes; Agent retrieval integration is gated on a separately authorized correction and regression test.
- No schema migration, new frontend feature (the existing demo stream parser may be updated to the new contract), external service, real-user data operation, commit, push, or merge is part of this proposal phase.
