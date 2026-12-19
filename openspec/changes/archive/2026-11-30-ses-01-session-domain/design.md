# Design

## Context and verified boundaries

CTX-01 already provides framework-independent `ContextOverrides`, `FrozenRunSnapshot`, `SearchPolicy`, and transient-source contracts in `backend/folio/context_domain.py`; `ContextApplicationService` in `context_service.py` resolves overrides, reads exact revisions, and protects Workspace snapshot consistency. It does not persist Session overlays. The current CTX-01 API has no Context deletion endpoint; SES-01 adds no deletion UI/API, but defines the mandatory service guard and database restriction for any current/future logical or permanent deletion path. Agent Foundation provides framework-independent `ActorIdentity`, `FrozenRunSnapshot`, and supported mode values in `backend/folio/agent_runtime/contracts.py`; it does not provide Session persistence or a Run Manager.

The current workspace migration is Alembic 0009. `folio.sqlite_to_postgres` uses explicit revision and table allowlists, so Session tables and their dependency order must be explicitly added and tested. Core and Harness are locked at Pydantic AI Core 2.77.0 and Harness 0.77.0. The installed Core exposes `pydantic_ai.messages.ModelMessagesTypeAdapter`, `AgentRunResult.new_messages()` and `all_messages()`; deterministic `TestModel` round-tripping of text and a complete function tool call/return was locally exercised for the initial proposal. SES-01 uses only the Core adapter through a narrow adapter. No production Agent execution is in scope.

Hermes Session Storage is a bounded reference for repository-backed persistence and separating conversation records from framework history; Folio does not adopt its multi-channel Gateway, routing, FTS, compaction, or delivery system. See [Hermes Session Storage](https://github.com/NousResearch/hermes-agent/blob/main/website/docs/developer-guide/session-storage.md), [Hermes Sessions](https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/sessions.md), and [Pydantic AI message API](https://pydantic.dev/docs/ai/api/pydantic-ai/messages/).

## Goals and non-goals

**Goals:** owner-scoped Sessions fixed to one Context; persistent, explicitly frozen formal-source and search overlays; linear successful history; selective and provenance-aware persistence; atomic/idempotent turn commits; a small Session management UI; SQLite/PostgreSQL-compatible migrations.

**Non-goals:** executing Runs, Run Manager/active-Run admission, Tool Gateway, Evidence, Proposal, automatic redaction, history compression, retrieval of historical vector generations, branches, editing/regenerating old messages, or general-purpose channel/routing infrastructure.

## Module architecture

```mermaid
flowchart LR
  UI[Workspace Session panel] --> API[FastAPI Session API]
  API --> SVC[SessionApplicationService]
  SVC --> DOM[Framework-independent Session Domain]
  SVC --> CTX[ContextApplicationService / narrow port]
  SVC --> REPO[Session Repository]
  REPO --> DB[(SQLite or PostgreSQL)]
  ADAPT[NativeHistoryAdapter] -. serialization only .-> CORE[Pydantic AI Core 2.77.0]
  SVC -. future immutable input and commit ports .-> RM[Future Run Manager]
  RM -. not implemented .-> CORE
```

The API derives owner identity from trusted authentication. Session Domain has no SQLAlchemy or Pydantic AI imports. The application service owns authorization and short database transactions. The adapter validates/serializes opaque Core messages, but does not run an Agent or execute tools. Session reads and mutations treat client IDs as selectors and re-check ownership.

## Relational model and constraints

```mermaid
erDiagram
  WORKSPACES ||--o{ CONTEXTS : owns
  CONTEXTS ||--o{ SESSIONS : binds
  SESSIONS ||--o{ SESSION_SOURCE_SELECTORS : configures
  SESSION_SOURCE_SELECTORS ||--o{ SESSION_FROZEN_PAGES : captures
  SESSIONS ||--o{ SESSION_SEARCH_OVERRIDES : configures
  SESSIONS ||--o{ SESSION_SCOPE_SELECTORS : configures
  SESSION_SCOPE_SELECTORS ||--o{ SESSION_SCOPE_PAGES : captures
  SESSIONS ||--o{ SESSION_TURNS : appends
  SESSION_TURNS ||--|{ SESSION_MESSAGES : displays
  SESSION_MESSAGES ||--o{ SESSION_MESSAGE_SOURCES : cites
  SESSION_TURNS ||--o{ SESSION_TURN_SOURCES : records
  SESSION_TURNS ||--o| SESSION_MODEL_HISTORIES : optionally_persists
```

| Table | Key fields and guarantees |
|---|---|
| `sessions` | `id`, `owner_id`, `workspace_id`, fixed `context_id`, title/title source, `config_version`, `override_version`, `history_version`, next message/turn sequence, timestamps. Unique composite keys support owner-scoped references. Composite FK to Context uses `ON DELETE RESTRICT`; there is no Context/Workspace cascade. |
| `session_source_selectors` | Session, selector ID, include/exclude, Page/Folder kind, opaque Knowledge node ID and saved selector version. Selection is durable configuration, not a live query at Run time. |
| `session_frozen_pages` | `(session_id, selector_id, page_id)` and captured immutable `revision_id`, optional safe title snapshot, capture time/fingerprint. Captured Revision is opaque (no FK to deletable Knowledge rows). Unique key prevents duplicate Page per selector. |
| `session_search_overrides` | One row per Session and mode, versioned Scope/search policy fields. Keyword and semantic flags remain independent. |
| `session_scope_selectors` / `session_scope_pages` | Custom Page/Folder selectors plus the frozen Page membership and Revision map captured on explicit selector add/update. A same-Page/same-Revision overlap deduplicates; a differing Revision from selectors in the same overlay is a conflict. |
| `session_turns` | Successful Turns only; `UNIQUE(session_id, turn_sequence)`, unique Run identity (global Run ID or `(session_id, run_id)`), canonical commit digest, `context_snapshot_id` and fingerprint, Context/Session config and override versions, frozen mode and allowlisted capability IDs, effective policy, timestamp. No failed/cancelled Run records. |
| `session_turn_sources` | The effective Session-specific Page/Revision additions or overrides that differ from the shared Context Snapshot, selector provenance and resolution outcome. Avoids copying the whole Workspace/Context manifest per Turn. Shared Context Snapshot ID/fingerprint identifies the base. No FK that can block Context snapshot cleanup. |
| `session_messages` | Session sequence and Turn, role, nullable display text, content retention state/class, timestamp. Unique `(session_id, message_sequence)`. Omitted content uses a visible omission marker at API/UI boundary, not reconstructed text. |
| `session_message_sources` | Message-to-formal Page/Revision provenance for source-bound display, with no copied source body and no FK to Knowledge rows. It gates display on current source authorization when required. |
| `session_model_histories` | One row per Turn with `retention_state` (`complete`/`omitted`), app serializer version, Pydantic AI package version, count/digest and nullable UTF-8 JSON payload. The stored payload, when present, is a complete protocol sequence; no partial tool-call/return groups. |

All Session-owned child rows cascade only from their Session or Turn. Context is restricted from deletion while referenced. Page/Revision identities remain opaque in historical provenance so Knowledge trash/permanent-delete semantics are not blocked or mutated. Database uniqueness and service transactions jointly enforce one linear sequence; a unique sequence does not by itself promise gaplessness, so sequence allocation occurs under a locked/CAS-updated Session row in the commit transaction.

## Context binding, overlay freeze, and effective source resolution

Session creation binds one owner, Workspace and Context forever. A Session can be created only while the Context is active and belongs to the authenticated Workspace.

When a user explicitly adds or updates a formal Page/Folder selector in Focus or custom Scope, the service resolves the selector under the Workspace knowledge-consistency boundary and persists its exact Page/Revision membership. Folder descendants are frozen at that moment; later children are not added silently. Editing Session mode, keyword/semantic flags, or unrelated Scope policy increments config versions but does not recapture existing formal references. Explicitly updating/refreshing a specified selector is the only Session-level recapture operation. This does not publish or refresh the shared Context Snapshot.

Each run-preparation contract (not an executed Run in SES-01) composes:

1. The current published CTX-01 Snapshot and its frozen Page/Revision map.
2. Session formal additions, whose captured Revision overrides the Context Revision for the same Page.
3. Session exclusions, which win over all inclusion sources.
4. Frozen Page/Folder custom Scope membership and per-mode search-policy overrides.

The result deduplicates identical Page/Revision references. If independent Session selectors capture different Revisions for the same Page, the save/update is rejected atomically with selector details; the user must explicitly update the conflicting selector(s). No arbitrary “latest wins” or selector-order rule is used. A Context refresh changes only the Context base; it never overwrites the Session-captured Revision. For formal source reads, CTX-01 must authorize the owner and return the exact frozen Revision; an unavailable, trashed, deleted, or revoked source fails closed without substitution.

RET-01 indexes only the current valid Page Revision. SES-01 creates no historical index. A frozen Session Scope may therefore refer to an older Revision than Retrieval can serve: retrieval candidates whose indexed Revision differs from the frozen allowed Revision are not valid for that source set. The future Tool Gateway/Context Engineering layer must report the source as unavailable/stale or use an authorized exact-revision read; it must not silently replace the frozen Revision with the current indexed one. These are contracts only, not an implemented Retrieval tool.

## History Persistence Policy

Business messages and native model messages have separate storage and policy. `session_messages` is the user-facing compliance transcript; `session_model_histories` is optional protocol history for a future model adapter. Persisted records carry `retention_state`, `retention_class`, formal `source_refs`, and `replay_eligible` metadata (the latter is always false/not assessed in SES-01 until future orchestration validates it).

| Content | Persistence rule | Display / replay boundary |
|---|---|---|
| Ordinary user/assistant business text with known safe provenance | May be retained in the business transcript. | Owner can view it; it still grants no Knowledge access. |
| Formal knowledge source body or tool-returned copy | Do not duplicate it in Session history. Persist source references/citations only. | Any source-bound text that is retained requires current authorization at display; a lost/revoked/unavailable source is withheld or shown as unavailable. |
| Run-level editor content, selection, or pasted text | Never persist the text, excerpts, hashes, logs, tool-return copies, or derived content through Session/model history. It remains run-scoped. | Never eligible for later model replay. |
| Sensitive tool result | Raw result is not persisted by default. | If a result cannot be represented without sensitive content, omit it. |
| Unknown/unreliable provenance or derivation | Conservative default: mark content omitted; do not persist the text. | Not displayable/replayable as content. |
| Native model history | Persist only if the entire selected ordered sequence is allowed and each tool call/return protocol group remains complete. Otherwise omit the whole bundle, retaining only `retention_state=omitted` and non-content reason code. | Unsupported/corrupt/incompatible history is not replayed and does not prevent the business transcript from loading. |

The future producer must pass retention annotations and formal-source provenance through a narrow value contract. SES-01 does not implement automatic content classification, redaction, Evidence or Tool Gateway. In the absence of reliable annotations, the service applies the conservative omit rule. Logs contain identifiers/status/error classes only, never message bodies, transient text, tool payloads or serialized history. Digests are computed only for content approved for persistence; no transient-content hash is stored.

A successful Turn may therefore have business messages omitted in whole or part and/or native model history omitted while the Turn's timestamp, frozen run basis and safe citations remain. Store an explicit state per message and model-history bundle. Do not remove isolated native messages: the serializer accepts either a complete valid selected message sequence or no payload. Invalid/unsupported native history has an explicit read outcome; transcript reads continue independently.

Session history ownership is not source authorization. A Turn stores (a) base Context Snapshot ID/fingerprint, (b) Context config version, (c) Session config/override versions, (d) effective mode and server-approved capability IDs, (e) effective search strategy, and (f) the Session-specific Page/Revision differences and selector provenance. It does not copy the whole Workspace snapshot or persist run-level transient text. This is enough to identify the frozen basis without changing Context Snapshot retention.

For future display, source-bound content must pass current owner, Workspace, Page availability and revision/source access checks before text is returned. Otherwise show an unavailable/omitted marker. For future replay, no stored model history may be replayed wholesale; Context Engineering must validate every persisted source reference and only compose eligible messages after current authorization. Unprovenanced material is never replay-eligible. SES-01 stores `replay_eligible=false` or `not_assessed` and does not implement history assembly.

## Successful Turn commit, idempotency, ordering, and failure

Model/tool work happens with no Session database transaction held. After success, the future caller submits an immutable commit value. The Session service:

1. Authenticates and verifies Session ownership before any idempotent response can be returned.
2. Looks up Run ID. Same Run ID + same canonical safe commit digest returns the prior Turn before checking the old `history_version`; same ID + different digest/policy is a conflict. The digest covers only the canonical persisted envelope (approved retained message content, source references, retention states and frozen policy); omitted content is neither stored nor hashed.
3. For a new Run ID, locks/CAS-updates the Session row using expected `history_version`; stale commits fail without writes.
4. In one short transaction inserts the successful Turn, its contiguous ordered business-message positions and source references, optional complete native-history bundle or explicit omitted state, frozen run-basis metadata, and updates Session sequence/history/activity/eligible auto-title.
5. Commits all or none. A uniqueness race on Run ID reloads and compares ownership and digest using the same rules.

Failed/cancelled Runs have no formal Turn, user/assistant messages, or model history in Session storage. Their diagnostics are future Run Manager data. Separate Sessions commit independently. Within one Session, turns serialize under the Session row lock/CAS and receive the next monotonically increasing turn/message positions; no queue, merge, branch or gap-producing reservation is used. Session mode/config changes after run preparation affect later preparation only; the immutable already-issued input and committed Turn metadata retain the values prepared for that run.

## Context deletion vs Session creation concurrency

Context deletion is blocked when any Session is bound, both for logical deletion and permanent deletion. No automatic cascade or “delete Context and Sessions” operation exists. Since CTX-01 currently exposes no deletion endpoint, SES-01 must not invent one; it provides a reusable `assert_context_deletable`/repository guard contract and tests it against Context status-transition and physical-delete primitives. `sessions(workspace_id, context_id)` uses a composite Context FK with `ON DELETE RESTRICT` for physical deletion. Any logical deletion path must call the same guard; changing Context status is forbidden while a Session reference exists.

Global lock order is **Workspace → Context → Session**. This follows CTX-01's existing unit of work, which acquires the Workspace concurrency row before reading/locking Context, and the Knowledge tree's Workspace mutation boundary. PostgreSQL Session creation and either Context deletion guard acquire the Workspace row first, then lock Context, then access/insert the Session row. The deletion guard checks references and status while holding those locks; the composite FK is the final guard for physical deletion. Session override capture follows the same order before locking Session. No operation may acquire Session and then request Workspace/Context locks. Turn-only commit may lock Session alone because it never subsequently acquires Workspace or Context. Session deletion that also updates Context activity must use the full order; simple Session-owned cascade may lock Session alone. This common order avoids deadlocks with CTX/Knowledge mutations.

SQLite protocol: operations needing Workspace/Context/Session consistency execute in a write-serializing `BEGIN IMMEDIATE` transaction, then read/lock logically in Workspace → Context → Session order, re-read Context status and Session references inside that transaction, and commit or fail closed. Bounded busy handling returns a retryable conflict/unavailable response. No check-then-write outside the transaction is accepted. PostgreSQL race tests use independent connections; SQLite tests assert the serialized transaction behavior.

## Pydantic AI adapter and native-history compatibility

`NativeHistoryAdapter` is the only module importing Pydantic AI message types. It stores Folio serializer/schema version, locked framework package version, UTF-8 payload digest, message count and explicit retention state. It validates the complete payload on read with `ModelMessagesTypeAdapter`; no partial parsing, coercion, tool execution, or silent version conversion. Tool calls and returns are indivisible protocol groups. If a selected history fails retention policy, omit the complete bundle. If later unsupported/corrupt, return an incompatible-history result while business transcript remains usable.

An explicit framework upgrade requires fixtures for text, tool call/return, retries/errors, ordering and supported content kinds. Pydantic AI Core is reused for protocol serialization only; no custom Agent loop/model adapter is built.

## Database, migration, and transaction boundary

Add Alembic `0010_session_domain`; register ORM metadata. SQLite and PostgreSQL use portable UUID/text/JSON/constraint shapes. PostgreSQL uses row locks/CAS; SQLite uses immediate serialized write transactions for the protected operations. No database transaction spans model/tool work.

Extend `folio.sqlite_to_postgres` source/target version allowlists and table dependency order for all Session tables. Transfer opaque Context Snapshot IDs and Page/Revision references without dereferencing or modifying source data. Validate table set, counts, stable row digests and FK/unique consistency using synthetic 0009 SQLite → isolated 0010 PostgreSQL fixtures, including empty migration, retry, conflict and injected rollback. This is application-data migration, not a Knowledge migration or Retrieval reindex.

## UI and API

Workspace Session panel is scoped to the selected Context: list by recent successful activity; create, select, rename, confirm permanent Session deletion, choose mode, persist formal source/search overrides, and read the safe linear business transcript. There is no composer, streaming, or fake Run execution. Switching Session does not unmount the center editor or discard IndexedDB draft. Context selection remains separate; a Session cannot be rebound.

API accepts Workspace/Context/Session/Page/Folder IDs only as selectors. Trusted auth resolves owner. Each service validates owner and Workspace before reading, mutation, or idempotent response. Stable unavailable-resource errors avoid cross-owner disclosure. Session delete cascades only Session-owned tables and never Context, Knowledge, or another Session.

## Sequence diagrams

### Add or update formal source

```mermaid
sequenceDiagram
  actor User
  participant UI
  participant API as Session API
  participant SS as Session Service
  participant CTX as CTX Source Access
  participant DB as Shared DB
  User->>UI: Explicitly add/update Page or Folder
  UI->>API: selector + expected override_version
  API->>SS: trusted owner + command
  SS->>DB: transaction; authorize Session/Context; lock Workspace boundary
  SS->>CTX: resolve active selector and exact current Revision set
  CTX->>DB: expand Folder and read consistent Page/Revision membership
  DB-->>SS: frozen set
  SS->>SS: detect differing-Revision selector collision
  SS->>DB: atomically persist selector + captured set + version
  API-->>UI: updated overlay; shared Context Snapshot unchanged
```

### Successful Turn commit (future caller contract)

```mermaid
sequenceDiagram
  participant RM as Future Run Manager
  participant SS as Session Service
  participant DB as Session DB
  RM->>SS: successful result + Run ID + frozen basis + retention annotations
  SS->>DB: owner check, then Run ID/digest lookup
  alt same ID and digest
    DB-->>SS: existing Turn
    SS-->>RM: idempotent original result (before history CAS)
  else new Run ID
    SS->>DB: lock/CAS history_version; validate policy; insert Turn/messages/provenance/model-history state
    DB-->>SS: commit atomically or rollback all
    SS-->>RM: committed Turn or conflict
  end
```

## Test strategy / acceptance matrix

- **History policy:** temporary input never appears in DB rows, logs, digests, business output, tool result or serialized model history; unknown derived content omitted; formal source bodies not duplicated; sensitive tool results omitted; complete protocol groups only; bundle omission/incompatibility does not block transcript.
- **Authorization:** Session owner is checked before idempotency; revoked/trashed/deleted formal sources cannot be rendered when access is required or replayed; no stored history can expand Context/Knowledge authorization.
- **Overlay:** Context base and Session addition same Page => Session Revision wins; exclusion wins; same Revision overlap dedupes; differing Revision from independent selectors rejected; Folder membership frozen; changing unrelated flags does not re-resolve; Context refresh does not overwrite Session map; custom Scope follows the same frozen membership/revision rule; no historical Retrieval index assumption.
- **Atomicity/idempotency:** same Run ID/same digest returns original even if expected history version is stale, after ownership check; changed digest conflicts; concurrent different Run IDs serialize and one stale commit fails all-or-nothing; injected child-row failure rolls back activity/title/sequences too.
- **Context race:** Postgres concurrent Session create vs logical/permanent Context delete with separate connections; SQLite `BEGIN IMMEDIATE` race; no committed state has a deleted Context with bound Session or newly created Session bound to a Context deleted in the competing transaction.
- **Migration:** synthetic 0009→0010 SQLite/Postgres transfer of Revision UUID, Context snapshot, Session overlays/turn provenance, omitted and complete native-history rows; idempotent verification and failure rollback.
- **UI:** create/switch/rename/confirmed permanent delete, history rendering by retention status, persisted mode/overrides, empty state and no execution controls; center Page and draft remain intact.

Use Pytest against isolated SQLite and real PostgreSQL for database behavior, deterministic locked-version `TestModel` tests for adapter behavior, Vitest for UI state and Playwright for browser workflows. No paid provider. Report actual database/model tests separately from contract-only and future Run Manager tests.

## Risks and fixed boundaries

- History policy depends on reliable retention/provenance annotations from a future producer; no Run Manager/Tool Gateway exists yet. Unknown provenance defaults to omission.
- A Session-bound older Revision may not be available in RET-01 current-only Retrieval; the future Gateway must not substitute current index content.
- Long-lived Context snapshots may be cleaned by CTX-01. Turn retains the shared snapshot ID/fingerprint and Session-specific source deltas, not a copied Workspace manifest.
- Session-owned data deletion is permanent. No Session trash or recovery flow is included.
- Pydantic message schemas may evolve; unsupported payload remains non-replayable while transcript continues to display.
- Migration tooling has explicit allowlists and must be updated with schema changes.
- The current Workspace lacks the proposed Session panel; Apply adds only management/history viewing, not Run execution.
