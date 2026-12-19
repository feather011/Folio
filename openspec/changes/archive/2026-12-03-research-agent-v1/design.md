# Design

## Context

See `proposal.md` for motivation and `specs/research-agent/spec.md` for observable behavior. This design is grounded in the current repository as inspected on 2026-12-02:

- `backend/folio/agent_runtime/core_adapter.py` constructs the pinned Pydantic AI Core `Agent`, attaches the server-resolved `FunctionToolset`, structured output type, cancellation token, and request/tool limits. Core owns the model/tool loop.
- `backend/folio/agent_runtime/runtime_service.py` admits and executes a Run, assembles Context and Session basis, invokes Core, revalidates sources, and delegates the successful result to the existing atomic commit path.
- `context_engineering.py` resolves effective frozen sources, applies full-Focus budget checks, and registers formal/transient source identities in the Run Source Ledger.
- `tool_registry.py` independently registers keyword and semantic search according to the frozen policy; `tool_adapter.py` calls `RunToolGateway` and records returned source IDs. `run_tool_gateway.py` delegates authorization and current-version validation to business services.
- `source_ledger.py` records trusted Run-local formal identities and locators without source bodies. `final_output.py` resolves structured answer anchors to Evidence/Citation candidates. Existing Session commit, Evidence, Proposal, Retrieval, and event streaming services own persistence and authorization.
- `backend/folio/agent_runtime/product_stream.py` maps Core tool/text events to Folio's versioned NDJSON stream. `frontend/src/session-panel.tsx`, `agent-stream.ts`, `session-evidence.tsx`, and `proposal-review.tsx` provide the current Session, runtime activity, citation, and proposal surfaces.
- Dependencies are pinned in `backend/pyproject.toml`: `pydantic-ai==2.77.0`, `pydantic-ai-harness==0.77.0`. Research must use current Core and Folio seams; it must not assume a newer Core hook or introduce a second loop.

The current Runtime already has a Research mode identifier and Research's default keyword + semantic policy. That is a mode/policy baseline, not an implemented research planner or evidence-gap loop. RTM-01 completed 38/38 tasks and was accepted and authorized for closeout by the user on 2026-12-02. It is synced and archived at `../archive/2026-12-02-agent-runtime-v1/`. The archived CTX-01 report records 27/27, user acceptance and closeout. EVD-01 and PRP-01 archive directories exist, and RTM-01 task 0.1 records their user acceptance and separately authorized Sync/Archive. `docs/validation/agent-runtime-v1-report.md` records RTM-01 as awaiting user acceptance and closeout. The Context Delta header now exactly matches `Freeze source membership and formal Revisions in immutable snapshots`; its Modified requirement retains the original three source-freezing scenarios and adds complete Goal/Instructions freezing. This resolves the matching error without editing a main or archived spec. That prerequisite is now complete; post-archive strict validation passed 11/11 items.

## Goals / Non-Goals

**Goals:**

- Add a Folio-owned Research strategy that uses the existing Runtime execution, Source Ledger, Retrieval, exact reads, Evidence/Citation, Session, and Proposal contracts.
- Keep ResearchState and plan-review data ephemeral, bounded, and tied to one frozen Run basis.
- Make evidence-gap iteration observable through verified product events while withholding private reasoning.
- Exercise strategy decisions with deterministic Core TestModel cases and separately validate a real Postgres/Ollama/DeepSeek research run.

**Non-Goals:**

- Rebuild Pydantic AI's model, agent, or tool loop; create a second Agent runtime; add multi-agent delegation, checkpoints, a Research worker/queue, external web search, persistent Research tasks/state, or History summarization.
- Implement a general source manager, objective fact-checking/scoring engine, Claim graph, new Knowledge write API, Page creation Proposal, or Research-owned database schema.
- Change Editing or Curator behavior, Context refresh rules, Retrieval's current-only revision behavior, Run hard limits, or existing Session/Evidence/Proposal lifecycle rules.

## Decisions

### 1. Use one Core execution engine with a mode-specific Research strategy

Keep one Pydantic AI Core `Agent` per admitted Run. A Folio `ResearchStrategy` prepares research-specific instructions, a ResearchState value, output schema, and only the authorized Research tools; it does not implement an agent loop. Existing Editing and Curator continue using the shared Core construction with their current policy. Their modes do not become separate frameworks or agents with independent persistence.

The Research strategy can drive iterative work through Core's existing tool-call cycle: request retrieval for a dimension, inspect validated candidate references, read exact Pages as needed, update structured state, then continue searching or return a structured final result. Deterministic Folio functions enforce available methods, Scope, duplicate-query suppression, request/tool ceilings, source identity, and final output validity. Pydantic AI Core 2.77.0 remains responsible for model protocol, tool execution, output validation, streaming, and cancellation.

Installed-package inspection on 2026-12-02 confirms `pydantic-ai` 2.77.0 and `pydantic-ai-harness` 0.77.0. Concrete Core extension points under `backend/.venv/Lib/site-packages/pydantic_ai/` are:

| Existing public API and source | RSA use and limit |
|---|---|
| `FunctionToolset.tool` / `add_function`, `toolsets/function.py:242,661` | Register the approved Folio functions; use `RunContext.deps` to access the run-local strategy. Folio tool bodies recheck state before execution, including tools requested together in a model response. |
| `AbstractToolset.prepared`, `toolsets/abstract.py:328`, and `PreparedToolset.get_tools`, `toolsets/prepared.py:25` | Filter existing tool definitions by research stage before a model request. This hook cannot add or rename tools and is not a substitute for execution-time authorization/state checks. |
| `Agent.output_validator`, `agent/__init__.py:3032` | Validate structured report completeness, stop cause and Ledger IDs against actual ResearchState. A bounded `ModelRetry` may use Core's native validation loop only when resources permit; a hard authorization/fence/budget failure propagates. |
| Existing Folio `BudgetedModel.request` / `request_stream`, `backend/folio/agent_runtime/request_budget.py` | Apply full-request preflight, source revalidation and provider usage calibration on the native Core execution path. Research adds reservation checks at this boundary, without replacing the Core loop. |

Read-only source hashes for this inspection: `agent/__init__.py` SHA256 `8d6b120155a4afd89481831828506f4d986c95068da4b8298a6545f30ab1ab7b`; `toolsets/function.py` `5bebf21d6c88c4eb279d75307cd48663edbcdf29fd714f6e6222408c4a6937df`; `toolsets/prepared.py` `40d721614cf5e40cb729687c8f6288da170a6474c81b3939c34f76b45b6acdc2`. These are API/source verification, not executed Research strategy tests. No `history_processors` hook or additional agent loop is assumed; Harness remains opt-in under the existing capability whitelist.

**Alternative rejected:** a Folio-written `while` loop around model calls would duplicate Core's loop and risk divergent tool, event, cancellation, and budget semantics. A LangGraph/GPT Researcher/PaperQA runtime dependency would introduce a second orchestration framework and incompatible persistence/authorization assumptions.

### 2. Treat plan review as bounded Run preparation, not a leased Run

Plan preparation is a separate bounded request that uses the authenticated Session basis and creates an ephemeral plan preview. It does not create a Run row, append Session history, or hold the Session's single-active-Run lease while the user reviews. The server returns a plan handle bound to owner, Workspace, Session, mode, Context Snapshot identity/fingerprint, Session basis/config versions, effective search policy, and expiry. The user may confirm, edit allowed plan fields, or skip display; all choices then start a normal Run with a frozen plan input or an internal plan. A skip is not equivalent to turning off analysis.

Before Run admission, the server rechecks authorization, plan expiry, and the frozen basis. Any material change invalidates the preview and requires regeneration; it never silently adopts new Context/Session data. A lost process or expired handle simply requires re-preparation. Plan review is not durable Session history; the successful result and its normal Turn basis remain durable under SES-01.

The pinned Core model may be used for the preparation call, but this is not a new Run lifecycle state. Apply should use the repository's existing model factory, request budget, approved mode, and safe error mapping. The preview payload must have bounded dimensions, text, and lifetime.

### 3. Apply the confirmed plan-trigger priority and bounded preview

The policy is ordered and deterministic around user intent: (1) an explicit request to see/prepare a plan requires a preview; (2) an explicit request to answer/execute directly skips preview; (3) obviously simple, single-focus questions run directly; (4) obviously complex multi-part/comparison/report requests receive a preview; (5) only ambiguous cases invoke one bounded structured classifier. The classifier returns a typed `simple` or `complex` decision and, when complex, a bounded plan; it is not retried. If classification fails or is invalid, Folio presents a safe choice to run directly or prepare a plan, without treating the failure as a Run or silently guessing. The plan schema is `goal`, ordered `dimensions` (each with a question/objective), and expected deliverable; it contains no private reasoning or numeric confidence promises.

Plan preparation and preview are bounded and ephemeral. The server sets a ten-minute expiry from its own clock and binds the opaque handle to owner, Workspace, Session, original user request, mode, Context Snapshot ID/fingerprint, Session history/source configuration versions, effective SearchPolicy, complete plan/version, and expiry. Confirm, edit, and skip requests validate ownership and all bindings. Replaying a handle for another request or Session, tampering with plan content, using another owner's handle, or using an expired handle is rejected. Confirmation is idempotent and cannot admit duplicate Runs. Failed Run admission does not consume an otherwise valid plan. Admission atomically revalidates the frozen Context/Session basis, authorization and active-Run constraint. Preparation has request, token, concurrency and time bounds; it never creates a Run, takes a Run lease, appends history, or waits indefinitely for review. A material basis change invalidates the preview and asks for regeneration.

### 4. Keep ResearchState as a validated, in-memory value

Use a framework-independent Folio value object owned by the Research strategy and carried only for the Run. It contains:

- goal and expected deliverable;
- ordered dimension IDs, objectives and whether each is required;
- per-dimension status such as `unsearched`, `partial`, `covered`, `conflicted`, or `unsupported`;
- verified Source Ledger IDs and actual retrieval/read operation IDs associated with each dimension;
- normalized search-intent fingerprints and actual result identities, without a durable raw-query history;
- unresolved gaps, conflict references, newly discovered dimensions, remaining exploration resources, current stage, and stop cause.

All source IDs must resolve through the live Ledger. The LLM may propose dimensions, relevance, coverage/quality assessments, agreement/conflicts, gaps, next searches, and synthesis. Deterministic Folio code validates state shape and legal transitions, whether operations actually ran, source identity/version/current authorization, allowed search method, scope, deduplication, resource bounds, stop conditions, and final output. Unsearched required dimensions cannot be marked complete; source counts alone never establish adequacy. A discovered dimension is admitted only when relevant to the original goal and within frozen scope and remaining budget. State must drive which tools may run next and what the final report says; it is not merely prompt/UI decoration. An invalid model update cannot create a search, source, evidence item, or progress event.

**Alternative rejected:** a persistent Research job/task model is unnecessary for a synchronous Runtime V1 Run, adds migration and resume semantics that the product excluded, and risks persisting sensitive query/state material.

### 5. Reuse the independent Retrieval methods and exact read gateway

Research uses existing server-registered `search_keywords`, `search_semantic`, `browse_knowledge_tree`, and `read_page` tools. It may ask for targeted queries by dimension, but it cannot call `RetrievalApplicationService`, SQL, or a data source directly. Tool availability is the already frozen SearchPolicy: disabled methods are absent from the Toolset and cannot be reached through a fallback. Full Focus and Session overrides remain governed by Context/Session services.

RET-01 remains current-revision-only. If a frozen/current Revision mismatch affects a retrieval request, the existing Gateway rejects the entire request without returning a partially mixed candidate set. Research cannot substitute a newer Revision or turn denied candidates into evidence. Exact historical reads retain their separate CTX contract. A separately valid operation must still satisfy frozen scope and source checks; permission loss follows Runtime's fail-closed semantics. Before each provider request and at final commit, Runtime source revalidation remains authoritative.

### 6. Reserve a complete synthesis request and distinguish soft stops from Runtime failures

Reuse Runtime's trusted tokenizer/request preflight, `RequestBudget`, and hard limits. Track exploration and synthesis separately. Before every exploration request, preflight the full effective request (instructions, Focus, history, current request, tool schemas, prior Tool Calls and complete results, protocol overhead and output reserve), provider request-count ceiling, remaining time, and any configured output budget. Keep enough request, input-context, output, tool/protocol and wall-clock capacity for at least one final synthesis request. If synthesis cannot still fit, do not dispatch another exploration request. Once synthesis starts, no new search is permitted. These are fail-closed checks based on the trusted estimator and provider limits already available in Runtime; if reliable capacity cannot be established, fail before provider dispatch rather than pretend the reserved report can fit.

Soft research stops—adequate assessed evidence, no effective new sources, exhausted authorized scope, or the Research exploration allowance—permit a complete or explicitly partial report if the reserved synthesis request can run. Runtime hard request/token/time limits, an actual insufficient budget, provider exception, authorization/source invalidation, fence loss, or cancellation remain failed/cancelled Run outcomes; they must not be disguised as a successful partial report. The model's evidence assessment remains a qualified judgment, not objective fact verification.

### 7. Produce a structured brief, then resolve citations only from the Source Ledger

Reuse the existing `StructuredAnswer` / `AnswerCitation` contract for inline anchors where sufficient; extend or wrap it with a Research result shape for dimension findings, conflict pairs, gaps, and stop metadata without changing Evidence identity. The report has a concise conclusion, dimension-grouped findings, citations, conflicts, and gaps. Simple questions may return a direct concise answer rather than a report template. The final-output adapter validates every citation against the Ledger and maps it to the existing Evidence/Citation candidates; model-generated reference numbers are never identities.

Keep claim wording honest: source-supported statements carry citations; cross-source synthesis is labeled as inference; contradictory source claims are presented together; uncovered dimensions remain explicit. No raw source body is copied into durable Evidence or citation rows.

### 8. Keep saving on one user-authorized Editing path

The successful Research Run commits its report and eligible Citation/Evidence candidates through SES-01's caller-owned transaction; by default the report stays in Session. To save it, the user explicitly invokes Save, selects an authorized existing Page, and starts a separate Editing Run. That Editing Run must reconstruct the requested material from eligible Session report content and re-read/revalidate every formal source required by its provenance against current authorization and exact source identity; the selected target and its base Revision are also revalidated. Only that Editing Run may produce a complete-body PRP-01 Proposal, which remains pending for user review. If the report or any derived content cannot be safely tied to and reconstructed from eligible formal sources, reject Proposal preparation. Research mode has no Proposal tool and cannot elevate its own privileges. No direct Proposal persistence, Page creation, auto-accept, or alternate Proposal-preparation Research Run is allowed.

The current `agent-governance` spec says an Agent proposal may “create or change” one page, while PRP-01 correctly requires an existing Page. This change includes a complete Modified delta narrowing the governance wording to existing Pages, aligning it with PRP-01 and the user's confirmed save boundary.

### 9. Add truthful progress events to the existing Folio stream

Extend the versioned Folio event adapter with allowlisted events such as plan-ready/invalidated, dimension-status, search-started/completed, source-read, conflict-found, and research-stopped. Emit only after the corresponding action/state validation. Events carry opaque source/citation IDs and safe display summaries; no chain-of-thought, raw tool output, unauthorized title/path, or fabricated coverage percentage. Uncommitted final text remains provisional until the existing durable success event.

The Session UI renders those actual events as a compact plan review and research activity list, then the final cited brief, conflicts, gaps, and explicit save-to-existing-Page action. Save launches a separate Editing Run. This does not redesign the three-pane workspace.

## Architecture and Runtime Flow

```mermaid
flowchart TD
  UI[Session UI] --> Prep[Research Plan Preparation]
  Prep -->|bound preview handle| UI
  UI -->|confirm / edit / skip| API[Authenticated Run API]
  API --> RM[Run Manager + frozen Session basis]
  RM --> CE[Context Engineering + Source Ledger]
  CE --> RS[Research Strategy + in-memory ResearchState]
  RS --> CORE[Pydantic AI Core Agent loop]
  CORE --> TA[Allowlisted Folio tool adapter]
  TA --> GW[Run Tool Gateway]
  GW --> RET[Keyword / Semantic Retrieval]
  GW --> READ[Exact frozen Revision read]
  RET --> LEDGER[Verified source IDs / locators]
  READ --> LEDGER
  LEDGER --> RS
  RS --> OUT[Structured brief + validated citations]
  OUT --> COMMIT[Existing atomic Run / Turn / Evidence / Citation commit]
  UI <-->|Folio NDJSON safe progress + terminal status| CORE
  COMMIT --> UI
  UI -->|successful report / explicit save / existing Page| EDIT[Separate Editing Run admission]
  EDIT --> CHECK[Revalidate complete report provenance and target Revision]
  CHECK --> ECORE[Existing Editing Core execution and candidate tool]
  ECORE --> ECOMMIT[Atomic successful Editing Turn and Proposal commit]
  ECOMMIT --> REVIEW[User reviews full-body Proposal]
  REVIEW -->|accept with Revision CAS| KNOWLEDGE[Existing Knowledge save transaction]
```

The planning request is bounded and separate from the active Run lease. Run admission repeats the basis/authorization check before attaching the preview's plan. Tool calls and the final commit retain existing fence and authorization checks.

## Mature Project References

These are design references, not dependencies or product contracts:

- [PaperQA2 README — algorithm](https://github.com/Future-House/paper-qa/blob/main/README.md#paperqa2-algorithm) describes candidate search, evidence gathering/ranking/relevance assessment, then answer generation. Folio borrows the staged evidence-first shape, but uses Folio Page/Revision sources, its existing retrieval methods, and Ledger-backed citations rather than importing PaperQA's scientific-paper ingestion or retrieval stack.
- [PaperQA2 agent entry point](https://github.com/Future-House/paper-qa/blob/main/src/paperqa/agents/main.py) and [tool implementations](https://github.com/Future-House/paper-qa/blob/main/src/paperqa/agents/tools.py) ground the separation between an agent's orchestration and concrete evidence-gathering tools. Folio retains Pydantic AI Core's loop and does not copy PaperQA's LDP rollout or tool framework.
- [GPT Researcher orchestrator](https://github.com/assafelovic/gpt-researcher/blob/main/gpt_researcher/agent.py), [ResearchConductor](https://github.com/assafelovic/gpt-researcher/blob/main/gpt_researcher/skills/researcher.py), and [deep-research skill](https://github.com/assafelovic/gpt-researcher/blob/main/gpt_researcher/skills/deep_research.py) show distinct planning, source curation, research, and report stages plus bounded progress concepts. Folio borrows stage visibility and dimension-oriented planning only; web retrievers, URL scraping, cost tracking, and its orchestration framework are excluded.
- [Open Notebook architecture](https://github.com/lfnovo/open-notebook/blob/main/docs/7-DEVELOPMENT/architecture.md) separates Source/Note domain data from chat and describes its Ask graph as search strategy → per-search answers → final answer, while keeping source-processing commands separate. Folio borrows clear source-vs-output boundaries and user-visible stages, not SurrealDB, LangGraph, its worker queue, or persistent external-source ingestion.

The cited GitHub files are upstream primary sources inspected on 2026-12-02. Upstream `main` can move; before Apply, implementation should pin/record the exact commit used for any detailed code-level comparison.

## Risks / Trade-offs

- [Complexity misclassification/classifier outage] → Honor explicit user intent and obvious cases first; invoke one bounded classifier only for ambiguous requests, then present a safe user choice on classifier failure without retrying.
- [LLM adequacy judgment is subjective] → Use qualitative per-dimension assessment, explicit uncertainty/conflicts/gaps, Ledger-backed sources, and deterministic ceilings; do not present it as fact verification.
- [Research iterations can consume the Run budget] → Reserve final synthesis capacity and test boundary outcomes; Runtime hard limits still fail normally.
- [Context or authorization changes during research] → Reuse Runtime preflight, exact frozen reads, current-only Retrieval refusal, and final source revalidation; fail closed when the whole safe context cannot be rebuilt.
- [Citations can be structurally valid but weakly support prose] → Require structured anchors tied to real source IDs and test against evidence-rich, missing-evidence, and conflict fixtures; the model's support assessment remains non-objective.
- [Proposal save is narrower than “save a report”] → PRP-01 changes one existing Page only. Keep the report in Session when the user has no eligible target; do not create Pages implicitly.
- [Prerequisite closeout] → The Context Delta matching error has been repaired in the active RTM Change while retaining all source-freezing scenarios. The user has now authorized and completed RTM closeout; task 1.1 is complete.

## Migration Plan

No Research-specific durable table is proposed. If approved, first implement and verify the Run strategy/event and UI contracts with SQLite and isolated PostgreSQL; use ephemeral plan handles and ResearchState only. Any later decision to persist plans or resumable Research work requires a separate design and migration. No data migration is needed for the proposed V1 design.

## Confirmed Decisions and Remaining Boundaries

The user's 2026-12-02 attached task brief, `RSA-01 · 规格修订与连续 Apply`, is the decision source. The five confirmed constraints are: (1) ordered hybrid task classification, with one bounded classifier only for ambiguity; (2) ten-minute, server-bound ephemeral plan review and atomic revalidation at admission; (3) Core owns the loop while ResearchState deterministically controls actual tools and output; (4) exploration reserves complete synthesis capacity, preserving Runtime hard-failure semantics; (5) saving uses only a separate user-authorized Editing Run and reviewed Proposal for an existing Page. These are confirmed constraints, not open questions.

The revised implementation list contains 30 tasks. Each requires its specified implementation and test evidence before its checkbox can be completed. Read-only inspection or a passing OpenSpec validator does not satisfy implementation tasks.

## Requirement-to-Task Coverage

| Requirement | Implementation and acceptance tasks |
|---|---|
| Research only the authorized Folio Knowledge Base | 1.3, 3.3, 4.1, 5.5, 6.5, 7.1, 7.3 |
| Select plan review according to confirmed priority | 1.2, 2.1, 2.3–2.4, 6.2, 6.4–6.5 |
| Bind a plan to its frozen run basis | 1.3, 2.1–2.4, 6.2, 6.5 |
| Maintain a validated Run-scoped ResearchState | 3.1–3.2, 3.4, 4.2–4.4, 5.1–5.2, 7.1, 7.3 |
| Iterate retrieval according to evidence gaps | 4.1–4.5, 5.1–5.2, 6.5, 7.3 |
| Respect explicit independent search capabilities | 3.3–3.4, 4.1, 6.4–6.5 |
| Validate evidence and citations against trusted runtime records | 4.2, 5.3, 5.5, 6.5, 7.3 |
| Stop research with an explicit outcome | 3.1–3.2, 4.5, 5.1, 5.5, 6.4–6.5, 7.3 |
| Separate source facts, inference, uncertainty, and gaps | 4.3–4.4, 5.2, 6.3–6.5, 7.3 |
| Save research results only through a separate Editing Run | 3.3, 5.4–5.5, 6.3–6.5 |
| Show truthful Research progress in the Session interface | 4.2, 6.1–6.5 |
| Governance: Review one page per knowledge proposal | 5.4–5.5, 6.3–6.5 |
| Governance: Separate Research read permission from Editing proposal permission | 3.3, 5.4–5.5, 6.3–6.5 |

Task 1.1 is the blocking prerequisite. Tasks 7.1–7.4 reconcile all scenarios with actual test evidence. This table expresses planned coverage, not test execution or implementation completion.

No product decision remains open for this Change. Numeric per-run limits remain engineering defaults derived from existing Runtime ceilings and are validated in Apply; this does not relax any hard Runtime budget.
