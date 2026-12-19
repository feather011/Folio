# RTM-01 Requirement and Test Traceability

Date: 2026-11-30
Status: implementation review completed; one live-provider acceptance remains blocked.

## Review basis

This review compared the active RTM-01 increment specs with the synced Foundation, Context Workspace, and Session Domain specs, then checked the referenced application modules and automated suites. The reviewed set contains 58 requirements and 169 scenario statements across those four domains. RTM-01 also adds two Context, two Retrieval, and two Session contract deltas; those are included below because Runtime depends on them.

“Covered” means the named deterministic/unit, API, database, or browser suite exercises the behavior. It does not mean every scenario is independently represented by one Playwright case. Real model-provider acceptance is separate and remains blocked.

## RTM-01 increment requirements

| Requirement | Implementation | Test evidence |
|---|---|---|
| Admit a Run from trusted and frozen Session state | `backend/folio/run_service.py`, `backend/folio/agent_runtime/runtime_api.py`, `backend/folio/session_service.py` | `test_agent_run_admission.py`, `test_agent_runtime_service.py`, `test_agent_foundation.py` |
| Allow at most one active Run per Session | `backend/folio/run_service.py` | `test_agent_run_admission.py`, `test_agent_run_domain.py` (SQLite and PostgreSQL variants) |
| Execute Runs in FastAPI without holding database transactions | `backend/folio/agent_runtime/runtime_service.py`, `backend/folio/run_service.py` | `test_agent_runtime_service.py`, `test_agent_run_persistence.py`, `test_agent_product_stream.py` |
| Register only mode- and policy-approved tools | `backend/folio/agent_runtime/tool_registry.py`, `tool_adapter.py`, `backend/folio/run_tool_gateway.py` | `test_agent_tool_registry.py`, `test_agent_tool_adapter.py`, `test_agent_tool_gateway.py`, `test_agent_retrieval_methods.py`; browser closed-loop test |
| Preserve exact source versions across tools | `backend/folio/agent_runtime/context_engineering.py`, `backend/folio/run_tool_gateway.py`, `backend/folio/context_service.py` | `test_agent_tool_gateway.py`, `test_context_snapshot_freeze.py`, `test_agent_retrieval_methods.py` |
| Assemble authorized history and trusted dynamic budget | `backend/folio/agent_runtime/context_engineering.py`, `request_budget.py`, `backend/folio/run_history.py` | `test_agent_context_engineering.py`, `test_agent_request_budget.py`, `test_agent_history.py` |
| Keep transient input and diagnostics out of durable storage | `backend/folio/agent_runtime/runtime_service.py`, `source_ledger.py`, `backend/folio/session_service.py` | `test_agent_runtime_service.py`, `test_agent_source_ledger.py`, `test_session_model_history.py`, Runtime browser reload test |
| Track actual Run sources and retention eligibility | `backend/folio/agent_runtime/source_ledger.py`, `final_output.py` | `test_agent_source_ledger.py`, `test_agent_final_output.py`, `test_evidence_domain.py`, `test_proposal_domain.py` |
| Reauthorize formal sources before each model request | `backend/folio/agent_runtime/core_adapter.py`, `runtime_service.py`, `backend/folio/run_tool_gateway.py` | `test_agent_tool_gateway.py`, `test_agent_runtime_service.py`, `test_agent_run_persistence.py` |
| Commit successful Run results through one atomic owner | `backend/folio/run_service.py`, `backend/folio/session_service.py`, Evidence/Proposal services | `test_agent_run_persistence.py`, `test_session_persistence.py`, `test_evidence_domain.py`, `test_proposal_domain.py` (SQLite and PostgreSQL variants) |
| Expose real Run status and stable streamed events | `backend/folio/agent_runtime/runtime_api.py`, `product_stream.py`, `frontend/src/agent-stream.ts` | `test_agent_product_stream.py`, `test_agent_runtime_service.py`, `frontend/src/agent-stream.test.ts`, Playwright success/cancel/failure |
| Keep Runtime scope bounded | `backend/folio/agent_runtime/`, server-side capability allowlist | `test_agent_foundation.py`, `test_agent_tool_registry.py`; OpenSpec requirement review |

## Agent Foundation requirements

| Requirement | Implementation | Test evidence |
|---|---|---|
| Build each product Agent run from trusted application context | `backend/folio/agent_runtime/contracts.py`, `core_adapter.py` | `test_agent_foundation.py`, `test_agent_tool_adapter.py` |
| Freeze Context inputs for one run | `backend/folio/context_service.py`, `session_service.py`, `run_service.py` | `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_run_admission.py` |
| Prevent mixed-revision Retrieval in a frozen run | `backend/folio/run_tool_gateway.py`, `retrieval_api.py` | `test_agent_retrieval_methods.py`, `test_agent_tool_gateway.py`, PostgreSQL Retrieval integration |
| Keep framework execution behind Folio-owned boundaries | `backend/folio/agent_runtime/core_adapter.py`, `tool_registry.py`, `tool_adapter.py` | `test_agent_foundation.py`, `test_agent_tool_registry.py`, `test_agent_tool_adapter.py` |
| Expose a stable Folio run event stream | `backend/folio/agent_runtime/product_stream.py`, `frontend/src/agent-stream.ts` | `test_agent_product_stream.py`, `agent-stream.test.ts`, runtime Playwright suites |
| Recommend an Agent mode while preserving user choice | `backend/folio/session_domain.py`, `session_service.py`, `frontend/src/session-panel.tsx` | `test_session_domain.py`, `test_session_api.py`, `session-panel-state.test.ts`, closed-loop Playwright |
| Preserve the approved Agent capability sequence | server-side capability registry and runtime mode policy | `test_agent_foundation.py`, `test_agent_tool_registry.py`; reviewed against `agent-governance` spec |
| Report Foundation evidence within its actual boundary | `docs/validation/agent-foundation-report.md`, this traceability report | report distinction between Core/TestModel contracts and unimplemented domain/runtime capabilities |

## Context Workspace requirements

| Requirement family | Implementation | Test evidence |
|---|---|---|
| Persist Context, ownership, deletion protection, and independent reuse | `backend/folio/context_models.py`, `context_service.py`, `context_api.py` | `test_context_workspace.py`, `test_session_domain.py`, `test_session_api.py` |
| Formal references, exact Revision access, lifecycle, and explicit Refresh | `backend/folio/context_service.py`, `session_service.py` | `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py` |
| Focus and Scope independence, Folder expansion, overlap and explicit empty scope | `backend/folio/context_domain.py`, `context_service.py` | `test_context_workspace.py`, `test_agent_context_engineering.py`, `test_session_domain.py` |
| Mode-specific keyword/semantic policy and independent Retrieval methods | `backend/folio/context_domain.py`, `run_tool_gateway.py`, `agent_runtime/tool_registry.py` | `test_context_workspace.py`, `test_agent_retrieval_methods.py`, `test_agent_tool_registry.py`; browser Research/Editing/Curator flows |
| Snapshot membership, frozen configuration, freshness, and consistent publication | `backend/folio/context_service.py`, `context_models.py`, migration `0014` | `test_context_snapshot_freeze.py` and `test_context_workspace.py` across SQLite/PostgreSQL; browser refresh and reload flow |
| Run-scoped transient inputs and non-persistent Session override seam | `backend/folio/session_service.py`, `agent_runtime/runtime_service.py`, `context-transients.ts` | `test_agent_context_engineering.py`, `test_agent_runtime_service.py`, `context-transients.test.ts`, Runtime browser test |
| Full/on-demand Focus budget and exact batch reads | `backend/folio/context_service.py`, `agent_runtime/context_engineering.py`, `request_budget.py` | `test_context_workspace.py`, `test_agent_context_engineering.py`, `test_agent_request_budget.py` |
| Frozen Snapshot vs current-only Retrieval boundary | `backend/folio/run_tool_gateway.py`, `retrieval_api.py` | `test_agent_retrieval_methods.py`, `test_context_workspace.py` PostgreSQL variants |
| Snapshot references survive Knowledge deletion without authorizing stale reads | `backend/folio/context_models.py`, `context_service.py` | `test_context_snapshot_freeze.py`, `test_context_workspace.py` |
| Deterministic Focus mode resolution and refresh preview categories | `backend/folio/context_domain.py`, `context_service.py`, `frontend/src/context-workspaces.tsx` | `test_context_workspace.py`, `context-snapshot` tests, `context-workspace.spec.ts` |

## Session Domain requirements

| Requirement family | Implementation | Test evidence |
|---|---|---|
| Fixed Context binding, ownership, and Context delete protection | `backend/folio/session_models.py`, `session_service.py`, `context_service.py` | `test_session_domain.py`, `test_session_api.py` |
| Recent activity, rename, permanent Session delete | `backend/folio/session_service.py`, `frontend/src/session-panel.tsx` | `test_session_domain.py`, `test_session_api.py`, Session UI Playwright |
| Linear history, one active Run, and sequence/history CAS | `backend/folio/session_service.py`, `run_service.py` | `test_session_persistence.py`, `test_agent_run_admission.py`, `test_agent_run_persistence.py` |
| Atomic/idempotent successful Turn and selective native history | `backend/folio/session_service.py`, `session_model_history.py`, `run_service.py` | `test_session_persistence.py`, `test_session_model_history.py`, `test_agent_run_persistence.py` |
| Source-aware history, replay authorization, and frozen Run basis | `backend/folio/run_history.py`, `session_service.py`, `agent_runtime/context_engineering.py` | `test_session_model_history.py`, `test_agent_history.py`, `test_agent_context_engineering.py` |
| Session formal source and custom Scope freeze/merge rules | `backend/folio/session_service.py`, `session_domain.py`, `context_domain.py` | `test_session_domain.py`, `test_session_api.py`, `test_agent_context_engineering.py` |
| Current Retrieval index vs frozen Revision boundary | `backend/folio/run_tool_gateway.py`, `retrieval_api.py` | `test_agent_retrieval_methods.py`, `test_agent_tool_gateway.py` PostgreSQL variants |
| Freeze mode/capabilities per Run | `backend/folio/run_service.py`, `session_service.py` | `test_agent_run_admission.py`, `test_agent_tool_registry.py`, browser mode flows |
| Simple title generation after first successful eligible Turn | `backend/folio/session_service.py` | `test_session_persistence.py`, `test_session_domain.py` |
| Session deletion isolation and unsupported advanced history features | `backend/folio/session_service.py`, Session API | `test_session_domain.py`, `test_session_api.py`, `test_session_model_history.py` |

## Retrieval increment contracts used by Runtime

| Requirement | Implementation | Test evidence |
|---|---|---|
| Execute Agent retrieval modes independently | `backend/folio/run_tool_gateway.py`, `retrieval_api.py` | `test_agent_retrieval_methods.py` inspects generated SQL and PostgreSQL behavior |
| Keep Agent Retrieval scope server-authorized | `backend/folio/run_tool_gateway.py`, `retrieval_api.py` | `test_agent_tool_gateway.py`, `test_agent_retrieval_methods.py`, PostgreSQL authorization tests |

## Browser and database evidence

- Research/Editing/Curator tool policies, exact reading, keyword and semantic tool registration, Citation detail, Proposal persistence and refresh recovery: `frontend/tests/agent-runtime-closed-loop.spec.ts`; isolated API + SQLite and pinned Pydantic AI `TestModel`.
- Cancelled Run and reload recovery: `frontend/tests/agent-runtime-cancel.spec.ts`; isolated API + TestModel.
- Failed tool, no successful Turn, and reload recovery: `frontend/tests/agent-runtime-failure.spec.ts`; isolated API + TestModel.
- Existing basic Run, Workspace/Context and KB regression suites remain separate from these Runtime-specific browser paths.
- PostgreSQL full backend run: 405 passed, 28 skipped, one real-Ollama Worker test failed because the local tokenizer and model digest environment variables were not supplied. The exact failing PostgreSQL + Ollama test passed on targeted rerun after supplying the SHA-256-verified local tokenizer and live model digest: 1 passed, 1 SQLite variant skipped, 3 deselected. Thus all test cases have passing evidence across these runs, but the complete backend suite was not rerun as one all-green invocation.

## Remaining acceptance boundary

Task 6.5 is blocked: the runtime process has no configured generation-model API key/model, and no provider request budget configuration was authorized/verified for an external paid call. Local Qwen embedding is not a text-generation Runtime provider. No claim is made that TestModel, Ollama embeddings, or PostgreSQL tests prove a real generation-provider closed loop.


## Full requirement and scenario inventory
The tables above group implementation/test modules by closely related behavior. This inventory records every requirement and each `WHEN` scenario in the four reviewed specs; scenario outcomes are the corresponding `THEN` clauses in the source spec.
### RTM-01 agent-runtime increment (12 requirements)
#### Admit a Run from trusted and frozen Session state — 3 scenarios
- Reject a foreign Session
- Freeze the supported mode and tools
- Reject unavailable mode or capability
- Implementation/test map: see the RTM-01 agent-runtime increment matrix above; suites: `test_agent_run_*.py`, `test_agent_runtime_service.py`, `test_agent_tool_*.py`, `test_agent_context_engineering.py`, `test_agent_request_budget.py`, `test_agent_source_ledger.py`, `test_agent_product_stream.py`, and Runtime Playwright suites.

#### Allow at most one active Run per Session — 4 scenarios
- Compete to start two Runs in one Session
- Run different Sessions concurrently
- Replay a submission identifier
- An old cancel request arrives after a new Run starts
- Implementation/test map: see the RTM-01 agent-runtime increment matrix above; suites: `test_agent_run_*.py`, `test_agent_runtime_service.py`, `test_agent_tool_*.py`, `test_agent_context_engineering.py`, `test_agent_request_budget.py`, `test_agent_source_ledger.py`, `test_agent_product_stream.py`, and Runtime Playwright suites.

#### Execute Runs in the FastAPI process without holding database transactions — 8 scenarios
- Execute a model and tools
- Cancel or time out a Run
- Process loss leaves an orphan
- Client connection is lost
- Client disconnects during Committing
- An expired lease cannot be revived
- An external call returns after execution ownership is lost
- Terminal state recovery covers every active phase
- Implementation/test map: see the RTM-01 agent-runtime increment matrix above; suites: `test_agent_run_*.py`, `test_agent_runtime_service.py`, `test_agent_tool_*.py`, `test_agent_context_engineering.py`, `test_agent_request_budget.py`, `test_agent_source_ledger.py`, `test_agent_product_stream.py`, and Runtime Playwright suites.

#### Register only mode- and policy-approved Tool Gateway tools — 5 scenarios
- Apply mode search defaults
- Disable one search capability
- Deny an out-of-scope read
- Propose rather than directly mutate
- A disabled search mode has no indirect path
- Implementation/test map: see the RTM-01 agent-runtime increment matrix above; suites: `test_agent_run_*.py`, `test_agent_runtime_service.py`, `test_agent_tool_*.py`, `test_agent_context_engineering.py`, `test_agent_request_budget.py`, `test_agent_source_ledger.py`, `test_agent_product_stream.py`, and Runtime Playwright suites.

#### Preserve exact source versions across tools — 3 scenarios
- Read an unchanged frozen Page
- Retrieval index does not match the frozen Revision
- Permission or lifecycle changes before a read
- Implementation/test map: see the RTM-01 agent-runtime increment matrix above; suites: `test_agent_run_*.py`, `test_agent_runtime_service.py`, `test_agent_tool_*.py`, `test_agent_context_engineering.py`, `test_agent_request_budget.py`, `test_agent_source_ledger.py`, `test_agent_product_stream.py`, and Runtime Playwright suites.

#### Assemble model context with authorized history and a trusted dynamic budget — 6 scenarios
- Include complete Full Focus
- Reject an oversized required Focus
- Exclude an unauthorized historical source
- Tool output grows the next request
- Tool schemas and protocol overhead exceed budget
- The provider cannot count the complete request reliably
- Implementation/test map: see the RTM-01 agent-runtime increment matrix above; suites: `test_agent_run_*.py`, `test_agent_runtime_service.py`, `test_agent_tool_*.py`, `test_agent_context_engineering.py`, `test_agent_request_budget.py`, `test_agent_source_ledger.py`, `test_agent_product_stream.py`, and Runtime Playwright suites.

#### Keep temporary input and execution diagnostics out of durable storage — 2 scenarios
- Run contains a transient editor selection
- An output cannot be classified for retention
- Implementation/test map: see the RTM-01 agent-runtime increment matrix above; suites: `test_agent_run_*.py`, `test_agent_runtime_service.py`, `test_agent_tool_*.py`, `test_agent_context_engineering.py`, `test_agent_request_budget.py`, `test_agent_source_ledger.py`, `test_agent_product_stream.py`, and Runtime Playwright suites.

#### Track actual Run sources and retention eligibility — 4 scenarios
- Record a formal source entering model context
- Reject an unsupported evidence claim
- Render structured citations from verified identities
- A derived statement has ambiguous provenance
- Implementation/test map: see the RTM-01 agent-runtime increment matrix above; suites: `test_agent_run_*.py`, `test_agent_runtime_service.py`, `test_agent_tool_*.py`, `test_agent_context_engineering.py`, `test_agent_request_budget.py`, `test_agent_source_ledger.py`, `test_agent_product_stream.py`, and Runtime Playwright suites.

#### Reauthorize formal sources before each model request — 3 scenarios
- A source is revoked before the next request
- A source is revoked during a provider call
- Final persistence finds a stale source
- Implementation/test map: see the RTM-01 agent-runtime increment matrix above; suites: `test_agent_run_*.py`, `test_agent_runtime_service.py`, `test_agent_tool_*.py`, `test_agent_context_engineering.py`, `test_agent_request_budget.py`, `test_agent_source_ledger.py`, `test_agent_product_stream.py`, and Runtime Playwright suites.

#### Commit successful Run results through one atomic owner — 6 scenarios
- Commit a successful Run
- A commit participant fails
- A stale execution tries to commit
- The success response is lost
- Cancellation races with commit admission
- Database success is followed by a response error
- Implementation/test map: see the RTM-01 agent-runtime increment matrix above; suites: `test_agent_run_*.py`, `test_agent_runtime_service.py`, `test_agent_tool_*.py`, `test_agent_context_engineering.py`, `test_agent_request_budget.py`, `test_agent_source_ledger.py`, `test_agent_product_stream.py`, and Runtime Playwright suites.

#### Expose real Run status and stable streamed events — 6 scenarios
- Stream real model output and tools
- Read Run status after completion
- Reject another owner's Run status request
- Refresh while a Run is active
- Keep provisional stream text out of durable history
- Publish terminal events from database state
- Implementation/test map: see the RTM-01 agent-runtime increment matrix above; suites: `test_agent_run_*.py`, `test_agent_runtime_service.py`, `test_agent_tool_*.py`, `test_agent_context_engineering.py`, `test_agent_request_budget.py`, `test_agent_source_ledger.py`, `test_agent_product_stream.py`, and Runtime Playwright suites.

#### Keep Runtime scope bounded — 2 scenarios
- Process restart interrupts execution
- A request asks for a deferred capability
- Implementation/test map: see the RTM-01 agent-runtime increment matrix above; suites: `test_agent_run_*.py`, `test_agent_runtime_service.py`, `test_agent_tool_*.py`, `test_agent_context_engineering.py`, `test_agent_request_budget.py`, `test_agent_source_ledger.py`, `test_agent_product_stream.py`, and Runtime Playwright suites.

### Agent Foundation (8 requirements)
#### Build each product Agent run from trusted application context — 3 scenarios
- A tool requests an unselected Page
- A caller supplies another actor's identity
- The local demo requests a note
- Implementation/test map: see the Agent Foundation matrix above; suites: `test_agent_foundation.py`, `test_agent_product_stream.py`, `test_agent_tool_registry.py`, `test_agent_tool_adapter.py`, plus Foundation report evidence.

#### Freeze Context inputs for one run — 6 scenarios
- Context membership changes during a run
- A frozen source loses authorization
- A frozen Page is permanently deleted
- A Page is edited after the run snapshot
- Start a later run without refreshing stale Context
- Refresh before a later run
- Implementation/test map: see the Agent Foundation matrix above; suites: `test_agent_foundation.py`, `test_agent_product_stream.py`, `test_agent_tool_registry.py`, `test_agent_tool_adapter.py`, plus Foundation report evidence.

#### Prevent mixed-revision Retrieval in a frozen run — 3 scenarios
- The current index is newer than the frozen Context
- A frozen Page is trashed or deleted
- A source changes during Retrieval
- Implementation/test map: see the Agent Foundation matrix above; suites: `test_agent_foundation.py`, `test_agent_product_stream.py`, `test_agent_tool_registry.py`, `test_agent_tool_adapter.py`, plus Foundation report evidence.

#### Keep framework execution behind Folio-owned boundaries — 4 scenarios
- A capability attempts direct knowledge mutation
- A capability is not enabled for a run
- A client requests an unapproved capability
- A typed dependency carries an unauthorized request
- Implementation/test map: see the Agent Foundation matrix above; suites: `test_agent_foundation.py`, `test_agent_product_stream.py`, `test_agent_tool_registry.py`, `test_agent_tool_adapter.py`, plus Foundation report evidence.

#### Expose a stable Folio run event stream — 2 scenarios
- A run streams text and tool activity
- A run fails or is cancelled
- Implementation/test map: see the Agent Foundation matrix above; suites: `test_agent_foundation.py`, `test_agent_product_stream.py`, `test_agent_tool_registry.py`, `test_agent_tool_adapter.py`, plus Foundation report evidence.

#### Recommend an Agent mode while preserving user choice — 2 scenarios
- The user accepts the recommended mode
- The user switches modes
- Implementation/test map: see the Agent Foundation matrix above; suites: `test_agent_foundation.py`, `test_agent_product_stream.py`, `test_agent_tool_registry.py`, `test_agent_tool_adapter.py`, plus Foundation report evidence.

#### Preserve the approved Agent capability sequence — 1 scenarios
- A later domain module extends the runtime
- Implementation/test map: see the Agent Foundation matrix above; suites: `test_agent_foundation.py`, `test_agent_product_stream.py`, `test_agent_tool_registry.py`, `test_agent_tool_adapter.py`, plus Foundation report evidence.

#### Report Foundation test evidence within its actual boundary — 2 scenarios
- The Core adapter runs with a deterministic test model
- A downstream service is replaced by a test double
- Implementation/test map: see the Agent Foundation matrix above; suites: `test_agent_foundation.py`, `test_agent_product_stream.py`, `test_agent_tool_registry.py`, `test_agent_tool_adapter.py`, plus Foundation report evidence.

### Context Workspace (19 requirements)
#### Persist a Context Workspace configuration — 2 scenarios
- Reopen a Context Workspace
- Select a note from a different Workspace
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Keep formal knowledge as live references — 6 scenarios
- Reuse the current frozen snapshot
- Read an authorized frozen Revision
- Refuse a Page that is no longer available
- Refresh to a newer formal Page version
- Use a newer formal note version
- Add external material
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Preserve the editor when switching Context — 1 scenarios
- Switch Context while editing
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Persist a reusable Context independently of Sessions — 2 scenarios
- Reopen a saved Context
- Reject a Context outside the authenticated Workspace
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Keep Focus and search Scope independent — 2 scenarios
- Add a Focus source without changing search Scope
- Restrict Scope without changing Focus
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Select formal Focus and Scope sources by Page or Folder — 3 scenarios
- Expand a Folder selector
- Deduplicate overlapping selectors
- Preserve an explicitly empty selection
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Configure retrieval Scope and search capabilities by Agent mode — 4 scenarios
- Apply the Research and Curator defaults
- Apply the Editing default
- Disable proactive search
- Restrict a mode to Focus or a custom Scope
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Freeze source membership and formal Revisions in immutable snapshots — 3 scenarios
- Snapshot an entire Workspace without copying Page bodies
- Reuse an identical snapshot manifest
- Keep an existing run frozen after refresh
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Detect source changes and require explicit refresh — 3 scenarios
- Detect an edited Page or changed Folder membership
- Refresh with a missing formal source
- Start a run with an unavailable frozen source
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Support run-scoped transient sources without changing shared Context — 3 scenarios
- Include a selected editor excerpt
- Discard transient text after the run
- Do not persist a temporary source into shared Context
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Resolve Session overrides through a non-persistent seam — 2 scenarios
- Apply a temporary source exclusion
- Reject conflicting override selections
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Handle full Focus injection without silent truncation — 5 scenarios
- Include a Focus source in full
- Full-content Focus exceeds the budget
- Read a Focus source on demand
- Refuse full injection without a reliable budget
- Read all full-content sources atomically
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Preserve the boundary between frozen revisions and current-only Retrieval — 3 scenarios
- Retrieve from an unchanged frozen scope
- Reject Retrieval for a changed frozen Page
- Preserve exact-revision direct reading
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Preserve immutable Context snapshot references when Knowledge is deleted — 2 scenarios
- Permanently delete a Page referenced by a Context snapshot
- Snapshot read after Page deletion
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Resolve Focus injection modes deterministically — 3 scenarios
- Page setting overrides its selected Folder
- Overlapping Folder modes conflict
- Duplicate explicit Page modes conflict
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Publish snapshots from a consistent Workspace view — 3 scenarios
- Page save races Context refresh
- Folder move or Page creation/deletion races refresh
- Freshness detection races a Knowledge mutation
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Separate durable Context snapshots from run snapshots — 2 scenarios
- Reuse a shared Context snapshot across runs
- Clean a superseded Context snapshot
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Keep persistent external source ingestion outside CTX-01 — 2 scenarios
- Attempt to add an external upload or URL in CTX-01
- Add pasted text for one run
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

#### Separate refresh preview categories — 2 scenarios
- Review categorized refresh changes
- Sources change after preview
- Implementation/test map: see the Context Workspace matrix above; suites: `test_context_workspace.py`, `test_context_snapshot_freeze.py`, `test_agent_context_engineering.py`, `test_agent_retrieval_methods.py`, and `context-workspace.spec.ts`.

### Session Domain (19 requirements)
#### Persist each Session under one authenticated Workspace and fixed Context — 2 scenarios
- Create a Session in an owned Context
- Reject a Context from another Workspace or unavailable Context
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Prevent deletion of a Context with bound Sessions — 2 scenarios
- Reject Context deletion while a Session is bound
- Serialize Context deletion against Session creation
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Manage Sessions by recent successful activity — 3 scenarios
- List recent Sessions
- Rename a Session
- Permanently delete a Session
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Keep Session conversation history linear — 2 scenarios
- Append a successful turn
- Reject a stale history append
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Commit successful Turns atomically and idempotently — 5 scenarios
- Persist one successful Run result
- Roll back a failed Turn commit
- Replay the same commit after response loss
- Reject conflicting duplicate Run ID
- Do not expose another owner's idempotent result
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Persist only permitted, source-aware history content — 2 scenarios
- Store formal source references without copied body
- Omit sensitive or unclassified tool results
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Exclude transient inputs and their derivatives from persistence — 1 scenarios
- Exclude transient input and derivatives
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Preserve native model-history protocol integrity — 1 scenarios
- Preserve native protocol integrity
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Keep business transcript available independently of native history — 1 scenarios
- Load transcript when model history is absent or incompatible
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Store source authorization and replay metadata with history — 3 scenarios
- Display source-bound historical content after access revocation
- Do not replay history as an authorization grant
- Keep transcript reads separate from Knowledge reads
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Record the frozen basis for each successful Turn — 2 scenarios
- Inspect the basis of a committed Turn
- Preserve configuration used by a frozen Run
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Freeze Session formal source and custom Scope selectors explicitly — 3 scenarios
- Freeze a Page or Folder selector on explicit update
- Do not refresh frozen sources after unrelated changes
- Re-capture only the explicitly updated selector
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Resolve Context and Session sources deterministically — 4 scenarios
- Session addition overrides the Context version
- Exclusion wins over inclusion
- Deduplicate equal overlapping sources
- Reject conflicting selector Revisions
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Respect the boundary between frozen Revisions and current Retrieval indexes — 1 scenarios
- Search index is newer than a frozen Session source
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Freeze mode and approved capabilities per Run — 2 scenarios
- Change mode between Runs
- Reject client-supplied capability implementations
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Preserve CTX-01 Context snapshots and authorize exact source reads — 2 scenarios
- Reuse a stale published Context Snapshot
- Refuse an unavailable captured source
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Generate a simple Session title after the first successful user message — 2 scenarios
- Title after an eligible successful turn
- Do not derive title from omitted or failed content
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Delete only Session-owned data permanently — 2 scenarios
- Delete a Session with saved history
- Reject cross-owner deletion
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

#### Exclude advanced Session history features from SES-01 — 1 scenarios
- Request an unsupported history or execution operation
- Implementation/test map: see the Session Domain matrix above; suites: `test_session_domain.py`, `test_session_persistence.py`, `test_session_model_history.py`, `test_session_api.py`, Runtime tests, and Session browser tests.

Inventory total: 58 requirements and 169 scenario statements.
