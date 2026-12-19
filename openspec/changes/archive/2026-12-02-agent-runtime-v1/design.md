# Design

## Context

See `proposal.md` for motivation and `specs/agent-runtime/spec.md` for required behavior. The repository already has a narrow Pydantic AI adapter in `backend/folio/agent_runtime/`, Context snapshot/exact-revision services, Session run-basis and atomic successful-Turn persistence, Evidence/Proposal caller-owned persistence, PostgreSQL Retrieval, and a frontend NDJSON-to-assistant-ui adapter. Product workspace routing does not yet expose a real Session Run.

The pinned environment is Pydantic AI Core 2.77.0 and Harness 0.77.0. Inspection of the installed Core source confirms `Agent.run_stream_events()`, `Agent.iter()`, `AgentRun.next()`, `AgentRun.all_messages()`, callable `model_settings`, `RunContext`, tools/toolsets, `UsageLimits`, and `CancellationToken`. Core 2.77.0 does **not** expose the `history_processors` parameter mentioned in older planning material; history selection therefore remains Folio-owned pre-run assembly. The existing event contract is NDJSON schema version 1 and the browser parser already consumes it.

## Goals / Non-Goals

**Goals:**
- Connect trusted Session preparation, authorized domain tools, Core execution, streamed feedback, and the existing atomic successful-Turn services.
- Make active-run ownership, cancellation, lease expiry and successful commit safe across concurrent requests and multiple API processes.
- Build inputs from exact frozen revisions and enforce a trusted budget without silently truncating required Focus or complete message/tool groups.
- Make the database/API boundary observable and testable without live paid-model calls.

**Non-Goals:**
- Implement model/Agent loops, message protocol, provider integrations, or tool-call protocol already supplied by Pydantic AI Core.
- Add an independent Agent Worker, task queue, checkpoint/resume, run replay, automatic history summaries, Session branches, or research-plan orchestration.
- Add new knowledge mutation tools or make any proposal self-approving.

## Decisions

### 1. Folio runtime modules and ownership

```mermaid
flowchart TB
  UI[Session UI / assistant-ui] --> API[FastAPI authenticated Run API]
  API --> RM[Run Manager + Run Store]
  RM --> CS[Context Engineering]
  RM --> TG[Tool Gateway / server tool registry]
  RM --> AD[Pydantic AI Core adapter]
  CS --> CTX[Context Service]
  CS --> SES[Session Service: run basis + history]
  TG --> KNOW[Knowledge / tree services]
  TG --> RET[Retrieval boundary + Retrieval service]
  TG --> EVD[Evidence candidate contract]
  TG --> PRP[Proposal candidate contract]
  AD --> CORE[Pydantic AI Core 2.77.0]
  RM --> COMMIT[Caller-owned Run + successful-Turn UoW]
  COMMIT --> SES
  COMMIT --> EVD
  COMMIT --> PRP
  COMMIT --> DB[(PostgreSQL / SQLite)]
  RET --> DB
```

Run Manager is the only Run lifecycle owner. Context Engineering assembles inputs but cannot grant access. Tool Gateway owns registration, parameter checks, output classification and dispatch but cannot directly access a database Session. Context, Session, Knowledge, Retrieval, Evidence and Proposal services remain the authorization and persistence boundaries. Pydantic AI owns the model/tool loop and framework event types; `agent_runtime` adapts them to Folio contracts.

### 2. Run storage and process-internal execution

Add one `agent_runs` table (migration follows current Alembic head; at design time the observed head is 0012) rather than adding per-module run tables. Proposed fields:

| Field group | Contract |
|---|---|
| Identity | `id`, `owner_id`, `workspace_id`, `context_id`, `session_id`, `submission_id`; unique `(owner_id, session_id, submission_id)` |
| State | `status`, `terminal_code`, `created_at`, `started_at`, `finished_at`, `cancel_requested_at`, `deadline_at` |
| Frozen basis | Context snapshot ID/fingerprint; Session history/config/override versions; selected mode, allowlisted capability IDs and search policy; effective Page/Revision references and safe source selector metadata |
| Execution fence | `process_instance_id`, monotonically increasing `fence`, `lease_expires_at`, heartbeat timestamp |
| Outcome | expected history version, committed Turn ID, canonical durable-result digest, bounded usage counters; no raw prompt, transient input, tool arguments/results or content-derived hashes |

Use a database partial unique index on `session_id` while state is one of `created`, `preparing`, `running`, `committing`; use an equivalent conditional uniqueness mechanism for SQLite. Foreign keys scope Run to its Session; Session deletion rejects active Runs and terminal Run data is deleted with Session under SES-01 deletion semantics. Foreign-key ownership keys and service validation remain authoritative; client IDs never determine owner identity.

Run states are `created → preparing → running → committing → succeeded`, with `preparing/running → failed|cancelled`. `committing` can only reach `succeeded` or `failed`; cancellation loses once the commit transition wins. Cancellation is a timestamp/atomic request against `preparing` or `running`, not a second competing terminal transition. Expired in-flight states become `failed` with an allowlisted `orphaned` terminal code. Terminal rows do not transition back to active.

For in-process execution, each API process has a random startup `process_instance_id`; a Run gets a fence and short renewable lease at admission. A task registry retains the Python task only in its owning process. Default starting values are a 30-second lease, 10-second heartbeat, 5-minute wall-clock limit, 12 model requests, 20 tool calls, and bounded per-result/input/output token budgets; these are operational defaults to validate, not product guarantees. Lease extension is a conditional database-time update requiring exact process ID/fence, active status, and `lease_expires_at > clock_timestamp()` after acquiring the row lock; an expired lease is never revived, even before a replacement claims it. Every external call is followed by a fresh fence check before its result can be published, used as model context, or trigger another tool. The fence check and sensitive domain read/write share the necessary short UoW and Workspace serialization boundary; no external request occurs while that UoW is open.

Every active state (`created`, `preparing`, `running`, `committing`) has a bounded owner/lease/deadline and an explicit recovery path. `created/preparing/running` may become failed/cancelled; only `running` may CAS to `committing`; `committing` may become `succeeded` only in the successful domain transaction or `failed` after a known rollback. An expired `committing` row is reconciled against its Turn/run identity before any terminal write: an already committed Turn means Succeeded; no committed Turn plus expired fence means Failed/abandoned. Cancellation is conditional on the state still being `created/preparing/running`; cancellation and Running→Committing serialize on the Run row, and Committing wins as a non-cancellable phase. After DB commit, persisted success is final even if event serialization or response delivery fails. Other processes must not mark a Run orphaned until database time passes its lease. No process adopts or resumes an old Run. A disconnected stream cancels while the Run is cancellable; during Committing it detaches and observes status because there is no event replay/resume contract.

### 3. Concurrency and lock protocol

Preserve the observed Session write order: Workspace → Context → Session. Extend it as Workspace → Context → Session → Run → Proposal/Page rows as needed. Do not acquire Workspace/Context/Session locks after locking Run. Keep all lock waits and UoWs short; never hold them during model/network work.

Admission transaction: lock/validate Workspace, Context and Session in that order, read the current immutable Context snapshot and Session basis, create Run with submission uniqueness and lease, then commit. The partial active index covers Created, Preparing, Running and Committing and resolves concurrent distinct submissions; submission uniqueness resolves retries. Build Run dependencies and launch the in-process task only after admission commits.

The selected Context Snapshot is the sole source of Run Goal and Instructions. Snapshot schema version 2 stores both values alongside the existing frozen policy/config and Page/Revision manifest. Updating the mutable Context row increments its config version but never updates a published Snapshot; explicit Refresh creates/reuses a complete immutable Snapshot atomically under the existing Workspace/Context consistency boundary. The fingerprint includes snapshot schema, Goal, Instructions, config version and resolved manifest. A Run pins the Snapshot's config version, not the newer mutable Context version. Legacy rows keep null frozen values and their original IDs; they are reported stale with a configuration-missing issue and cannot be admitted until explicit Refresh. No live Context field may fill a missing Snapshot value.

Execution: no database transaction remains open. Each tool enters the ordered short authorized UoW, validates the current Run fence and exact frozen source, and performs the authorized read/write needed for an in-memory result. A long external operation such as query embedding happens outside the UoW and must revalidate the fence and source before candidate resolution or event publication. Heartbeats use conditional updates on Run ID, process instance, fence, unexpired database-time lease and active status. A stale worker cannot extend its lease, continue tool dispatch, publish an effective result, or commit. The Task and request cancellation signal are in-memory; database state remains authoritative.

Commit: cancellation and the `running → committing` CAS serialize under the Run row; only one wins. Then one short caller-owned transaction locks Workspace → Context → Session → Run, validates ownership, current unexpired fence using database time, expected history version, and every formal source's current lifecycle/authorization, and calls a new transaction-aware Session successful-Turn method that flushes (but does not commit) Turn, messages, model history, Evidence/Citations, Proposals and Retrieval intent. It changes Run to `succeeded` in the same transaction. Existing `commit_successful_turn` remains a convenience transaction owner around the same internal flush method. A failed transaction rolls back all success writes; a separate fenced update records safe failure only after confirming no matching committed Turn exists. If commit succeeded but response delivery failed, status/replay discovers the Turn and preserves Succeeded. The SES canonical digest remains limited to normalized eligible durable content and excludes random generated IDs/timestamps and all transient text/digests.

SQLite continues to use `BEGIN IMMEDIATE` and the same ordering. PostgreSQL uses the existing Workspace row locks and `READ COMMITTED`/transaction patterns from Session services; activity admission relies on database uniqueness plus conditional row updates, not Python mutexes. Race tests must run on both engines, with real PostgreSQL as the concurrency authority.

### 4. Context Engineering, source ledger and history

Run preparation calls existing `SessionApplicationService.prepare_run_basis()` without refreshing Context. It returns the immutable shared Context snapshot (including frozen Goal and Instructions) plus resolved Session overrides; Session additions override shared Context versions, exclusions win, equal overlaps deduplicate, and conflicting revisions reject the Run. The mutable Context row is used only for identity/authorization, never to complete a Run input. Formal Page reads use `ContextApplicationService.read_exact_revisions()` and the authorized Knowledge service. Transient editor/current selection/paste text is received in request memory only; it never enters `agent_runs`, Run diagnostics, durable digest or candidate metadata unless an existing domain retention contract proves a source-backed eligible result.

Input order is stable: system and mode policy; Context instructions; all configured Full Focus sources; eligible complete prior Turns; current request/transient material; bounded tool results during execution. The trusted server tokenizer and selected model limits provide the budget. Full Focus is batch-read at exact Revisions and included all-or-nothing. Over budget rejects before Core execution. Complete prior Turn groups are selected newest-first; messages, model history and tool-call/result groups are never split. Source-dependent prior content is replayed only after current authorization. Existing business transcript remains readable under Session rules independently of native model history.

Maintain a typed, in-memory `RunSourceLedger` for each actual model-visible input and tool result. Each entry carries source class, trusted Page/Revision identity, available Block/span locator, scope/authorization basis, sensitivity, and retention eligibility; it never copies durable source body into the Run row. Transient editor/paste entries are explicitly transient and non-retainable. Formal Focus/history entries identify the actual revisions; retrieval results preserve RET-01 verified source spans. Tool results reference ledger entries, not model-generated title/ID claims. Evidence/Citation/Proposal candidate validation accepts only ledger-backed sources marked formal, currently authorized and retainable. Final output uses structured citation anchors referencing candidate-local keys; a server resolver maps them to validated Evidence candidates and persisted stable IDs. No arbitrary model Markdown number is treated as an identity. Unknown derived provenance means omit the affected durable result or reject its candidate.

Core 2.77.0 `UsageLimits` provides request/tool limits and usage checks, but installed source documents that input/output usage can be checked after a response. `count_tokens_before_request=True` is documented only for Anthropic, Google, Bedrock Converse and OpenAI Responses and requires a provider token-count pass. This is not a universal request-budget guarantee. Before every provider request, a Folio outbound model-boundary guard must inspect the complete effective messages, instructions, tool schemas, prior Tool Calls and full results, current input, provider framing and reserved output. Use a verified provider counter where available; otherwise require a locked model-compatible tokenizer, validated tool-schema/message serialization accounting and a versioned conservative protocol margin. Core `UsageLimits` remain a secondary cumulative/request/tool/output guard. If a model/provider cannot provide a reliable bound, that configuration fails closed before sending. The guard is a narrow Model adapter/decorator at Core's model boundary; it does not replace or rewrite the Agent Loop. No `history_processors` is configured because that extension is absent from Core 2.77.0.

#### Context-budget implementation seam

The pinned Core API has no `history_processors`; do not implement against that name or newer-version examples. Before execution, Folio selects complete safe history and assembles Focus with the trusted Context tokenizer. During the tool loop, Gateway validates each candidate tool result against the remaining input budget before returning it to Core; parallel results are budgeted cumulatively before being released. At the provider boundary the complete serialized request, including tool JSON schemas and protocol allowance, is counted again before network dispatch. Core `count_tokens_before_request` is enabled only for providers documented by the installed package and is a provider-side guard, not a universal replacement for Folio's complete-request check. The implementation validates these guarantees against Core 2.77.0 and the selected live provider. If exact counting or a validated tokenizer/serialization margin is unavailable, the run fails closed. Required bodies are never silently truncated.

### 5. Tool registry and permissions

Build toolsets per frozen Run from server-owned mode and policy. Baseline tools are `browse_knowledge_tree` and `read_page`; the latter reads an exact frozen Revision only. Add `search_keywords` and `search_semantic` independently only when the effective Session/Context policy enables them. Their defaults come from CTX-01: Research/Curator both on, Editing keyword on and semantic off. The keyword tool uses a keyword-only RET service path with literal keyword fallback when coverage is incomplete. The semantic tool uses vector-only ranking; if scope coverage is incomplete it returns an unavailable/degraded status and no results, and MUST NOT call keyword/trigram/title/link/literal fallback. When both tools are enabled, the Agent may call either independently. The existing user-facing hybrid route retains weighted RRF and whole-request literal-degraded behavior. The background Retrieval Worker is unaffected by these request capabilities. Add `create_evidence_candidate` and `create_page_proposal_candidate` as in-memory Run candidate operations; persist them only during successful Turn commit.

Each tool maps to a narrow Folio service port. The Gateway checks run ownership/fence, mode allowlist, parameter bounds and effective frozen scope; the called service independently validates actor and current authorization. Search delegates to explicit method-specific Retrieval paths and passes only server-resolved scope. Retrieval remains current-index-only: any frozen/current revision mismatch rejects the whole tool result. Search candidates are evidence candidates, not answer sufficiency judgments. All knowledge modification remains a pending one-Page Proposal requiring a user decision.

Before each model request, Context Engineering reauthorizes every formal source needed by its effective pending context and verifies the ledger's revision/scope mapping. If a source became unavailable, it may remove the complete affected group and recompute budget/ledger; if that cannot preserve a safe and coherent context it stops. When a long provider call returns, the Run fence and any sources needed for further use are checked again before tool dispatch or another request. A revocation cannot retract data already sent to a model provider, so no later call or final commit may rely on that source. The final caller-owned transaction repeats source authorization and lifecycle checks under the existing Workspace boundary.

### 6. Pydantic AI reuse and event protocol

Use Core `Agent` for the loop, model-provider protocol, tools, `RunContext`, `run_stream_events`, cancellation and `UsageLimits`. Existing `stream_agent_events()` is the starting adapter, expanded to product tools and safe views. Do not pass Core event objects to FastAPI clients. Existing NDJSON v1 envelope and parser remain; extend only the known event discriminators for Run accepted/status, safe tool lifecycle, budget/source status and terminal state, keeping current text/tool event shapes backward-compatible. `AgentRunResultEvent` is only an internal completion signal: emit client `run-completed` only after database success commit. On errors/cancel, emit a safe terminal event and preserve no success transcript. Use only allowlisted tool names, sanitized argument views and output summaries.

Harness remains optional and server allowlisted. It is not used as the Tool Gateway or authorization boundary. `TestModel` validates real Core tool loops deterministically. Live provider checks remain explicitly separate and require configured credentials/authorization.

### 7. API and UI seam

Replace the currently unwired product router builder with authenticated routes mounted only in `workspace` app mode:

| Operation | Purpose |
|---|---|
| `POST /api/workspaces/{workspace_id}/sessions/{session_id}/runs/stream` | Admit/idempotently resolve a submission, then stream NDJSON v1 |
| `POST .../runs/{run_id}/cancel` | Request cancellation for an owned active Run |
| `GET .../runs/{run_id}` | Read owner-scoped active/terminal status and safe outcome metadata |

The request includes a client-generated `submission_id`, user text, optional explicit mode and run-scoped transient sources. It does not accept owner, tool implementation, raw capability IDs, underlying Dataset/Page authorization expansion, or model selection. User text and transient bodies remain request/process memory only. API errors distinguish unavailable Session, active-run conflict, invalid mode/policy, stale source, budget rejection and safe terminal failure without leaking source data. Streaming deltas remain provisional and are not written to a client persistent cache; only committed business transcript is restored after refresh. A duplicate submission ID resolves current/terminal status and never executes again. Cancel requests are tied to Run ID/fence and cannot cancel a later Run.

The Session panel sends through the existing assistant-ui adapter with selected Session identity; disable a second send while active, show cancellation and tool/status events, and reload persisted business transcript and Run status after refresh. The client does not synthesize Agent output or fake a completed Run. Existing local draft protection for the editor is independent from Session messages and remains active during Run review/use.

### 8. Migrations and test strategy

Add one Alembic migration from current head for `agent_runs` and constraints/indexes. Keep SQLite-compatible types/partial-index predicates. Register model metadata and extend SQLite→PostgreSQL offline migration for terminal Run metadata only; Run prompt, transient text and other prohibited payloads are not migratable because they are never persisted. Before migration, stop Run admission and prove there are no active in-process tasks and no Created/Preparing/Running/Committing rows; reconcile expired rows only after lease/fence checks. Reject migration if any live execution qualification remains—never migrate active rows as resumable work. Independently validate the pre-existing offline migration against both legacy empty Sessions and a populated isolated fixture containing complete Evidence, Citation, and Proposal records, preserving their source and ownership relationships; Run migration must not weaken that earlier data contract. Verify empty upgrade, downgrade safety policy, cross-database consistency, and rejection when any active Run remains in isolated databases. Do not migrate real business DBs.

Tests combine: domain/contract tests for merge, scope, source-ledger provenance, complete-request budget and event sanitization; SQLite application tests; real PostgreSQL concurrency/fence/transaction tests; Pydantic AI Core 2.77.0 `TestModel` execution tests; Vitest for Run UI states and stream parsing; Playwright against real local FastAPI and isolated DB for start/stream/tool/cancel/refresh. Model TestModel runs are real Core execution but not live-provider evidence. Runtime acceptance additionally requires at least one explicitly authorized live non-TestModel call that sends a real user message through Context assembly, invokes a real domain tool and retrieval/read path, returns a Ledger-validated Citation, and commits one Turn atomically. Report deterministic TestModel, real PostgreSQL, Ollama Embedding/Worker, and generative model provider separately. If credentials, explicit provider/budget authorization, or a trustworthy complete-request budget are unavailable, mark this live acceptance blocked; no Mock or TestModel substitutes for it. Existing KB/RET/CTX/SES/EVD/PRP suites must remain in the regression run. Live provider, Retrieval Worker, and production/Supabase behavior are reported separately, not inferred from deterministic tests.

### 9. Reference diagrams

```mermaid
sequenceDiagram
  participant UI as Session UI
  participant API as FastAPI
  participant RM as Run Manager
  participant DB as PostgreSQL/SQLite
  participant CTX as Context + Session services
  participant TE as Tool Gateway
  participant AI as Pydantic AI Core
  participant DOM as Knowledge/Retrieval/Evidence/Proposal

  UI->>API: POST run (trusted auth, submission_id, prompt)
  API->>RM: admit
  RM->>DB: short ordered-lock transaction; freeze basis + active Run
  DB-->>RM: committed Run ID/fence
  RM->>CTX: assemble exact authorized inputs (short reads)
  RM->>AI: Core stream run (no DB transaction held)
  loop model/tool cycle
    AI-->>TE: registered tool call
    TE->>DB: validate current fence (short transaction)
    TE->>DOM: authorized scoped service call
    DOM-->>TE: safe typed result/candidate
    TE-->>AI: bounded result
    AI-->>UI: safe ordered NDJSON deltas/tool events
  end
  RM->>DB: CAS running→committing
  RM->>CTX: caller-owned final UoW
  CTX->>DOM: flush Turn + history + Evidence/Citations + Proposals + index intent
  CTX->>DB: set Run succeeded and commit once
  DB-->>UI: run-completed only after commit
```

### Mature-project references and reuse boundary

The reference projects inform separation of concerns, not a request to copy their product features:

- [Hermes Agent contribution architecture](https://github.com/NousResearch/hermes-agent/blob/main/CONTRIBUTING.md) describes a loop that builds a prompt, calls the model, dispatches registered tools, appends tool results and returns a final response. Folio uses the lifecycle separation but retains only safe domain-service outputs; it does not copy Hermes's broad tool registry, channels, background workers or context compression.
- [Pi Coding Agent usage/session docs](https://github.com/badlogic/pi-mono/tree/main/packages/coding-agent/docs) show that an Agent session and tool/model activity can have a durable, inspectable lifecycle. Folio retains its existing Session transcript and selective Core history contract instead of importing Pi's steering, branching or session-file model.
- [DeepSeek Harness Core subsystem](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/core.md) separates session log, prompt assembly, tool registry, Agent contract and loop driver. Folio adopts those boundaries conceptually but keeps Pydantic AI Core as its loop engine and Folio services as the only business authorization boundary.

These external repositories are design references only; runtime conformance is verified against the locally locked Pydantic AI Core 2.77.0/Harness 0.77.0 package source, not inferred from any reference project.

## Risks / Trade-offs

- [In-process execution is lost on process restart] → Persist state and fence/lease; do not resume; show an orphaned terminal state after expiry. This intentionally sacrifices background durability for a small V1.
- [Long model calls may outlive a lease] → Heartbeat independently, use DB-time conditional fence checks on tools and commit, and cancel on lease loss.
- [Core streaming adapter plus dynamic input budgets need careful integration] → use the pinned package's real API and deterministic tests; reject when exact required content cannot be budgeted. Do not depend on absent `history_processors`.
- [Current-only Retrieval cannot serve stale frozen Context] → reject the entire search operation; direct exact-revision reads remain available through authorized Knowledge service.
- [Streaming may deliver text before commit] → UI treats text as provisional until terminal success; failure/cancel keeps it out of formal Session history.
- [EVD-01/PRP-01 changes are still unarchived in the observed workspace] → Runtime Apply is blocked until they have passed user acceptance and their separately authorized Sync/Archive; no status is inferred from code presence.
- [The workspace contains many pre-existing uncommitted changes] → keep changes isolated to this OpenSpec directory during Propose; record Git status and do not stage or rewrite other files.

## Migration Plan

1. Before Apply, verify EVD-01 and PRP-01 acceptance and authorized Sync/Archive; confirm isolated PostgreSQL, tokenizer, Ollama and Retrieval Worker evidence.
2. Add the single Run persistence migration and offline migration support; verify isolated SQLite and PostgreSQL upgrade paths.
3. Deploy code with product Run routes enabled only when all domain services and migrations are available; the sample demo remains isolated.
4. If rollout must be rolled back before Runs are accepted, disable product Run routes and keep data intact. After Run writes exist, do not downgrade/drop Run data; use a forward-compatible code rollback and a later migration decision.

## Open Questions

None block the design. The numeric limits and lease timings above are initial engineering defaults; tune only from isolated integration measurements without changing the safety contracts.
