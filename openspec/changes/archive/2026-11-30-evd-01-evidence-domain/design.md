# Design

## Context

SES-01 persists successful Turns, business messages, message source references, and native-history retention metadata in one SQLAlchemy transaction. `KnowledgeTreeService` stores immutable BlockNote JSON revisions under stable UUIDs and uses a Workspace-first write lock; a Page write appends a revision and RET-01 indexing intent atomically. RET-01 source rows use revision-local block/text paths, half-open Unicode codepoint ranges, a fragment hash, and derived UTF-16 offsets. CTX-01 can read exact frozen Revisions in a single authorization/read boundary. See `proposal.md` and `specs/evidence-domain/spec.md` for scope and behavior.

## Goals / Non-Goals

**Goals:** Give durable citations stable identity and precise source location independent of Retrieval indexes; resolve historical source only under current authorization; make successful Turn persistence composable with Evidence.

**Non-Goals:** Implement an Agent Run, Evidence selection UI, claim graphs, scoring, or source-body snapshots; change CTX refresh or RET index semantics.

## Decisions

### Identity and locator model

Use three Evidence tables and one Citation relation set. Evidence deduplication is scoped to one Turn: normalized `(session_id, turn_id, page_id, revision_id, granularity, complete ordered locator)` is unique, so same-Turn duplicate candidates reuse an ID while later Turns establish independent ownership. Knowledge identities are opaque values; never add a foreign key to `workspace_nodes` or `page_revisions`, because permanent Knowledge deletion must remain possible.

```mermaid
erDiagram
  SESSION ||--o{ EVIDENCE_RECORD : owns
  SESSION_TURN ||--o{ EVIDENCE_RECORD : produced_by
  EVIDENCE_RECORD ||--o{ EVIDENCE_SPAN : locates
  SESSION_TURN ||--o{ CITATION : owns
  SESSION_MESSAGE ||--o{ CITATION : anchors
  CITATION ||--o{ CITATION_EVIDENCE : cites
  EVIDENCE_RECORD ||--o{ CITATION_EVIDENCE : referenced_by
  EVIDENCE_RECORD {
    uuid id PK
    uuid session_id FK
    uuid turn_id FK
    uuid owner_id
    uuid workspace_id
    uuid page_id
    uuid revision_id
    string granularity
    string retention_basis
    datetime created_at
  }
  EVIDENCE_SPAN {
    uuid evidence_id PK,FK
    int ordinal PK
    json block_path
    string block_id
    json text_path
    int start_cp
    int end_cp
    string fragment_hash
  }
  CITATION {
    uuid id PK
    uuid session_id FK
    uuid turn_id FK
    uuid message_id FK
    int message_order
    string anchor_key
  }
  CITATION_EVIDENCE {
    uuid session_id PK,FK
    uuid turn_id PK,FK
    uuid citation_id PK,FK
    uuid evidence_id PK,FK
    int evidence_order
  }
```

`EvidenceRecord` describes one Page and one exact Revision. `granularity=page` has no spans; `block` has one or more whole-block locators; `fragment` has one or more ordered verified spans. SQL checks enforce these local shape rules where portable; a domain validator additionally checks every span against decoded BlockNote JSON. Span identity uses `block_path` and `text_path`, not Block ID alone. Half-open codepoint offsets are canonical; UTF-16 values are derived for browser selection and never stored as an alternate truth. Multi-Block evidence is an ordered span set under one Evidence ID. Repeated source evidence is deduplicated only within the same Turn by `(page_id, revision_id, granularity, normalized complete locator fingerprint)`; separate Turns retain independent Evidence identities. Separate Citation positions retain separate IDs and may reference the same Evidence within their owning Turn.

Citation identity is an application-generated UUID. `anchor_key` is an opaque, unique-within-message stable marker from the structured business-message representation; visual `[1]`, `[2]` numbers are computed in `message_order`. Do not parse model-authored Markdown numbering. A Citation can link to many Evidence rows; unique constraints prevent duplicate links while `evidence_order` preserves display order. Add minimal composite uniqueness on `(session_id, turn_id, id)` for messages, Evidence, and Citations, plus composite foreign keys so a Citation's message and every linked Evidence belong to that same Session and Turn. `anchor_key` is unique per message. Citation/Evidence FKs are only to Session-owned rows, Turn, Message, and each other.

### Transaction composition and lock order

The future Run Manager (out of scope) owns the outer Unit of Work. It validates the successful Turn envelope and Session CAS, then invokes the existing Session commit and an Evidence persistence port with the same SQLAlchemy `Session`; those services flush but never commit independently. Evidence validates that every candidate is in the frozen formal-source map and retention-eligible, inserts Evidence/spans/Citations/links, and the outer owner commits once. Any failure rolls everything back. Existing idempotency remains in SES-01: owner check first, same Run ID and same approved durable digest returns the prior Turn, mismatched digest rejects, and only then history-version CAS. The digest includes approved persisted Evidence/Citation descriptors, never transient text or its hash.

Lock order remains Workspace → Context → Session → Session-owned Turn/message/Evidence rows. Evidence persistence must not acquire Knowledge locks in reverse order. Resolver access is a read-only Knowledge operation in one Knowledge consistency UoW, using the existing Workspace authorization boundary and exact-revision lookup; it returns no partial spans. For cross-domain resolution, authorize and read exact Revision data in the same transaction/lock boundary rather than checking authorization in one service and reading later. PostgreSQL uses a Workspace `FOR SHARE` lock under READ COMMITTED for this operation: the lock serializes it against Knowledge writers, while statement-level fresh reads ensure a reader that waited behind a trash/delete commit does not reuse a pre-wait snapshot. SQLite uses the existing `BEGIN IMMEDIATE` serialized UoW. The read is therefore ordered before or after the writer and returns a complete authorized result or fails closed. Other Session read contracts retain their existing REPEATABLE READ behavior.

Successful-Turn commit also revalidates every frozen formal Page/Revision after owner/idempotency/history checks and while holding the Workspace write lock. A source that has become trashed, deleted, or unavailable aborts the full Turn transaction; a still-available older frozen Revision remains valid even when a newer Revision exists.

```mermaid
sequenceDiagram
  participant RM as Future Run Manager
  participant SS as Session commit service
  participant ES as Evidence persistence port
  participant DB as Shared SQLAlchemy UoW
  RM->>DB: Begin; authorize owner; lock Workspace → Context → Session
  RM->>SS: Validate and stage successful Turn/messages (flush only)
  RM->>ES: Validate retained/cited candidates against frozen source map
  ES->>DB: Insert Evidence, spans, Citation anchors and links (flush only)
  RM->>DB: Commit once
  alt any validation/write fails
    RM->>DB: Roll back entire Turn and Evidence set
  end
```

Evidence is owned by Session and Turn. Deleting a Session cascades its Evidence, spans, Citations, and links. Page/Revision deletion leaves opaque references, which resolve as unavailable. There is no retention of source body. Current Page title/path may only be returned after current authorization, and the captured old Revision is never substituted with current content.

### Candidate, durable Evidence, and Citation boundaries

An `EvidenceCandidate` is an in-memory Run value containing proposed source identities and locators; it is not an ORM row and is discarded on failure/cancel. `PersistedEvidence` is admitted only when explicitly retained or referenced by a Citation and when the captured Page/Revision/span validates. Deduplication is performed only within the target successful Turn; it compares normalized Page/Revision identity and every ordered locator field, never text hash alone. `CitationCandidate` refers to turn-local stable Evidence IDs plus a structured message anchor; it cannot manufacture an identity from an arbitrary model number. Database composite constraints enforce message/Citation/Evidence Session and Turn agreement. If candidate origin/retention eligibility cannot be established, omit the entire affected source-bearing item and reject links to it. This conservative policy prevents temporary editor selections or pasted material from surviving through derived strings.

### Resolution API and unavailable states

Expose an application operation accepting authenticated actor + Citation/Evidence IDs, not client-supplied owner/workspace identities. It resolves all linked Evidence in one consistent read; validates current owner/workspace, active Page, exact Revision, paths, codepoint boundaries and fragment hashes; and returns an all-or-nothing list. Public status may distinguish `unavailable` from `available`, but must not reveal whether a hidden Page was deleted, revoked, or never existed. On current authorization failure, no title, path, body, or partial Evidence span is returned. Rename/move metadata is read live only if authorized; source text always comes from the captured Revision.

```mermaid
sequenceDiagram
  participant UI as Citation reader
  participant API as Evidence resolver
  participant K as Knowledge exact-source port
  participant DB as Consistent DB snapshot
  UI->>API: Resolve stable citation ID (authenticated actor)
  API->>DB: Load citation/evidence IDs within owner's Session scope
  API->>K: Resolve exact Page + Revision + locator set
  K->>DB: Authorize Workspace/Page and verify exact revision and spans
  DB-->>K: All source blocks or unavailable
  K-->>API: All-or-nothing authorized result
  API-->>UI: Current authorized metadata + captured source, or opaque unavailable
```

## Risks / Trade-offs

- **Opaque references outlive Knowledge rows** → required so deletion is not blocked; return an opaque unavailable state and never retain copied source text.
- **Authorization changes between lookup and body read** → use one Knowledge consistency UoW and final exact-source validation; no split check/read calls.
- **BlockNote shape changes** → retain locator schema/version and verify against the immutable Revision; add compatibility tests before changing traversal.
- **Evidence dedup may conflate overlapping spans if under-specified** → canonicalize full ordered locator tuples and fragment hashes, not text alone.
- **Citation anchoring requires structured message support** → add a stable anchor field to the business message contract; display numbering remains derived.
- **Future Session deletion and successful Turn composition** → Session owns all Evidence tables with database cascades; the outer transaction owner is the only committer.

## Migration Plan

Add Evidence tables and composite Session message uniqueness in an Alembic revision after current `0010_session_domain`; register models and extend `sqlite_to_postgres.py` in the same implementation change. Test empty and populated SQLite-to-PostgreSQL migration in isolated databases, including all Evidence locator shapes and Citation links. Rollback is schema-only while the feature is not enabled; once records exist, downgrade must be blocked or use an explicit data export because dropping evidence would lose citations. No real database migration occurs during Propose.

## Open Questions

None for the confirmed Evidence behavior. The precise frontend transcript wiring is deferred to the later Agent workspace, while this Change defines the stable business-message anchor and resolver contract.

## References

- PaperQA2 reference design: evidence-backed answers and citations, [official repository README](https://github.com/Future-House/paper-qa/blob/main/README.md).
- Open Notebook reference design: source identities remain distinct from generated notes/insights, [official citation guide](https://github.com/lfnovo/open-notebook/blob/main/docs/3-USER-GUIDE/citations.md).
- Folio-specific extension: use RET-01 revision-local block paths and verified codepoint spans; external projects do not provide Folio's owner, frozen-Revision, or deletion semantics.
