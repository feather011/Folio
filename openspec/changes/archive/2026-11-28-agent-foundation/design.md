# Design

## Context

See `proposal.md` for motivation. Folio is currently a Python 3.12/FastAPI modular monolith. Its demo runner in `backend/folio/agent.py` uses `openai-agents==0.25.0`, streams Folio-specific NDJSON, and exposes one sample-note read tool. The existing application already owns auth, Knowledge Base services, PostgreSQL Retrieval V1, and an independent retrieval Worker. There is no separate Agent domain package or prior Agent handoff document in the repository; `docs/architecture/overview.md` and `docs/architecture/technology-decisions.md` still describe the earlier OpenAI Agents SDK proposal and must be reconciled during Apply.

The configured runtime is Python `>=3.12,<3.13`. PyPI currently publishes `pydantic-ai==2.77.0` and `pydantic-ai-harness==0.77.0`; both declare Python `>=3.11`. Harness 0.77.0 pins `pydantic-ai-slim==2.77.0`, so this exact pair is metadata-compatible with Folio's Python baseline. Official Core documentation exposes typed `Agent`, `RunContext[Deps]`, registered tools, `run_stream()` / `run_stream_events()`, and serializable message history. Official Harness documentation describes an SDK composed of opt-in capabilities attached through `Agent(capabilities=[...])`, rather than a single mandatory runtime. This is documentation and package-metadata verification; the pair is not installed or exercised in this proposal phase.

## Goals / Non-Goals

**Goals:**

- Define a small Folio-owned Agent runtime and application-service boundary that can be implemented inside the existing backend modular monolith.
- Replace only the demo runner integration in the Foundation Apply; preserve its current API behavior until an adapter migration is tested.
- Keep future Context, Session, Evidence, Proposal, Run/Tool Gateway, Context Engineering, Research Assistant, Editing/Curator, and V1 acceptance work in the approved sequence.
- Make the six approved global decisions hard constraints for those later modules.
- Describe Retrieval reuse without allowing Agent code to call retrieval HTTP endpoints internally or access retrieval tables directly.

**Non-Goals:**

- Implement Context/Session/Evidence/Proposal persistence or a complete research assistant.
- Add Retrieval tools before its final source revalidation gap is fixed and tested.
- Add Agent frontend features, change the existing Knowledge Base schema, or introduce a durable execution platform.
- Adopt Harness Coder/Researcher as Folio products or enable file, shell, memory, delegation, web, or external integration capabilities by default.

## Decisions

### 1. Preserve the modular monolith and add a narrow Agent package

Add `backend/folio/agent_runtime/` for framework-facing runtime composition and Folio-owned cross-domain contracts. Keep route handlers in `main.py` or a small router module; application services remain the only place that validates the authenticated owner, Workspace, Context, and transaction. Domain modules to be added in later stages own their data and service interfaces. Avoid an internal HTTP call from one Folio service to another.

The dependency direction is:

```mermaid
flowchart TD
  API[FastAPI routes / authenticated principal]
  App[Agent application service]
  Contracts[Folio Agent contracts]
  Adapter[Pydantic AI Core adapter]
  Capabilities[Opt-in Pydantic AI Harness capabilities]
  Domain[Context / Session / Evidence / Proposal services]
  Knowledge[Knowledge and Retrieval application services]
  DB[(SQLAlchemy / PostgreSQL)]

  API --> App
  App --> Contracts
  App --> Adapter
  Adapter --> Contracts
  Adapter --> Capabilities
  Adapter --> Domain
  Domain --> Knowledge
  Knowledge --> DB
```

Framework code may depend on Folio contracts and narrow service ports. Domain services must not import Pydantic AI or Harness types. The model receives tool schemas, not database sessions, ORM objects, auth tokens, or unrestricted service containers. Neither `RunContext` typing nor a restricted dependency object is a process or security sandbox: in-process Framework and Capability code runs with the application's operating-system privileges. Folio's service layer remains the authorization boundary.

### 2. Use Core as the execution primitive and Harness as an allowlisted capability library

The direct dependencies are `pydantic-ai==2.77.0` and `pydantic-ai-harness==0.77.0`. Harness 0.77.0 itself pins Core's slim distribution to 2.77.0; both support Python 3.12. Keep the pair exact in `pyproject.toml` and `uv.lock` during Apply and record the resolved dependency tree. Do not install broad optional extras unless a selected capability requires them.

Core owns the typed model loop, provider interface, tool registration, structured outputs, cancellation, and streaming primitives. The Core adapter constructs an `Agent` with a Folio-defined dependency object, registers only the tools allowed for that run, invokes asynchronous run/stream APIs, and maps Core events into Folio events.

Harness owns reusable capability implementations. Folio attaches a capability only when it has been reviewed and allowlisted server-side for the selected mode. A client or model may not choose an arbitrary import path, capability class, provider, or configuration. Review each allowlisted capability's persistence, permissions, external services, and failure modes. Foundation does not turn on Harness memory, plan, sub-agent, web, filesystem, shell, durable-execution, or ready-made Researcher/Coder behavior by default. The optional research plan remains a later product behavior; a plan capability must not make a plan mandatory.

### 3. Folio owns request identity, Context snapshots, data, and writes

For product Agent runs, the authenticated FastAPI dependency resolves actor identity. The application service validates the owning Workspace and Context and creates a run input that carries a frozen Context selection and, for each formal Page, the latest saved revision visible at run creation. A run keeps that selection and revision set stable; any formal source read rechecks current actor authorization and explicit membership. Permission revocation therefore denies a read even when the run's initial snapshot included the source. The existing `app_mode="demo"` route is an isolated sample-only experience; its trusted dependency is a fixed sample-note fixture, not an anonymous path to Workspace services.

The Folio dependency object passed to Core contains identifiers and narrow service ports, not SQLAlchemy `Session`. Tool implementations call Folio application services; each service applies current authorization and uses its own defined transaction boundary. Framework history/session stores are not authoritative for Folio sessions, evidence retention, approval records, or Knowledge Base content.

This preserves the approved global rules: run-level Context freeze with explicit refresh; optional research plan; persist only evidence the user retains or cites; one Page per proposal accepted or rejected as a whole; knowledge maintenance begins from a user action; mode is recommended automatically but a user's explicit supported choice wins. Evidence, proposal, research-plan, and curator persistence semantics are implemented only in their later domain stages.

### 4. Normalize the existing FastAPI stream at the adapter boundary

Keep the browser-facing transport as newline-delimited JSON over FastAPI `StreamingResponse` for compatibility with the current demo and assistant-ui LocalRuntime. Define Folio-owned event envelopes with `schema_version`, `run_id`, monotonically increasing per-run `sequence`, `type`, and a typed payload. Initial event kinds cover text delta, tool started, tool completed, run completed, run failed, and run cancelled. Framework event objects and raw internal exceptions are never serialized to the client. Cancellation propagates from the request disconnect/abort signal into Core's run cancellation path.

The existing demo already emits unversioned frames (`text-delta`, `tool-call`, `tool-result`, `done`, `error`). Apply must update its adapter and frontend parser atomically, keep assistant-ui integration stable, and test partial/malformed frames and terminal-event handling. This is a demo transport migration, not a public multi-client protocol commitment.

### 5. Keep model/mode policy separate from agent definitions

An application-level mode registry exposes only modes registered by an approved domain module. A recommendation policy selects from that registry using request intent and enabled capabilities; an explicit supported mode supplied by the user is authoritative for the run. If the selected mode is unavailable, return a clear availability error rather than silently selecting a different mode.

The global rule is settled, but the actual initial mode taxonomy, recommendation criteria, and UI selection affordance are not specified in `product-brief.md`. They remain pending for the later Run/Research Assistant design; this Foundation defines only the registry/selection contract and must not invent user-visible mode names.

### 6. Reuse Retrieval through a Folio service port, gated on source freshness

Current Retrieval is implemented as `retrieval_router()` plus `_resolve_scope()` / `_search()` helpers in `backend/folio/retrieval_api.py`; it is not yet a separately reusable application service. The future Tool Gateway must call an internal authorized Retrieval application-service interface with the authenticated actor and a server-derived Page allowlist. It must not call Folio's own HTTP route, access index tables, or trust model-supplied Workspace/Page/Generation identifiers.

The archived RET-01 requirement “Revalidate sources before returning candidates” is repaired and verified by the independent `revalidate-retrieval-source-consistency` change. Retrieval now performs provider I/O outside its database transactions, then re-resolves authorization, current Page state and index coverage under a fresh locked `REPEATABLE READ` response snapshot, with a bounded retry. PostgreSQL tests cover edits, trash, permanent deletion, Workspace ownership changes, and final-snapshot conflicts. This closes the stale-snapshot prerequisite identified during Foundation design.

The future Tool Gateway still must use an internal authorized Retrieval application-service interface with the authenticated actor and a server-derived Page allowlist. It must not call Folio's own HTTP route, access index tables, or trust model-supplied Workspace/Page/Generation identifiers. Retrieval is currently implemented as `retrieval_router()` plus `_resolve_scope()` / `_search()` helpers in `backend/folio/retrieval_api.py`; extracting a reusable application-service port remains future work. The Gateway must independently compare every returned Page Revision with the run-frozen Revision and fail closed on mismatch; RET's source revalidation does not replace the run-level frozen-context check.

#### Run-frozen Page Revision versus current-only Retrieval

A Context run snapshot records the Page Revision current and authorized when the run starts. RET-01 Retrieval V1 serves only the current effective Revision's active Generation and does not index historical Revisions. These contracts are compatible only when the run's frozen Revision still equals the authorized current Revision at the Tool Gateway's Retrieval call.

The later Tool Gateway SHALL compare the frozen Revision reference with the current authorized Page Revision before calling Retrieval. If they differ, it fails the Retrieval operation with a stale-snapshot outcome and exposes no candidate from either the old or newer Revision; it does not fall through to a newer index, silently omit the changed Page, or query a historical vector. The user must explicitly refresh the Context and start a new run. The same fail-closed behavior applies when the Page is no longer active or its access has been revoked. A direct source-read tool may read the exact frozen Revision only through an authorized Knowledge service that explicitly supports that immutable Revision; this does not create historical vector indexing. No such direct historical-read capability is claimed by Foundation.

If RET-01's own bounded source-revalidation retry observes a newer Revision during an Agent retrieval call, the Tool Gateway must still compare every returned candidate revision with the run's frozen Revision and discard the entire result on mismatch. RET's standalone freshness guarantee and the Agent run's frozen-snapshot guarantee are separate checks.

The Tool Gateway treats one Retrieval call over a frozen Page set as all-or-nothing. This avoids presenting partial results as if the full frozen Context had been searched. Retrieval's own final source revalidation is an additional independent guard; a matching revision at call start does not waive revalidation before candidate return.

### 7. Persistence and worker boundary

Foundation defines contracts and an in-process run adapter only. Context/Session/Evidence/Proposal data models and asynchronous long-run execution belong to later approved slices. The independent Retrieval Worker remains separate and is not reused as an Agent worker. If a later run requires durable background execution, its storage/lease design must be proposed with the Run domain; Pydantic AI or Harness history persistence must not be mistaken for a Folio run record.

### 8. Use reference projects as product/design input, not runtime dependencies

Claudian, Open Notebook, PaperQA2, GPT Researcher, and Nimbalyst remain design references for later product and workflow decisions. They do not replace the selected Core/Harness pair, Folio's service boundaries, or the confirmed six global decisions. Foundation will not copy their application architectures or introduce them as dependencies.

### 9. Verified framework facts and limits

- The PyPI distributions are named `pydantic-ai` and `pydantic-ai-harness`; the project-facing shorthand “Core” means the Pydantic AI framework package. Harness 0.77.0 declares `pydantic-ai-slim==2.77.0` and both support Python 3.11+, which includes Folio's Python 3.12 runtime.
- The documented Core APIs include `Agent`, typed `RunContext[Deps]`, `@agent.tool`, `run_stream()` and `run_stream_events()`; message history can be validated/serialized with `ModelMessagesTypeAdapter`.
- Harness exposes reusable capabilities composed on `Agent(capabilities=[...])`. Its 0.x policy permits API changes between minor versions; the exact pair must stay pinned and upgrades require explicit contract tests. Foundation can exercise one safe test-only capability such as `ToolBudgets`; it does not define production tool limits.
- These facts were checked against official Pydantic AI documentation and PyPI release metadata. No packages were installed and no live model/provider request was made during Propose.

Official references:

- [Pydantic AI Agent and streaming API](https://pydantic.dev/docs/ai/core-concepts/agent/)
- [Pydantic AI function tools](https://pydantic.dev/docs/ai/tools-toolsets/tools/)
- [Pydantic AI message history](https://pydantic.dev/docs/ai/core-concepts/message-history/)
- [Pydantic AI Harness overview and composition](https://pydantic.dev/docs/ai/harness/)
- [Harness ToolBudgets capability](https://pydantic.dev/docs/ai/harness/tool-budgets/)
- [Core 2.77.0 release](https://pypi.org/project/pydantic-ai/2.77.0/)
- [Harness 0.77.0 release](https://pypi.org/project/pydantic-ai-harness/0.77.0/)

## Risks / Trade-offs

- [Harness 0.x minor releases may change APIs] → Pin the exact reviewed pair, update the lockfile atomically, isolate capability imports behind the adapter, and add contract tests before upgrades.
- [Harness package includes many optional capabilities with external dependencies] → Install only the base package and explicitly selected extras; default to no unreviewed capabilities.
- [The current demo uses a different SDK and event format] → Keep a compatibility test around the route and UI parser and switch the adapter in one tested change.
- [A frozen selection can outlive current permission] → Reauthorize every read and suppress source content after revocation; do not equate snapshot membership with ongoing permission.
- [Tool Gateway might mix a run-frozen Revision with Retrieval's current-only index] → Before exposing candidates to a run, validate each authorized current Revision against the frozen Revision; on mismatch return no candidates and require an explicit Context refresh/new run. The independent RET source-revalidation fix is implemented, but this run-level check remains future Tool Gateway work.
- [Mode taxonomy is unsettled] → Keep mode IDs registry-driven and defer labels/recommendation criteria to Run/Research Assistant design.

## Migration Plan

1. Verify and pin the Core/Harness pair and update only the backend dependency lock.
2. Add Folio Agent runtime contracts and adapters without changing Knowledge Base persistence.
3. Migrate the one-note demo runner from OpenAI Agents SDK to Core, mapping events into the Folio stream contract; keep existing UI behavior and mock coverage.
4. Run existing backend/frontend tests and Agent adapter tests; do not invoke live paid models unless separately authorized.
5. Remove `openai-agents` only after no production module or test imports it and the demo replacement passes.
6. Update architecture/technology decision docs to describe the approved Core/Harness boundary. No database migration or real-user data migration is required for Foundation.

Rollback is a code/dependency rollback to the prior demo runner; no database rollback is needed. Keep the old package until the new adapter and stream contract are accepted in tests, then remove it in the same Apply change.

## Architecture Review Materials

### Locked-version source/package verification

The exact release wheels were downloaded from PyPI's release metadata and inspected without installation:

| Distribution | Version | SHA-256 | Source entry points inspected |
| --- | --- | --- | --- |
| `pydantic-ai-slim` | `2.77.0` | `83642b33f343a4ee170cb986336226d18ab0b0da37581d76f8169b2c10e32a9d` | `pydantic_ai/agent/__init__.py` (`Agent`, line 559); `pydantic_ai/agent/abstract.py` (`AbstractAgent`, `run_stream`, `run_stream_events`); `pydantic_ai/capabilities/abstract.py` (`AbstractCapability`, `for_run`, lifecycle hooks and tool wrapper); `pydantic_ai/tools.py` (`Tool`) |
| `pydantic-ai-harness` | `0.77.0` | `3242b72e08ff454c4426ef0830e225246ab2c1141c36096516dc17f792239bc0` | `pydantic_ai_harness/tool_budgets/_capability.py` (`ToolBudgets`, `for_run`, `wrap_tool_execute`); wheel `METADATA` pins `pydantic-ai-slim==2.77.0` |

In Core 2.77.0, `Agent` is the public construction point; `AbstractAgent.run_stream()` and `.run_stream_events()` execute an asynchronous run and emit typed events. `AbstractCapability` defines `for_run`, `before_run`, `after_run`, `on_run_error`, and `wrap_tool_execute`. The Agent runtime calls the run hooks around the run body and capability wrappers around tool execution. Harness 0.77.0 `ToolBudgets.for_run()` returns run-scoped state, and `wrap_tool_execute()` intercepts tool calls. Capability composition is lifecycle composition inside the same process, not isolation. Package inspection proves the pinned API surface and dependency pair, not live provider behavior.

Official reference pages and exact releases:

- [Core Agent and streaming API](https://pydantic.dev/docs/ai/core-concepts/agent/)
- [Core function tools](https://pydantic.dev/docs/ai/tools-toolsets/tools/)
- [Core message history](https://pydantic.dev/docs/ai/core-concepts/message-history/)
- [Harness composition](https://pydantic.dev/docs/ai/harness/)
- [Harness ToolBudgets](https://pydantic.dev/docs/ai/harness/tool-budgets/)
- [Core 2.77.0 release metadata](https://pypi.org/project/pydantic-ai/2.77.0/)
- [Harness 0.77.0 release metadata](https://pypi.org/project/pydantic-ai-harness/0.77.0/)

### Core execution architecture

```mermaid
flowchart LR
  Caller[Folio runtime adapter] --> Agent[Agent: typed deps, tools, output, capabilities]
  Agent --> Run[run / run_stream / run_stream_events]
  Run --> Graph[Core run graph]
  Graph --> Model[Configured model/provider]
  Model -->|response / tool calls| Graph
  Graph --> Tools[Registered Tool / toolsets]
  Tools -->|RunContext deps| Service[Folio narrow service ports]
  Service --> Graph
  Graph --> Result[Run result / stream events / message history]
  Result --> Adapter[Folio event translator]
```

### Harness Capability extension and lifecycle

```mermaid
sequenceDiagram
  participant F as Folio capability allowlist
  participant A as Core Agent
  participant C as Core run
  participant H as Approved Harness capability
  participant T as Folio tool
  F->>A: Attach approved capability set on server
  Note over F,A: Client/model cannot supply classes or imports
  A->>C: run(deps=FolioRunDeps, capabilities=allowlisted set)
  C->>H: for_run(ctx), create run-scoped instance/state
  C->>H: before_run(ctx)
  loop model and tool steps
    C->>H: lifecycle hook / tool wrapper
    C->>T: execute with typed RunContext
    T->>F: call assigned Folio business-service port
    F->>F: recheck actor, Workspace and source scope
    F-->>T: authorized result or denial
  end
  alt success
    C->>H: after_run(ctx, result)
  else run error
    C->>H: on_run_error(ctx, error)
  end
  Note over H,F: same-process capability code is not a sandbox
```

Core supports Agent-level and per-run capability registration. Folio only resolves capability IDs through a server-side allowlist; model tool arguments cannot select Python classes. Per-run lifecycle hooks do not confer data permission. Any service port held by a capability still reauthorizes each sensitive call.

### Folio module dependency graph and runtime call sequence

```mermaid
flowchart TD
  HTTP[FastAPI route + authenticated principal] --> RunSvc[Agent Run application service]
  RunSvc --> ContextSvc[Context service - later]
  RunSvc --> SessionSvc[Session service - later]
  RunSvc --> Policy[Mode and capability allowlist]
  RunSvc --> Runtime[Core runtime adapter]
  Runtime --> Core[Pydantic AI Core]
  Runtime --> Harness[Approved Harness capabilities]
  Core --> Tools[Registered Agent tools]
  Tools --> Gateway[Tool Gateway - later]
  Gateway --> ContextSvc
  Gateway --> Knowledge[Knowledge application services]
  Gateway --> Retrieval[Retrieval service - after RET freshness fix]
  Gateway --> Evidence[Evidence service - later]
  ContextSvc --> Knowledge
  SessionSvc --> DB[(SQLAlchemy / PostgreSQL)]
  Knowledge --> DB
  Evidence --> DB
  Proposal[Proposal service - later] --> Knowledge
  Proposal --> DB
  RetrievalWorker[Independent Retrieval Worker - existing] --> DB
```

```mermaid
sequenceDiagram
  participant UI as Client
  participant API as FastAPI
  participant AS as Agent application service
  participant CS as Context service (later)
  participant RT as Core adapter
  participant CORE as Pydantic AI Core
  participant TG as Tool Gateway (later)
  participant KS as Knowledge / Retrieval service
  participant DB as PostgreSQL
  UI->>API: authenticated run + Context ID + optional user mode
  API->>AS: verified principal and validated request
  AS->>CS: create frozen run snapshot
  CS->>DB: read explicit sources and current saved Page Revisions
  DB-->>CS: authorized snapshot references
  CS-->>AS: immutable run snapshot
  AS->>RT: run input + server-selected mode/capabilities
  RT->>CORE: Agent.run_stream_events(deps=Folio ports)
  CORE->>TG: invoke registered tool
  TG->>KS: scoped read/retrieval against frozen sources
  KS->>DB: reauthorize and compare current Revision/source state
  DB-->>KS: authorized evidence or stale/denied outcome
  KS-->>TG: evidence or fail-closed result
  TG-->>CORE: tool result
  CORE-->>RT: framework event
  RT-->>API: Folio event envelope
  API-->>UI: NDJSON stream
```

Context, Session, Tool Gateway, Evidence and Proposal boxes are future modules. The independent Retrieval Worker is an existing separate process and is not part of Agent execution. These diagrams specify dependency direction, not implemented functionality. Agent code never reads or writes PostgreSQL directly.

### Framework reuse, adapter, and Folio-owned modules

| Treatment | Modules / behaviors | Boundary |
| --- | --- | --- |
| Reuse directly | Core Agent loop, model/provider adapters, typed dependency injection, tool registration, structured output, streaming/cancellation, deterministic test models; Harness capabilities when allowlisted | Use pinned APIs; do not fork or copy framework source. |
| Wrap behind Folio adapter | Agent construction, model configuration, capability allowlist, message-history serialization, event mapping, Harness lifecycle integration | Expose Folio contracts; client cannot select capability classes or receive raw framework objects. |
| Build and own in Folio | Auth identity, Workspace/Context authorization, frozen run snapshot and Page Revision, Session/Evidence/Proposal persistence, Tool Gateway, mode policy, event schema, Knowledge/Retrieval service calls, review/audit, long-run jobs | Implement in app/domain services in the approved sequence; reauthorize every protected operation. |

### Acceptance evidence layers

| Evidence class | Proves | Does not prove |
| --- | --- | --- |
| Real Foundation implementation acceptance | Pinned Core executes a deterministic model/tool run; actual allowlisted Harness test capability runs; FastAPI stream/cancellation and sample-only route behave. | Live provider, full Context snapshot persistence, or later domain behavior. |
| Contract tests with domain test doubles | Adapter contract, actor/snapshot/capability propagation, event mapping, and fail-closed behavior on frozen/current Revision mismatch. | Real database transactions, production authorization implementation, or full Context/Session/Evidence/Proposal. |
| Later domain acceptance | Real PostgreSQL/service checks for Context refresh/freeze, Session history, evidence retention, proposal review/application, Tool Gateway authorization, Retrieval race handling, and research/edit flows. | These features are not Foundation deliverables and remain unverified until their own changes. |

Report deterministic execution as real framework execution, not live-provider integration. A fake domain service is contract evidence only, never proof that the faked product service exists.

### Separate RET-01 source-revalidation remediation proposal (not part of this Change)

Keep the current `REPEATABLE READ` snapshot for coherent scope/ranking/source assembly, then validate the response against a fresh short transaction immediately before returning:

1. Capture candidate Page IDs and Revisions from the consistent search snapshot.
2. In a fresh transaction, recheck Workspace ownership/access, the explicit Page/tag scope, active/trash/deleted state, current Revision, and applicable source authorization. Treat successful final validation as the response linearization point.
3. If the Workspace or an explicitly required Page is no longer authorized/active, return no candidates and use the existing generic unavailable semantics; disclose no foreign existence or metadata.
4. If an accessible Page Revision changed, discard the complete response and retry once from a new consistent snapshot under the current scope. Do not merge candidates/ranks from the two snapshots.
5. If the retry also changes before final validation, return a retryable source-state-changed error with no candidates. No stale candidate, mixed-version response, or unbounded retry is allowed.

PostgreSQL concurrency tests should pause embedding/search after the first snapshot, commit the mutation from a second connection, then resume. Cover: concurrent edit (old Revision never returned; one retry may return current results); trash (trashed Page excluded); permanent delete (no candidate or source text); authorization revocation (generic denial and no metadata leak); repeated churn (bounded retry then fail closed); and a no-race control. This is a separate repair recommendation only. It does not edit the archived RET-01 spec/code/tests and needs separate authorization before implementation.

## Open Questions

- What user-visible Agent mode names and recommendation criteria should the Run/Research Assistant stage define?
- Which Harness capabilities, if any, are approved for the first Research Assistant use case after their data and network effects are reviewed?
- The six global decisions settle product semantics; the corresponding persistent Context snapshot, evidence, proposal, and long-running Run schemas are deferred to their named stages and must be specified before those stages Apply.
