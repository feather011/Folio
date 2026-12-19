# Agent Foundation implementation and evidence

Date: 2026-11-28
Change: `agent-foundation`
Scope: OpenSpec Apply only. No Sync, Archive, commit, push, or merge.

## Actual module graph

```mermaid
flowchart TD
  UI[assistant-ui LocalRuntime]
  Parser[frontend/src/agent-stream.ts\nNDJSON v1 validator/adapter]
  Route[FastAPI demo route\nfolio/main.py]
  Demo[folio/agent.py\nSampleNoteDeps + read_sample_note]
  Stream[folio/agent_runtime/stream.py\nCore event adapter]
  Contract[folio/agent_runtime/contracts.py\nidentity/snapshot/mode/events]
  Allow[folio/agent_runtime/capabilities.py\nserver allowlist]
  Core[Pydantic AI Core 2.77.0]
  Harness[Pydantic AI Harness 0.77.0\nToolBudgets test-only]
  Knowledge[KnowledgeService\nread-only sample fixture]
  Context[Context snapshot port\ncontract only]
  ProductRouter[Agent product route factory\nnot mounted until Context exists]

  UI --> Parser --> Route --> Demo --> Stream --> Core
  Demo --> Knowledge
  Stream --> Contract
  Core --> Allow
  Allow --> Harness
  ProductRouter --> Contract
  ProductRouter -.-> Context
```

The demo is the only Agent route mounted by the current application. In `app_mode="workspace"`, `/api/agent/stream` and `/api/notes/sample` remain unavailable. The authenticated product route factory is exercised with a Context test double and is deliberately not mounted without a real Context service. No Page or Retrieval tool is registered.

## Request and execution sequence

```mermaid
sequenceDiagram
  participant Browser as assistant-ui
  participant Parser as NDJSON v1 parser
  participant API as FastAPI demo route
  participant Demo as Sample demo Agent
  participant Core as Pydantic AI Core
  participant Tool as read_sample_note
  participant KB as KnowledgeService / demo_notes

  Browser->>API: POST /api/agent/stream {prompt}
  API->>Demo: prompt + fixed sample-note reader + configured mode
  Demo->>Core: Agent.run_stream_events(prompt, deps=SampleNoteDeps)
  Core->>Tool: typed RunContext[SampleNoteDeps]
  Tool->>KB: read_sample()
  KB-->>Tool: saved sample Note
  Tool-->>Core: Note JSON
  Core-->>Demo: FunctionToolCallEvent / FunctionToolResultEvent / PartDeltaEvent / AgentRunResultEvent
  Demo->>Demo: sanitize tool args/result and assign run_id/sequence
  Demo-->>API: Folio NDJSON v1 frames
  API-->>Parser: application/x-ndjson
  Parser->>Parser: validate schema_version, run_id and sequence
  Parser-->>Browser: tool-call and text snapshots for LocalRuntime
```

For a future product run, the intended ingress is `agent_runtime.router.agent_run_router`: the existing authentication dependency supplies owner ID, the caller's Workspace and Context IDs are treated as resource selectors and checked by the application service, and only a validated frozen snapshot is handed to the streamer. The router contract is verified; Context selection and persistence are not implemented.

## Framework reuse and Folio-owned code

| Boundary | Implemented behavior |
| --- | --- |
| Core reused directly | `Agent`, `RunContext[Deps]`, `@agent.tool`, `Agent.run_stream_events`, `TestModel`, Core tool-loop execution, event types, cancellation/async context cleanup. |
| Harness reused behind a Folio seam | `ToolBudgets` 0.77.0 is instantiated through `CapabilityAllowlist` only in tests. There is no production-approved capability and the default allowlist is empty. |
| Folio adapter | `agent_runtime.stream` maps Core events to NDJSON v1, assigns run/sequence identity, sanitizes tool args/results through mandatory view functions, maps failures to safe messages, and propagates cancellation. |
| Folio contracts/services | Actor/snapshot types, current-only Retrieval mismatch guard, generic mode recommendation/selection contract, authenticated product router factory, sample-note application boundary, and browser protocol parser. |
| Not delivered in Foundation | Context/Session/Evidence/Proposal persistence; Tool Gateway; Retrieval tool; research/editing/curation Agents; mode taxonomy/UI; live model-provider operation. |

`RunContext` typing, a narrowed dependency object, and Harness Capability composition are not a sandbox. In-process code retains process privileges. Sensitive access still has to be reauthorized by Folio business services; the current sample tool is read-only and has only a fixed demo fixture.

## Locked framework evidence

Validated in backend Python 3.12.12:

- `pydantic-ai==2.77.0`
- `pydantic-ai-slim==2.77.0` (also required by Harness)
- `pydantic-ai-harness==0.77.0`
- Python 3.12 import smoke test: passed.
- `uv lock --check`: passed.
- `openai-agents` removed after repository source/test import search showed no remaining use.

Core API inspection was against the installed 2.77.0 wheel, not only latest online docs:

- `pydantic_ai/agent/__init__.py`: `Agent` class and typed tool decorators.
- `pydantic_ai/agent/abstract.py`: `run_stream_events()` and its async-context-manager cancellation cleanup.
- `pydantic_ai/messages.py`: `PartDeltaEvent`, `FunctionToolCallEvent`, `FunctionToolResultEvent`, and `AgentRunResultEvent`.
- `pydantic_ai/models/test.py`: deterministic `TestModel`.
- `pydantic_ai/capabilities/abstract.py`: capability run lifecycle (`for_run`, hooks, and tool execution wrapping).
- `pydantic_ai_harness/tool_budgets/_capability.py`: `ToolBudgets.for_run()` and `wrap_tool_execute()`.

Harness metadata pins `pydantic-ai-slim==2.77.0` and supports Python >=3.11, so it is compatible with Folio Python >=3.12,<3.13. `ToolBudgets(total=1)` was executed against Core `TestModel`: the first tool ran and the second was denied by the real capability.

Dependency note: no `[...]` extras were explicitly requested. However, the `pydantic-ai==2.77.0` meta package itself depends on `pydantic-ai-slim` with its provider/CLI/evals/logfire/MCP/web extras; `uv tree --package pydantic-ai` resolves those defaults (117 packages total after removing `openai-agents`). This is actual package behavior, not a separately selected Folio extra. If minimizing install size is required, replacing the approved meta-package with `pydantic-ai-slim[openai]` needs a separate OpenSpec update because the current task explicitly pins `pydantic-ai==2.77.0`.

Official API references: [Core Agent](https://ai.pydantic.dev/agent/), [Core tools](https://ai.pydantic.dev/tools/), [Harness](https://ai.pydantic.dev/harness/), [assistant-ui LocalRuntime](https://www.assistant-ui.com/docs/runtimes/custom/local-runtime), [FastAPI StreamingResponse](https://fastapi.tiangolo.com/advanced/custom-response/#streamingresponse).

## Spec-to-test evidence map

| Requirement | Evidence | Evidence class / boundary |
| --- | --- | --- |
| Trusted identity and Workspace scope | `test_product_fastapi_adapter_uses_authenticated_owner_and_server_context_snapshot`; `test_workspace_mode_does_not_expose_sample_agent_or_workspace_agent_route`; request `owner_id` rejected | Real local auth boundary plus Context test double; no production Context service. |
| Run-level frozen Context snapshot | `test_application_service_uses_verified_actor_and_checks_workspace_snapshot` | Contract test only; no Context implementation or refresh operation. |
| Current-only Retrieval revision compatibility | `test_frozen_contract_serialization_and_current_only_retrieval_boundary` | Unit contract; no Retrieval tool and no historical vector lookup. |
| Framework/service boundary | `test_agent_runtime_module_boundaries_exclude_database_and_framework_from_contracts`; `test_capability_allowlist_rejects_client_selected_import_and_default_is_empty` | Architecture/import check, not a runtime sandbox proof. |
| Core execution, registered tool, event mapping | `test_real_core_and_harness_tool_loop_uses_only_allowlisted_budget`; `test_core_stream_adapter_emits_ordered_versioned_events_and_calls_demo_tool`; `test_edit_reload_and_agent_stream` | Real Core execution with deterministic TestModel; no paid/live model. |
| Harness allowlist and lifecycle | `test_real_core_and_harness_tool_loop_uses_only_allowlisted_budget` | Real Harness `ToolBudgets` capability; capability is test-only, no production limits enabled. |
| Service authorization per tool call | Product adapter passes trusted actor and frozen snapshot; no product tool exists yet | Downstream service reauthorization remains NOT VERIFIED; must be tested with real Context/Knowledge service in Tool Gateway stage. |
| Stable stream, terminal failure, and cancellation | backend integration tests; `test_core_stream_cancellation_stops_an_inflight_tool_and_records_terminal`; `test_fastapi_stream_disconnect_cancels_agent_iterator`; `agent-stream.test.ts`; Playwright `workspace.spec.ts` | Local FastAPI/Core and browser event contract; real ASGI disconnect cancels the iterator. Reverse-proxy behavior remains unverified. |
| Mode recommendation and user selection contract | `test_mode_recommendation_and_explicit_choice_are_server_owned`; authenticated router passes server-selected mode | Contract only; no product mode names, recommendation model, or UI selector. |
| Approved staged extension sequence | architecture module test and this boundary table | Documents/import boundary; downstream features intentionally not implemented. |
| Evidence-class reporting | this report | Explicit distinction between implementation, contract, and downstream verification. |

Scenario-level status:

| Spec scenario | Evidence | Status |
| --- | --- | --- |
| Tool requests Page outside selected Context | No product tool is registered; the future service contract receives the frozen snapshot | Deferred to Tool Gateway; no Page access path in this Foundation. |
| Caller supplies another actor identity | Product request rejects `owner_id`; route derives owner from auth dependency | Tested with local token adapter. |
| Local demo requests a note | Core stream test, backend integration, and browser demo | Real Core + deterministic model; sample fixture only. |
| Context membership changes during a run | Frozen snapshot is immutable and serializable; no Context persistence exists | Deferred; requires Context refresh/run domain. |
| Frozen source loses authorization | No formal Page read tool is enabled | Deferred; later services must reauthorize every read. |
| Page edited after run snapshot | `test_frozen_contract_serialization_and_current_only_retrieval_boundary` | Unit contract refuses revision mismatch; no Retrieval tool. |
| Current index newer than frozen Context | Same revision mismatch test | Unit contract only; no vector index call. |
| Frozen Page is trashed or deleted | No Retrieval or Page tool registered | Deferred to Tool Gateway/Knowledge integration. |
| Source changes during Retrieval | Gated on separate RET-01 repair | NOT IMPLEMENTED; separate change required. |
| Capability attempts direct Knowledge mutation | Read-only ports and architecture check excluding SQLAlchemy from runtime package | No writable capability exists; not a sandbox test. |
| Capability is not enabled | Empty allowlist test plus no capabilities on sample Agent | Tested; production default has no Capability. |
| Client requests unapproved capability | `test_capability_allowlist_rejects_client_selected_import_and_default_is_empty` | Tested in allowlist seam; no capability request field is exposed by route. |
| Typed dependency supplies out-of-scope resource | Product service receives trusted Actor and snapshot; no Page tool invokes it yet | Test-double contract only; real service authorization is deferred. |
| Text and tool activity are streamed in order | Backend stream contract, frontend parser tests, and Playwright demo E2E | Real Core and FastAPI deterministic demo. |
| Run failure or client cancellation | Failure sanitization, Core cancellation, ASGI disconnect, and frontend AbortSignal | Local Core/FastAPI cancellation; no persisted Run record exists. |
| User accepts recommended mode | `test_mode_recommendation_and_explicit_choice_are_server_owned` | Contract only; no product mode is registered. |
| User selects another supported mode | Mode selection and authenticated router tests | Contract only; no mode taxonomy/UI. |
| Later domain module extends runtime | Import-direction test and narrow application/service ports | Architecture contract; downstream module absent. |
| Core deterministic model executes | Core TestModel tool-loop test | Real Core execution, no external provider. |
| Downstream service uses a test double | Application/router contract tests | Contract-only; not Context/Session/Evidence/Proposal acceptance. |

The scenario statuses distinguish an API seam from implementation of the domain behavior behind it.

No database migration was added. Tests use SQLite temporary files; PostgreSQL-specific Agent Foundation behavior is not applicable because this slice adds no persistent Agent tables. Existing Retrieval PostgreSQL tests remain separate and are not evidence for Agent domain behavior.

## Final verification run

| Check | Result |
| --- | --- |
| Backend full Pytest (`uv run --python 3.12 pytest -q`) | 104 passed, 96 skipped, 0 failed. Skips require `FOLIO_TEST_POSTGRES_URL`; it was not configured in this environment. SQLite-backed and Agent Foundation tests ran. |
| Frontend Vitest (`npm test`) | 40 passed across 11 files. |
| TypeScript + Vite production build (`npm run build`) | Passed; Vite emitted the existing large-chunk advisory (largest JS chunk ~2 MB raw). |
| Playwright (`npx playwright test`) | 26 passed, 1 pre-existing KB-05 quick-locator draft-confirmation scenario failed once; isolated rerun passed. Combined observed result is 27/27 passing after rerun. No KB code was changed. |
| OpenSpec (`openspec validate --all --strict`) | 6 passed, 0 failed. |
| Pinned dependency import and lock check | Core 2.77.0, Harness 0.77.0 imports passed; `uv lock --check` passed. |

The Playwright retry was limited to `tests/mvp-015.spec.ts:32`; its first failure occurred while waiting for the quick-locator dialog to close after the test's native confirm override. The same scenario passed on the isolated rerun. The initial run also revealed a chunk-boundary assumption in the Agent stream browser test; the test now verifies ordered frames and terminal sequencing, which is the protocol guarantee rather than a TCP read-boundary guarantee.

## Final closeout verification — 2026-11-28

This addendum supersedes the earlier aggregate test counts above. No feature code or OpenSpec tasks were changed during closeout.

### Isolated PostgreSQL regression

- The previously available `folio-ret01-batch2-7f5ab3d0` container was left untouched. Its current database password did not match the container's initialization environment, so I did not reset it.
- A new ephemeral `pgvector/pgvector:pg18` container was created for this run only, bound to a dynamically allocated loopback port. `vector` and `pg_trgm` were installed in its disposable test database before migration, as required by migration `0007`. The container was removed after each run.
- Full backend command: `uv run --python 3.12 pytest -q --tb=short --no-header` from `backend/`, with `FOLIO_TEST_POSTGRES_URL` set only in that PowerShell process.
- Result: **183 passed, 1 failed, 16 skipped** (54.90 s). The failure was `TestPostgresIndex.test_activation_rollback_and_exact_cleanup_preserve_other_profile[postgresql]`: the test's `claim()` returned `None` when it expected the profile-B build job. A focused diagnostic run of this exact test on a fresh isolated PostgreSQL with the required extensions passed (**1 passed, 3.92 s**). This does not establish a root cause; the initial full-suite failure remains recorded as an intermittent PostgreSQL test issue and should be resolved before treating the PostgreSQL suite as fully green. No assertion was weakened and the full suite was not repeatedly rerun.
- The 16 skips are opt-in/environment-gated checks (pinned tokenizer fixture, real Ollama, and real Retrieval worker integration); they are not counted as database passes. The Ollama-backed Embedding execution and full Worker+Embedding path therefore remain **NOT VERIFIED** in this closeout.
- The first setup attempt against the new container failed because the image did not have the two required extensions created. Installing them in the disposable database resolved setup and allowed the suite to run. No application migration or source change was made to accommodate that environment issue.

### Browser and protocol checks

- Full Playwright command: `npx playwright test` from `frontend/`.
- Result: **27 passed, 0 failed** in 1.6 minutes, one worker. The KB-05 quick-locator scenario `tests/mvp-015.spec.ts:32` passed in this full run. Its earlier isolated pass and this full-suite pass do not reproduce the previous one-off failure; no code workaround or retry loop was added.
- Browser servers were shut down by Playwright. The temporary PostgreSQL test container was removed. The pre-existing POC/RET containers were not touched.
- Frontend command `npm.cmd test -- --run`: **40 passed across 11 files**. `npm.cmd run build` (including `tsc --noEmit`): **passed**; Vite reports the existing ~2.0 MB raw main bundle advisory.

### OpenSpec verification

- `openspec instructions apply --change agent-foundation --json` reports **13/13 tasks complete, 0 remaining, state `all_done`**.
- `openspec validate --all --strict` reports **6 passed, 0 failed** (Foundation change plus five main specs).
- The CLI has no separate `verify` command. For this closeout, Verify means the task-to-source/test evidence crosswalk in this report, the all-done task state, and strict validation. This does not sync or archive the change.
- RET-01 source revalidation remains explicitly out of scope and is not represented as fixed by Foundation.

### Evidence classes and remaining limits

| Evidence class | What was actually exercised | Not established |
| --- | --- | --- |
| Real framework API | Locked Pydantic AI Core `2.77.0` Agent/tool/event/cancellation APIs; locked Harness `0.77.0` `ToolBudgets` capability lifecycle | Live provider behavior, hosted observability, production capability configuration |
| Deterministic model | Core `TestModel` ran the sample-note tool loop and streaming tests; Playwright demo used the local mock/TestModel path | Model quality, provider latency, token usage, paid API behavior |
| Real database | Temporary PostgreSQL 18 + `vector` + `pg_trgm` ran the backend regression and migrations; SQLite regression ran in the same suite | One intermittent PostgreSQL persistence test remains unresolved; 16 opt-in cases skipped; production/Supabase load and migration remain unverified |
| Browser | Full 27-case Playwright suite including agent tool display and KB-05 navigation scenarios | Hosted reverse-proxy disconnect behavior and live-provider cancellation |
| Contract-only | Authenticated product router and frozen Context snapshot contracts exercised with doubles | Persisted Context, Session, Evidence, Proposal, Tool Gateway, and product Knowledge/Retrieval authorization flows |

### Agent demo manual acceptance

1. In a PowerShell window from `<项目目录>\backend`, run `$env:FOLIO_APP_MODE='demo'; $env:FOLIO_AGENT_MODE='mock'; uv run --locked uvicorn folio.main:app --host 127.0.0.1 --port 8000`.
2. In a second window from `<项目目录>\frontend`, run `npm.cmd run dev -- --host 127.0.0.1 --port 5173`, then open `http://127.0.0.1:5173/`.
3. In the demo, submit an ordinary prompt and confirm an assistant text response appears.
4. Ask the Agent to read the sample note (for example, “读取示例笔记并概括第一段”). Confirm the chat shows the `read_sample_note` tool activity and the response cites the returned sample-note content/version.
5. To inspect cancellation, submit a request and click the composer Stop control immediately. The deterministic mock may finish before a human can click; the reliable cancellation evidence is the passing Core/FastAPI cancellation tests and the Playwright stream coverage. A controllably delayed manual demo mode is not implemented.
6. Stop both local processes with `Ctrl+C`. This demo uses the sample fixture and mock model; it does not access user Pages or call a paid provider.

### Workspace protection

Branch remains `main`; there is no staged change. The existing dirty files and prior KB/RET work remain present. `git diff --check` reported no whitespace errors. This closeout changed only this validation report; no commit, push, merge, Sync, or Archive was performed.

## Retrieval freshness prerequisite — 2026-11-28

The RET-01 source-revalidation discrepancy that previously gated any future Retrieval-backed Tool Gateway was fixed in the independent `revalidate-retrieval-source-consistency` Change. Its PostgreSQL regression suite covers concurrent edit, trash, permanent deletion, Workspace ownership change, final-snapshot retry and fail-closed retry exhaustion. The separate three-test real Ollama + isolated PostgreSQL run passed. Foundation's future Tool Gateway requirements remain: use an authorized Folio Retrieval service port and reject candidates whose current Revision differs from the run-frozen Revision. The intermittent PostgreSQL Job-claim test issue is tracked independently in `docs/defects/postgresql-index-job-claim-intermittent.md` and is not claimed fixed.

## Final OpenSpec closeout — 2026-11-28

- Agent Foundation main spec was synced to `openspec/specs/agent-foundation/spec.md`; its Change was archived at `openspec/changes/archive/2026-11-28-agent-foundation/`.
- Retrieval source-revalidation requirements were synced to `openspec/specs/knowledge-retrieval/spec.md`; its Change was archived at `openspec/changes/archive/2026-11-28-revalidate-retrieval-source-consistency/`.
- Final `openspec validate --all --strict`: **6 main specs passed, 0 failed**. `openspec list --json` reports no active Changes.
- The unrelated intermittent PostgreSQL Job-claim test remains open in `docs/defects/postgresql-index-job-claim-intermittent.md` and is not represented as fixed.
