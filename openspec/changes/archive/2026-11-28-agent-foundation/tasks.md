# Tasks

## 1. Runtime dependency verification and module contracts

- [x] 1.1 Pin `pydantic-ai==2.77.0` and `pydantic-ai-harness==0.77.0`, resolve `uv.lock`, and verify Python 3.12 installation/import and Harness's exact Core pin without enabling optional extras; record the resolved dependency tree and versions in the technology decision document.
- [x] 1.2 Add Folio-owned Agent runtime contracts for authenticated run identity, immutable Context/Page Revision snapshot, narrow service dependencies, mode recommendation/selection, and typed terminal/stream events; verify validation and serialization plus the current-only Retrieval revision-mismatch refusal with unit/contract tests, without claiming a Context implementation.
- [x] 1.3 Define module import boundaries for Agent runtime, application services, future domain modules, Knowledge, and Retrieval; add an automated architecture/import test proving the domain-to-framework direction and absence of direct SQLAlchemy Session in model tool dependencies, while documenting that this is not a runtime sandbox test.

## 2. Pydantic AI Core adapter and Harness capability seam

- [x] 2.1 Implement the Core adapter using documented typed Agent dependencies, registered tools, asynchronous execution and streaming APIs; verify an end-to-end tool loop and cancellation with the framework's deterministic test model and no external model credentials.
- [x] 2.2 Integrate the Harness package only through a server-side capability allowlist; verify the pinned Core/Harness lifecycle and capability enablement isolation with the real test-only `ToolBudgets` capability, without setting production limits or enabling filesystem, shell, web, memory, delegation, or durable execution by default.
- [x] 2.3 Add adapter contract tests that prove model/tool arguments cannot replace actor identity or Context scope, capabilities receive only assigned Folio ports, service calls reauthorize resource IDs, and Python typing is not treated as an authorization boundary.

## 3. FastAPI and existing demo migration

- [x] 3.1 Add the Agent application service and FastAPI adapter that resolve authenticated identity and validated scope before constructing the runtime; verify the actual route/principal boundary with backend tests and mark Context-domain checks using doubles as contract-only.
- [x] 3.2 Replace the existing one-note demo runner's OpenAI Agents SDK execution with Pydantic AI Core while preserving its request behavior; map framework events into the versioned Folio NDJSON contract and update the assistant-ui parser atomically, verified by stream contract tests.
- [x] 3.3 Propagate client cancellation and terminal errors through FastAPI and the runtime; verify partial stream, malformed frame handling, tool event correlation, failure and cancellation cases.
- [x] 3.4 Remove `openai-agents` only after repository-wide import checks show no remaining use and backend/frontend demo tests pass; verify lockfile consistency and the demo's deterministic model path.

## 4. Documentation and integration verification

- [x] 4.1 Update `docs/architecture/overview.md` and `docs/architecture/technology-decisions.md` to describe the approved Core/Harness/Folio boundary, only after implementation evidence exists; verify every API and dependency claim against the pinned package metadata and official API docs.
- [x] 4.2 Add a spec-to-test map for every `agent-foundation` requirement and scenario; separate actual Core/Harness execution, test-double contract checks, and later Context/Session/Evidence/Proposal/Retrieval acceptance, and mark live-provider/hosted-service/downstream paths NOT VERIFIED.
- [x] 4.3 Run Agent Foundation backend/frontend tests, backend full regression, TypeScript/build, and strict OpenSpec validation; review against all proposal/design/spec decisions and report real-model and hosted-service tests separately.

## Workflow follow-up

- Apply only after the Foundation proposal is approved. Keep Context/Session/Evidence/Proposal, Run/Tool Gateway/Context Engineering, Research Assistant, Editing/Curator, and V1 acceptance in the approved subsequent sequence.
- RET-01 source revalidation is now corrected and verified in the separate `revalidate-retrieval-source-consistency` change with concurrent edit, trash, permanent-delete, authorization-change, retry, and fail-closed tests. A future Tool Gateway must still enforce run-frozen Revision equality and call an authorized Retrieval service port.
- Sync and archive only after Foundation implementation and user acceptance.
