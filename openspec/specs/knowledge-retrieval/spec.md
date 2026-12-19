# Knowledge Retrieval Specification

## Purpose

Provide authorized, version-consistent retrieval of saved Folio knowledge with explainable Page-level sources and a safe literal-search fallback.

## Requirements

### Requirement: Keep Retrieval separate from existing knowledge search

Folio SHALL expose a distinct Retrieval API on PostgreSQL while retaining the existing Knowledge Base search API and its literal matching, single-Chinese-character, title-priority and tag-filter behavior. SQLite SHALL continue to support existing Knowledge Base features and literal search and SHALL NOT offer Retrieval.

#### Scenario: Existing search still matches one Chinese character
- **WHEN** an owner uses the existing search API for a single Chinese character
- **THEN** its existing literal matching and result ordering remain unchanged on SQLite and PostgreSQL.

#### Scenario: Retrieval is unavailable on SQLite
- **WHEN** an authenticated owner requests Retrieval using a SQLite Knowledge Base
- **THEN** the API reports Retrieval as unsupported and the existing search and editing APIs remain available.

### Requirement: Restrict each retrieval to an authorized Page scope

Retrieval MUST derive identity from trusted authentication, verify the selected Workspace and each explicit Page or tag, and search only active Pages in the authorized scope. Caller-supplied scope SHALL only narrow permission and SHALL NOT select a database identity, Generation or Chunk.

#### Scenario: Reject forged identity or resource
- **WHEN** a caller supplies a foreign Workspace, Page or tag, or attempts to choose an owner or Generation
- **THEN** the request is rejected or the resource is treated as unavailable without disclosing foreign knowledge.

### Requirement: Revalidate sources before returning candidates

Retrieval MUST recheck authorization and Page state before returning candidates. Provider calls MUST finish before the fresh response snapshot. Coverage, ranking, sources, and display metadata MUST use that snapshot, protected through assembly. Conflicts receive bounded retries and then fail without candidates.

#### Scenario: Scope is revoked during retrieval
- **WHEN** a Page becomes unauthorized, trashed, deleted or changes its current input while query embedding is in progress
- **THEN** the final snapshot re-resolves authorization and coverage, excludes inaccessible or stale candidates, and follows current-scope fallback rules.

#### Scenario: A source changes during final response assembly
- **WHEN** a Page edit, trash, deletion, Workspace ownership change or other authorization change races with final candidate and source resolution
- **THEN** the response is assembled from a snapshot protected against those writes, or the conflicting snapshot is retried without returning its stale candidates.

#### Scenario: Retrieval cannot establish a stable snapshot
- **WHEN** relevant writes conflict with every permitted final-snapshot attempt
- **THEN** Retrieval returns `409 scope_changed` after the configured bounded retry limit and returns no candidate from a stale snapshot.

#### Scenario: A newer Page input is not indexed yet
- **WHEN** the final snapshot observes an active Page whose current revision, title or lifecycle has no complete active Generation
- **THEN** the entire authorized request uses current literal fallback and does not return chunks from an older Generation.

### Requirement: Preserve explicit empty scopes

An explicitly empty or empty-authorized Page selection MUST return no results without querying the model or index.

#### Scenario: Empty scope does not broaden access
- **WHEN** an authorized request explicitly selects no Pages or its authorized tag intersection is empty
- **THEN** the response is empty, reports zero eligible Pages and makes no embedding request.

### Requirement: Build deterministic structure-aware source chunks

The indexer SHALL derive chunks deterministically from a specified immutable saved body, corresponding Page title and heading context. It MUST NOT combine different Pages or unrelated sections. Headings provide context rather than standalone ordinary chunks; adjacent blocks and natural boundaries SHALL be combined within configured token limits without fixed overlap.

#### Scenario: A chunk respects a section boundary
- **WHEN** a Page contains multiple headings and adjacent blocks
- **THEN** chunks preserve their relevant section context and do not combine unrelated sections.

### Requirement: Preserve structured content during chunking

Lists and code blocks SHALL remain intact when possible; oversized tables SHALL be split by rows with their headers retained. Oversized supported content SHALL be split without source loss or exceeding the model limit. Unsupported content that cannot be indexed completely SHALL fail explicitly without activating a partial generation.

#### Scenario: Split structured and long content without loss
- **WHEN** a saved Page has nested lists, long code, a table larger than the limit, and multilingual text
- **THEN** its chunks retain representable structure and source coverage, table fragments retain their header, and all embedding inputs respect the configured limit.

### Requirement: Represent Pages without an ordinary body chunk

An empty or heading-only Page SHALL remain eligible for lexical Page discovery without a fabricated ordinary Chunk or source range.

#### Scenario: Blank Page stays searchable by title
- **WHEN** a Page has no indexable body text
- **THEN** it has no ordinary body Chunk, its title remains eligible for keyword retrieval, and its title enters embedding input only after an indexable body exists.

#### Scenario: Standalone heading is not fabricated as a body Chunk
- **WHEN** a Page or section contains only a heading and no indexable body
- **THEN** the heading does not become an ordinary body Chunk and lexical Page discovery remains possible without a fabricated source range.

### Requirement: Trace every body Chunk to its original revision

Each body Chunk MUST carry one or more verifiable source references to its Workspace, Page, saved revision, original Block location and half-open text range. References SHALL distinguish repeated Block IDs by structural occurrence and preserve multiple sources even when text or hashes match.

#### Scenario: Repeated IDs and duplicate text remain distinct
- **WHEN** one saved revision contains repeated Block IDs or identical text at different structural positions
- **THEN** each source occurrence is distinguishable and no occurrence is overwritten merely because its ID or content hash matches another.

### Requirement: Preserve source coordinate semantics

Source ranges MUST use Unicode code points against original text and SHALL convert explicitly to UTF-16 when requested by a browser. Synthetic title, heading or formatting context MUST NOT be represented as a fabricated body source.

#### Scenario: Unicode source ranges round trip
- **WHEN** a source contains Chinese, English, Emoji or combining characters
- **THEN** its half-open code-point range resolves against the original revision and converts to the corresponding UTF-16 range without splitting a surrogate pair.

### Requirement: Keep indexing intent atomic with knowledge mutations

On PostgreSQL, every committed mutation affecting a Page's indexed input or retrieval eligibility MUST atomically record or update its index intent in the same transaction and Session as the knowledge mutation. Page creation, body save, historical-body restore, Markdown import, title rename, trash, restore and permanent deletion SHALL be covered.

#### Scenario: Save or batch import rolls back
- **WHEN** saving a Page or importing a batch fails before commit
- **THEN** neither a partial knowledge mutation nor its index intent is committed.

### Requirement: Rebuild only for relevant metadata changes

Tag changes and Page movement SHALL NOT schedule a new embedding solely for that change. A Page title change SHALL rebuild that Page; a linked target title change SHALL affect eligible keyword matching without rebuilding the referring Page's embedding.

#### Scenario: Title and metadata changes have different effects
- **WHEN** a Page title changes, or its tags or parent changes
- **THEN** the title change invalidates the Page's previous embedding input and schedules its rebuild, while tag and parent changes do not schedule embedding.

#### Scenario: Linked target is renamed
- **WHEN** an authorized linked target is renamed without editing the source Page
- **THEN** the new target title can participate in scoped keyword matching and the source Page's existing embedding is not rebuilt solely for the rename.

### Requirement: Activate only a complete current generation

Folio MUST immediately exclude a generation after a newer body revision, title input change, trash, restore lifecycle change or permanent deletion. A generation SHALL become queryable only after all required chunks and embeddings are validated and a single atomic activation verifies the current Page, revision, title/input fingerprint, lifecycle and execution fence. At most one generation per Page SHALL be queryable under the server-selected V1 profile; no partial generation SHALL be returned.

#### Scenario: A newer save wins over an older Worker
- **WHEN** revision 5 is building and revision 6 or a new title is committed before activation
- **THEN** revision 5's generation cannot activate or appear in a result.

#### Scenario: A restored Page retains the same body revision
- **WHEN** a Page is trashed and restored without a body revision change
- **THEN** the old lifecycle is ineligible and the restored Page requires a freshly validated generation.

#### Scenario: A partial batch or failed dimension check cannot activate
- **WHEN** an embedding batch is incomplete, times out or contains a vector other than 1024 dimensions
- **THEN** no chunk from that generation becomes queryable and the failure follows retry policy.

### Requirement: Process index jobs reliably

Folio SHALL use a unified IndexJob for Page creation, ordinary save, body restore, title change, manual rebuild and cleanup intent. An independent Worker SHALL initially process one Page at a time, debounce pending work toward the latest input, batch embeddings within that Page, and use leases, heartbeats, fencing and idempotent writes. Automatic retry SHALL be finite; an authorized owner SHALL be able to retry an exhausted failure.

#### Scenario: Rapid edits converge on current input
- **WHEN** multiple saved changes arrive before or during a build
- **THEN** queued work is coalesced toward the latest intent and earlier work cannot activate over it.

#### Scenario: Expired Worker lease is fenced
- **WHEN** a Worker loses its lease and another Worker claims the job
- **THEN** the old Worker cannot write or activate using its expired execution token.

#### Scenario: Exhausted failure is retried by an authorized owner
- **WHEN** automatic attempts are exhausted and the owner requests retry
- **THEN** a new eligible attempt is scheduled without creating multiple queryable generations; a foreign caller cannot retry it.

### Requirement: Remove retired and deleted derived content

After a replacement generation activates, Folio SHALL retire the old generation and delete its chunks and vectors without a fixed historical retention window while preserving necessary build and task records. Permanent Page deletion MUST revoke visibility, cancel work and record a durable cleanup intent in the deletion transaction; the Worker SHALL physically remove derived data asynchronously and SHALL NOT reactivate the deleted Page.

#### Scenario: Permanent deletion races with a Worker
- **WHEN** a Page is permanently deleted while a Worker is embedding or writing its chunks
- **THEN** it immediately leaves all retrieval results, the late Worker is fenced, and cleanup eventually removes its derived chunks and vectors.

#### Scenario: Cleanup fails and is retried
- **WHEN** physical cleanup fails after visibility is revoked
- **THEN** the old content remains unqueryable and a durable cleanup intent remains available for retry.

### Requirement: Use the fixed embedding configuration

V1 SHALL use the fixed Qwen3-Embedding-0.6B model through the Ollama provider with 1024-dimensional vectors. The model artifact, input template, chunker version and relevant configuration SHALL have a reproducible fingerprint; Page title, section context and chunk body SHALL participate in each nonempty body chunk's embedding input. V1 SHALL NOT require a multi-provider management system or dual-profile online migration.

#### Scenario: A different model or malformed batch is detected
- **WHEN** the configured model identity, fingerprint or vector dimensions differ from the recorded input contract
- **THEN** the build fails safely and the incompatible generation is not activated.

### Requirement: Return current scoped retrieval candidates

For a fully indexed authorized scope, Retrieval SHALL combine pg_trgm keyword and pgvector candidates using keyword-dominant weighted RRF, apply tag filters and return bounded candidates with Folio Page, current revision and verified source information. Current title and ancestor path SHALL come from authorized business data.

#### Scenario: Current title and path survive metadata changes
- **WHEN** an indexed Page or ancestor is renamed or moved and its title rebuild is ready if applicable
- **THEN** Retrieval displays current authorized title and path rather than stale copied metadata.

#### Scenario: Candidate is not an answer
- **WHEN** Retrieval returns matching source candidates
- **THEN** the response identifies them as candidates and makes no claim that they are sufficient evidence to answer.

### Requirement: Expand adjacent chunks within their authorized Page

Eligible adjacent chunks SHALL be expanded dynamically within the same authorized Page and generation, subject to configured bounds. Expansion MUST retain source boundaries and MUST NOT introduce another Page.

#### Scenario: Expansion reaches a Page boundary
- **WHEN** a matching Chunk has adjacent Chunks
- **THEN** expansion uses only allowed neighbors in the same active Generation and preserves their verified sources.

### Requirement: Fall back for an incomplete authorized scope

Before selecting a ranking path, Folio MUST check coverage only for the request's active authorized Page scope after its tag and Page filters. If any eligible Page lacks the latest complete generation, the entire request SHALL use scoped literal search, report degraded status and coverage, and SHALL NOT merge its ranking with hybrid results. When the scope becomes fully ready, subsequent requests SHALL resume hybrid retrieval. Old revisions SHALL never be returned.

#### Scenario: One of several selected Pages is not ready
- **WHEN** a request includes an active Page whose latest input has not been completely indexed
- **THEN** the whole request uses current scoped literal search, identifies the incomplete coverage and returns no old generation.

#### Scenario: An unrelated Page is not ready
- **WHEN** an unselected, unauthorized or tag-excluded Page is awaiting indexing
- **THEN** that Page does not force the current request to degrade.

#### Scenario: Scope becomes complete
- **WHEN** all eligible Pages have a complete current generation
- **THEN** the next eligible request uses hybrid retrieval instead of the literal fallback.

### Requirement: Preserve the future dynamic model catch-up boundary

V1 SHALL serve only its fixed server-selected Profile and SHALL namespace Page states, jobs, generations, activation uniqueness and generation cleanup by Profile. V1 MUST NOT require or claim a model upgrade implementation. The design SHALL retain a future compatibility contract for dynamic catch-up, current coverage verification, and atomic switching across Profiles. Different vector dimensions require compatible storage and indexes.

#### Scenario: V1 cleanup respects the Profile boundary
- **WHEN** a retired generation is cleaned after a V1 activation
- **THEN** cleanup targets that generation and Profile and cannot delete another generation or another Profile's data.

#### Scenario: Future upgrade cannot switch incomplete coverage
- **WHEN** a future new Profile is incomplete, fails, or a Page changes during catch-up
- **THEN** the old current Profile remains serving until all current active Pages are revalidated at an atomic cutover; this scenario is a compatibility obligation, not a V1 feature.

#### Scenario: Future catch-up includes Pages created after the baseline scan
- **WHEN** a future candidate Profile is building and a Page is created, edited, restored or deleted after scanning starts
- **THEN** the candidate scope tracks the current committed inputs and cutover rechecks all active Pages under a shared write barrier. A cutover cannot mix Profile results. This scenario records a future compatibility obligation.

#### Scenario: Future rollback requires current coverage
- **WHEN** a future cutover has occurred and the prior Profile no longer covers current inputs
- **THEN** switching back to stale vectors is rejected. The prior Profile requires renewed current coverage or scoped literal fallback during recovery. This scenario records a future compatibility obligation.

### Requirement: Migrate SQLite business data before retrieval backfill

This change SHALL deliver an isolated-tested, offline business migration tool and cutover runbook before Retrieval can be enabled on migrated business data. Migration MUST freeze source writes, capture a consistent SQLite snapshot including committed WAL data, preserve identities and knowledge semantics, and verify data integrity and authorization before opening PostgreSQL writes. Actual cutover requires separate authorization.

#### Scenario: Business migration preserves existing knowledge
- **WHEN** an operator migrates a consistent SQLite snapshot to an empty PostgreSQL target
- **THEN** Workspace and owner identities, tree and Page revisions, tags, links including broken targets, trash, import records and applicable Demo data are preserved and verified before cutover.

#### Scenario: Failed migration or target conflict
- **WHEN** transfer, integrity verification or cutover before PostgreSQL writes fails
- **THEN** the SQLite source remains recoverable, migration can be safely retried, and no existing target data is silently overwritten.

#### Scenario: Rollback after PostgreSQL accepts writes
- **WHEN** PostgreSQL has accepted business writes after cutover
- **THEN** Folio MUST NOT silently fall back to stale SQLite; recovery requires a separately authorized, validated reverse migration or reconciliation, or a forward repair.

#### Scenario: Backfill follows verified business migration
- **WHEN** migrated PostgreSQL Pages await Retrieval projection
- **THEN** backfill uses idempotent current-version jobs independently of business migration, and incomplete authorized scopes use the existing literal fallback.

#### Scenario: Source writes resume before cutover
- **WHEN** source maintenance is lifted or the source write guard is lost before PostgreSQL accepts writes
- **THEN** the old snapshot is ineligible for cutover until a new consistent snapshot has been taken and verified.

#### Scenario: An interrupted target commit has an unknown outcome
- **WHEN** a connection fails while committing the copy into its dedicated target
- **THEN** the operator may resume only after a complete read comparison confirms the target already matches or is still a verified bootstrap target. A partial or conflicting target is rejected.

### Requirement: Gate backfill on verified business cutover

Projection backfill SHALL use current PostgreSQL business data after cutover and SHALL be independently restartable. It MUST merge with concurrently committed intents, reconcile all current active Pages including zero-Chunk Pages, and preserve immutable business history.

#### Scenario: A Page changes while a backfill cursor passes it
- **WHEN** a Page is created, edited or restored during projection backfill
- **THEN** its current input is either recorded by the business transaction or reconciled on backfill without reviving obsolete work. A Page deleted after scanning cannot regain a searchable generation.

### Requirement: Fence each generation to a job execution

Each generation MUST retain its Job identity and immutable execution fence. Creation, every persisted batch and activation MUST verify the live Job lease and fence under lock, the generation binding, active Page and current revision, title, lifecycle and input. An obsolete execution SHALL NOT write or activate. Cleanup MUST be idempotent and preserve active and unrelated generations.

#### Scenario: An expired worker resumes after re-claim
- **WHEN** Worker A's lease expires, Worker B claims the Job with a higher fence and builds a new generation, and A resumes
- **THEN** A cannot write or activate its generation, B can activate only after full current-input validation, and cleanup cannot delete B's active generation.

#### Scenario: Lease expires while a write waits for a lock
- **WHEN** an execution waits for the required locks until its lease has expired, including before any re-claim
- **THEN** the write or activation fails using database time after lock acquisition, without persisting any batch, extending the lease or changing terminal state.

#### Scenario: An obsolete cleanup is replayed after replacement
- **WHEN** cleanup for G1 is replayed while G2 is the active replacement or belongs to another Profile
- **THEN** cleanup affects only G1 and leaves G2 and its sources queryable when otherwise eligible.

### Requirement: Deduplicate jobs and authorized rebuild requests

Automatic work SHALL coalesce by current input under a unique nonterminal index Job per Page and Profile. Manual rebuild SHALL compare a server-issued intent sequence and persist its predecessor on the accepted Job. Failure retry SHALL have one successor per failed Job. All status and replay responses require current authorization.

#### Scenario: Accepted rebuild response is lost
- **WHEN** an authorized client repeats the same expected intent after the original rebuild completes while its receipt is retained
- **THEN** the original Job and current status are returned without advancing intent again. A new deliberate rebuild requires the newly observed intent.

#### Scenario: Automatic writes and retries converge
- **WHEN** saves race with Worker failure and repeated manual retry for the same failed attempt
- **THEN** the unique pending intent converges on current input, the same failure retry does not create duplicate successors, and superseded jobs cannot activate.

#### Scenario: A stale rebuild has no retained receipt
- **WHEN** the previous rebuild receipt has expired or a business write has advanced the requested intent before a rebuild is ever accepted
- **THEN** the request returns a conflict and schedules no new task.

#### Scenario: Parallel rebuild requests use one intent
- **WHEN** two authorized requests supply the same current intent before any rebuild is accepted and no index Job is pending
- **THEN** one commits the new intent and rebuilding Job, and the other resolves to the same Job. An unrelated in-progress Job prevents acceptance of a new rebuild.

### Requirement: Retain only bounded operational metadata

Retired, failed and superseded generations SHALL have chunks, sources and vectors scheduled for immediate idempotent cleanup. Active data SHALL remain while active. Redacted metadata SHALL follow documented retention deadlines, with exceptions for unresolved failures, live leases, unfinished cleanup and retry receipts. Permanent-delete tombstones SHALL remain until physical cleanup and late-write fencing are verified.

#### Scenario: Retention runs while work is in flight
- **WHEN** retention finds a live lease, an unresolved cleanup or a current active generation
- **THEN** it preserves the required metadata and active data and does not allow an obsolete worker to reactivate deleted content.

#### Scenario: A permanent-delete tombstone becomes safe to remove
- **WHEN** all deleted Page derived data is gone, cleanup is complete, leases are revoked or expired, and late writes are fenced
- **THEN** its tombstone may be removed without permitting the deleted Page's index to reappear.

#### Scenario: A retry receipt outlives a superseded successor
- **WHEN** a completed or superseded retry successor would expire while the original failed Job remains callable
- **THEN** its receipt remains retrievable or both records are removed together. A replay never schedules a second successor.

### Requirement: Execute Agent retrieval modes independently
The Knowledge Retrieval application boundary SHALL provide an explicit server-selected keyword-only or semantic-only path for authorized Agent tools. A mode SHALL execute only its matching ranker and SHALL NOT invoke another mode implicitly; the existing user-facing hybrid endpoint SHALL retain its established hybrid ranking and literal-degraded behavior.

#### Scenario: Keyword-only retrieval is selected
- **WHEN** an authorized Agent invokes keyword search with a server-resolved active Page scope
- **THEN** Folio uses keyword ranking and keyword literal fallback only, and does not generate query embeddings or run vector ranking

#### Scenario: Semantic-only retrieval is selected
- **WHEN** an authorized Agent invokes semantic search with a server-resolved active Page scope
- **THEN** Folio uses vector ranking only and does not run pg_trgm, title/link matching, or literal fallback

#### Scenario: Semantic coverage is incomplete
- **WHEN** the semantic-only request scope contains an active Page without a complete current Generation
- **THEN** Folio returns an explicit incomplete/unavailable status with no candidates rather than using keyword fallback

#### Scenario: Existing hybrid search remains unchanged
- **WHEN** a client invokes the existing user-facing Retrieval endpoint without an Agent method selector
- **THEN** Folio preserves its existing weighted hybrid ranking and whole-request literal fallback semantics

### Requirement: Keep Agent retrieval scope server-authorized
Single-mode Retrieval SHALL accept only the authenticated actor and a server-resolved authorized scope, then apply owner, Workspace, lifecycle and current-Revision filters in the database query. Callers SHALL NOT choose a Dataset, Page outside the frozen scope, Generation, or underlying index identity.

#### Scenario: Reject an out-of-scope Page
- **WHEN** an Agent tool supplies a Page ID outside its frozen authorized scope
- **THEN** the service rejects it without querying or returning that Page's chunks or title

#### Scenario: Return only current authorized revisions
- **WHEN** a candidate's indexed Revision or authorization changes during the Retrieval request
- **THEN** the service follows the existing final consistency revalidation contract and returns no stale or unauthorized candidate
