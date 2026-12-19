# Session Domain Specification

## Purpose

Defines owner-scoped, Workspace-bound Sessions with explicit Run source freezing, linear successful history, and selective persistence that cannot grant or bypass Knowledge authorization.

## Requirements

### Requirement: Manage Sessions by recent successful activity
Folio SHALL support creating, renaming, switching, listing, and permanently deleting Sessions. Lists SHALL be scoped to the authenticated Workspace and ordered by most recent successful conversational activity.

#### Scenario: List recent Sessions
- **WHEN** the owner opens Sessions for a Workspace
- **THEN** Folio lists only that owner's Sessions bound to that Workspace in descending recent-success order

#### Scenario: Rename a Session
- **WHEN** the owner renames one of their Sessions
- **THEN** the title persists without changing the Session's Workspace, message order, or saved history

#### Scenario: Permanently delete a Session
- **WHEN** the owner confirms deletion of a Session
- **THEN** Folio permanently removes only that Session's data and does not place it in a trash/recovery flow

### Requirement: Keep Session conversation history linear
Folio SHALL append successful user/assistant business messages in one immutable order. Users SHALL NOT branch, edit prior messages, or regenerate prior turns. Message order SHALL be allocated atomically within the Session.

#### Scenario: Append a successful turn
- **WHEN** a successful turn is committed to a Session
- **THEN** its retained or explicitly omitted business-message records receive the next consecutive positions and prior messages remain unchanged

#### Scenario: Reject a stale history append
- **WHEN** a new Run commit uses a history version older than the Session's current version
- **THEN** Folio rejects the commit without inserting or reordering any Turn or message

### Requirement: Commit successful Turns atomically and idempotently

Folio SHALL atomically commit Run success, Turn, compliant messages/history, frozen basis, eligible Evidence/Citations/Proposals and Session activity/sequence. Failed/cancelled Runs SHALL append no Turn or pending content. Owner checks SHALL precede replay; authorized Run ID/canonical persisted-result digest replay detection SHALL precede stale history-version rejection.

#### Scenario: Persist one successful Run result
- **WHEN** the Run Manager submits a complete result while holding the current Run fence
- **THEN** Folio stores the Run, Turn and all eligible dependent records together, advances Session history/activity metadata, and applies an eligible automatic title

#### Scenario: Roll back a failed Turn commit
- **WHEN** any write in a successful-Turn transaction fails
- **THEN** no Run success, Turn, message, model-history state, sequence, title, or activity update from that commit becomes visible

#### Scenario: Replay the same commit after response loss
- **WHEN** an authorized owner resubmits the same Run ID and identical canonical persisted-result digest, even with an old expected history version
- **THEN** Folio returns the original Run and Turn without duplicating records

#### Scenario: Reject conflicting duplicate Run ID
- **WHEN** an authorized owner submits an existing Run ID with different eligible persisted content, retention annotations, or frozen policy
- **THEN** Folio rejects the replay and leaves the committed Run and Turn unchanged

#### Scenario: Do not expose another owner's idempotent result
- **WHEN** a caller submits a Run ID belonging to a Session they do not own
- **THEN** Folio returns the ordinary unavailable-resource response before revealing whether that Run ID exists

#### Scenario: Cancellation competes with the success commit
- **WHEN** a cancellation request races the Run's atomic transition into Committing
- **THEN** the winning database transition is authoritative; once Committing wins, cancellation cannot partially roll back or relabel the Turn

#### Scenario: Committed success survives a lost response
- **WHEN** the success transaction committed but the client did not receive the terminal event
- **THEN** status/retry returns the original successful Run and Turn, and no later exception changes the persisted success into failure

### Requirement: Persist only permitted, source-aware history content
Folio SHALL keep business messages separate from native model history. It SHALL persist content only when its retention class and provenance are known and permitted. Formal Knowledge bodies SHALL NOT be duplicated where source references suffice. Raw sensitive tool results SHALL be omitted by default. Unknown or unreliable provenance/derivation SHALL cause affected content to be omitted.

#### Scenario: Store formal source references without copied body
- **WHEN** a successful Turn uses formal Knowledge content
- **THEN** retained history records permitted source references/citations rather than duplicating the original Page body

#### Scenario: Omit sensitive or unclassified tool results
- **WHEN** a tool result is marked sensitive or its provenance/retention class is unknown
- **THEN** its raw content is not persisted and dependent content with uncertain derivation is omitted

### Requirement: Exclude transient inputs and their derivatives from persistence
Run-level editor text, selections, and pasted material SHALL NOT be persisted directly or indirectly through business-message bodies, tool results, logs, content digests, or serialized model history. Content that may derive from transient input SHALL be omitted when its derivation cannot be reliably separated.

#### Scenario: Exclude transient input and derivatives
- **WHEN** a successful Run used transient editor content, a selection, or pasted text
- **THEN** that text and any content whose derivation cannot be reliably separated are omitted from business history, native history, logs, tool-result persistence, and content digests

### Requirement: Preserve native model-history protocol integrity
When Folio persists native model history, it SHALL preserve a complete valid ordered sequence and complete tool-call/return groups. If required content is excluded, Folio SHALL omit the whole native-history payload and record its retention state.

#### Scenario: Preserve native protocol integrity
- **WHEN** native model history is persisted
- **THEN** it is a complete valid ordered message sequence with complete tool-call/return groups; if policy excludes any required content, Folio omits the whole native-history payload and records its omission state

### Requirement: Keep business transcript available independently of native history
Native model history MAY be partially or wholly omitted and MAY later be incompatible. Its absence or incompatibility SHALL NOT prevent authorized business transcript records from being displayed.

#### Scenario: Load transcript when model history is absent or incompatible
- **WHEN** native model history was omitted, is corrupt, or uses an unsupported serialization version
- **THEN** Folio reports the explicit model-history state while still returning authorized business transcript records

### Requirement: Store source authorization and replay metadata with history
Folio SHALL record formal source provenance, retention state/class, and replay eligibility metadata for persisted content. Session ownership SHALL NOT substitute for current Knowledge authorization. Content requiring source authorization SHALL be withheld from display and model replay unless current owner, Workspace, source availability, and required source access checks succeed. Unprovenanced content SHALL NOT be eligible for replay. SES-01 SHALL NOT implement full history assembly.

#### Scenario: Display source-bound historical content after access revocation
- **WHEN** a business message references a Page/Revision that is no longer active, available, or authorized
- **THEN** Folio withholds the source-bound content or shows an unavailable marker and never reads a replacement Revision

#### Scenario: Do not replay history as an authorization grant
- **WHEN** a future caller prepares model history from a Session
- **THEN** it must validate stored provenance and current authorization instead of blindly replaying the saved native bundle

#### Scenario: Keep transcript reads separate from Knowledge reads
- **WHEN** an owner reads the Session transcript without starting a Run
- **THEN** Folio authorizes the Session and applies source-bound display checks but does not expand Scope or retrieve additional Knowledge

### Requirement: Respect the boundary between frozen Revisions and current Retrieval indexes
SES-01 SHALL NOT create historical Retrieval indexes. Since RET-01 serves only a current valid indexed Revision, a search result whose Revision does not equal the effective frozen Page Revision SHALL NOT be treated as a valid candidate for that frozen source. Future Tool Gateway/Context Engineering MUST use an authorized exact-Revision read or report the source unavailable/stale; it SHALL NOT substitute the current indexed Revision silently.

#### Scenario: Search index is newer than a frozen Session source
- **WHEN** the Session Scope freezes Revision N but RET-01 only indexes Revision N+1
- **THEN** the N+1 candidate is not accepted as evidence for the frozen source, and no historical vector index is assumed

### Requirement: Freeze mode and approved capabilities per Run
Each Run preparation SHALL capture one supported Agent mode and its server-approved capability identifiers. Client payloads SHALL NOT supply capability implementations. Later Session configuration changes SHALL affect later preparation only.

#### Scenario: Change mode between Runs
- **WHEN** the owner switches Session mode
- **THEN** later preparation uses the new mode while prior Turn metadata remains unchanged

#### Scenario: Reject client-supplied capability implementations
- **WHEN** a client supplies an unregistered capability or implementation path
- **THEN** Folio rejects it and resolves capabilities only from the server-side allowlist

### Requirement: Generate a simple Session title after the first successful user message
Folio SHALL derive a bounded default title from the first successfully committed user message whose content is approved for persistence. An owner-supplied rename SHALL take precedence.

#### Scenario: Title after an eligible successful turn
- **WHEN** an eligible first user message is committed to an untitled Session
- **THEN** Folio derives a bounded plain-text title from that retained message

#### Scenario: Do not derive title from omitted or failed content
- **WHEN** the first attempted Run fails, is cancelled, or its user content is omitted by retention policy
- **THEN** that content does not appear in the title

### Requirement: Delete only Session-owned data permanently
After explicit confirmation, deleting a Session SHALL permanently remove only that Session's configuration, overrides, Turns, business messages, sources, and native-history records. It SHALL NOT delete or modify Workspace Knowledge or other Sessions. No Session trash/recovery is provided.

#### Scenario: Delete a Session with saved history
- **WHEN** the owner confirms deletion of one Session
- **THEN** only that Session and its dependent rows are removed and all Knowledge and other Session data remains unchanged

#### Scenario: Reject cross-owner deletion
- **WHEN** a caller attempts to delete a Session outside the authenticated owner or Workspace
- **THEN** Folio returns a non-disclosing unavailable-resource response and deletes nothing

### Requirement: Exclude advanced Session history features from SES-01
Session history SHALL remain linear and SHALL NOT support search, archive, branch, prior-message edit, or history regeneration. RTM-01 adds real Run execution without changing those exclusions.

#### Scenario: Request an unsupported history or execution operation
- **WHEN** a user attempts to branch, search, archive, edit, or regenerate prior messages, or requests an execution operation not provided by RTM-01
- **THEN** the operation is unavailable and persisted linear history remains unchanged

### Requirement: Bind each Session directly to one authenticated Workspace
Folio SHALL create and manage a Session under exactly one authenticated owner and Workspace, without requiring a Context entity or identifier.

#### Scenario: Create a Session in a Workspace
- **WHEN** an authenticated owner creates a Session in an accessible Workspace
- **THEN** the Session is owned by that Workspace and can be listed, opened, and deleted through Workspace-scoped routes

#### Scenario: Reject a Session from another Workspace
- **WHEN** a caller requests a Session outside the authenticated owner's Workspace
- **THEN** Folio returns the normal unavailable-resource response without exposing Session data

### Requirement: Store Goal and Instructions on the Session
Folio SHALL store editable Goal and Instructions on each Session; a Run SHALL freeze their values at admission and later edits SHALL affect only subsequent Runs.

#### Scenario: Create a Session without Goal or Instructions
- **WHEN** an owner creates a new Session and leaves the optional fields empty
- **THEN** the Session is usable and its Run receives empty Goal and Instructions

#### Scenario: Change instructions during an admitted Run
- **WHEN** the owner changes Session Goal or Instructions after a Run has been admitted
- **THEN** that Run continues using its frozen values and a later Run uses the updated values

### Requirement: Apply `@` source selectors only to one Run
Folio SHALL accept Page and Folder mentions as Run input. Without mentions, internal retrieval SHALL cover the authorized current Workspace; with mentions, retrieval SHALL be restricted to their resolved Pages for that Run.

#### Scenario: Search the Workspace without mentions
- **WHEN** an owner starts a Run without `@` selectors
- **THEN** registered internal search tools can search only active Pages authorized in the current Workspace

#### Scenario: Restrict a Run to mentioned sources
- **WHEN** an owner starts a Run with one or more valid Page or Folder mentions
- **THEN** internal search and formal reads are restricted to the deduplicated Pages resolved from those mentions

#### Scenario: Resolve a Folder mention
- **WHEN** a Run is admitted with a Folder mention
- **THEN** Folio resolves its active descendant Pages, including nested Page descendants, under the Workspace consistency boundary

#### Scenario: Reject an invalid or unauthorized mention
- **WHEN** a Run includes a missing, trashed, foreign, or otherwise unauthorized Page or Folder
- **THEN** admission fails closed and does not broaden the source range

### Requirement: Freeze the complete context-independent Run input basis
Each admitted Run SHALL persist an immutable basis containing the Session Goal/Instructions version, Workspace and Session identity, selected mode, approved capabilities, explicit selectors, resolved Page/Revision set, search policy, and a stable fingerprint. Successful Turns SHALL retain a reference to that basis.

#### Scenario: Preserve the basis after Session changes
- **WHEN** Session settings or Knowledge change after a Run is admitted
- **THEN** the Run and its successful Turn retain their original frozen basis and later Runs resolve a new basis

#### Scenario: Keep historical execution bases independent of Knowledge retention
- **WHEN** a source Page is permanently deleted after a successful Turn
- **THEN** its historical basis preserves non-sensitive source identity without a foreign key that blocks deletion or a copied Page body

### Requirement: Migrate legacy Context instructions and Run history
Folio SHALL copy each bound Context's published Goal and Instructions into its Sessions. Legacy Focus/Scope selections and search overrides SHALL be retained only in the historical Run/Turn bases that used them; they SHALL NOT constrain new Runs. A Context with no Sessions SHALL NOT create a new product object.

#### Scenario: Migrate Sessions sharing one Context
- **WHEN** several Sessions reference one Context and have historical Runs with different effective selectors or policies
- **THEN** each Session receives the published Goal/Instructions while each historical Run keeps its own original frozen basis

#### Scenario: Start a new Run after migration
- **WHEN** an owner starts a new Run in a migrated Session without `@` selectors
- **THEN** the Run uses the current Workspace-wide source range and established mode defaults, not legacy Focus/Scope selectors or overrides

#### Scenario: Migrate a Context with no Sessions
- **WHEN** a Context has no bound Session at migration time
- **THEN** no Session or Workspace configuration is fabricated from it

### Requirement: Retain established linear history and successful Turn semantics
Folio SHALL preserve the existing linear transcript, selective model-history persistence, idempotent successful Turn commit, and Session-owned deletion semantics after removing Context binding.

#### Scenario: Delete a Session after V2 migration
- **WHEN** its owner confirms permanent Session deletion
- **THEN** Folio removes that Session's configuration, Runs, Turns, messages, Evidence, Citations, and Proposals without deleting Workspace Knowledge or another Session's data
