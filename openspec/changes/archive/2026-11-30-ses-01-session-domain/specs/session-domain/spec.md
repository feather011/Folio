# Spec Delta

## Purpose

Defines owner-scoped, Context-bound Sessions with explicit source freezing, linear successful history, and selective persistence that cannot grant or bypass Knowledge authorization.

## ADDED Requirements

### Requirement: Persist each Session under one authenticated Workspace and fixed Context
Each Session SHALL belong to exactly one authenticated owner, Workspace, and Context in that Workspace. Its Context binding SHALL NOT be changed. A Session SHALL be created only while its Context is active and authorized.

#### Scenario: Create a Session in an owned Context
- **WHEN** an authenticated owner creates a Session for an active Context in the selected Workspace
- **THEN** Folio stores the owner, Workspace, and fixed Context identity

#### Scenario: Reject a Context from another Workspace or unavailable Context
- **WHEN** a caller creates or accesses a Session using a Context outside the authenticated Workspace or no longer active
- **THEN** Folio returns a non-disclosing unavailable-resource response without exposing Session or Context data

### Requirement: Prevent deletion of a Context with bound Sessions
Folio SHALL reject both logical and permanent Context deletion while any Session references that Context. It SHALL NOT automatically cascade-delete Sessions. Session creation and Context deletion SHALL serialize through the same transactional Context boundary.

#### Scenario: Reject Context deletion while a Session is bound
- **WHEN** an owner requests logical or permanent deletion of a Context with one or more bound Sessions
- **THEN** Folio rejects deletion and leaves the Context, Sessions, and their records unchanged

#### Scenario: Serialize Context deletion against Session creation
- **WHEN** Context deletion races creation of a Session for that Context
- **THEN** the shared transaction/lock protocol yields either a committed Session with deletion rejected, or deletion committed with Session creation rejected; it never leaves a Session bound to a deleted Context

### Requirement: Manage Sessions by recent successful activity
Folio SHALL support creating, renaming, switching, listing, and permanently deleting Sessions. Lists SHALL be scoped to the authenticated Workspace and Context and ordered by most recent successful conversational activity.

#### Scenario: List recent Sessions
- **WHEN** the owner opens Sessions for a Context
- **THEN** Folio lists only that owner's Sessions bound to that Workspace and Context in descending recent-success order

#### Scenario: Rename a Session
- **WHEN** the owner renames one of their Sessions
- **THEN** the title persists without changing its Context, message order, or saved history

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
Folio SHALL atomically commit a successful Turn, business-message retention records, frozen run-basis metadata, optional native model-history state, and Session activity/sequence metadata. Failed or cancelled Runs SHALL NOT append a Turn or pending user/assistant/model-history content. Owner authorization SHALL be checked before idempotent replay; for an authorized Session, Run ID/digest replay detection SHALL precede stale history-version rejection.

#### Scenario: Persist one successful Run result
- **WHEN** the future Run Manager submits a complete successful result
- **THEN** Folio stores the Turn and all eligible dependent records together, advances Session history/activity metadata, and applies an eligible automatic title

#### Scenario: Roll back a failed Turn commit
- **WHEN** any write in a successful-Turn transaction fails
- **THEN** no Turn, message, model-history state, sequence, title, or activity update from that commit becomes visible

#### Scenario: Replay the same commit after response loss
- **WHEN** an authorized owner resubmits the same Run ID and identical canonical commit digest, even with an old expected history version
- **THEN** Folio returns the original Turn without duplicating records

#### Scenario: Reject conflicting duplicate Run ID
- **WHEN** an authorized owner submits an existing Run ID with different content, retention annotations, or frozen policy
- **THEN** Folio rejects the replay and leaves the committed Turn unchanged

#### Scenario: Do not expose another owner's idempotent result
- **WHEN** a caller submits a Run ID belonging to a Session they do not own
- **THEN** Folio returns the ordinary unavailable-resource response before revealing whether that Run ID exists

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

### Requirement: Record the frozen basis for each successful Turn
Each successful Turn SHALL record the shared Context Snapshot ID/fingerprint, Context configuration version, Session configuration/override versions, effective mode, server-approved capability IDs, effective search strategy, and Session-specific Page/Revision differences with selector provenance. It SHALL NOT duplicate the full Workspace Snapshot or persist run-level transient text.

#### Scenario: Inspect the basis of a committed Turn
- **WHEN** an authorized owner or service reads a committed Turn's basis metadata
- **THEN** Folio can identify its shared Context Snapshot and exact Session-specific source Revision overrides without copying the whole Workspace manifest

#### Scenario: Preserve configuration used by a frozen Run
- **WHEN** Session or Context settings change after run preparation
- **THEN** the already-prepared Run and any committed Turn retain their captured settings, while later preparations use the new settings

### Requirement: Freeze Session formal source and custom Scope selectors explicitly
When a user explicitly adds or updates a formal Page/Folder selector in Session Focus or custom Scope, Folio SHALL freeze its resolved active Page membership and exact Revision mapping under the Workspace consistency boundary. Later Page edits, Folder moves, new descendants, unrelated Session configuration changes, and shared Context refreshes SHALL NOT silently replace or expand the Session-frozen mapping. Only explicit update/refresh of the affected selector SHALL recapture it.

#### Scenario: Freeze a Page or Folder selector on explicit update
- **WHEN** an owner explicitly adds or updates a Session Page/Folder selector
- **THEN** Folio stores the exact active Page/Revision set resolved at that action, including the then-current Folder descendants

#### Scenario: Do not refresh frozen sources after unrelated changes
- **WHEN** a Page is edited, a Folder changes, a search flag changes, or the shared Context is refreshed without updating the Session selector
- **THEN** the Session's captured membership and Revisions remain unchanged

#### Scenario: Re-capture only the explicitly updated selector
- **WHEN** the owner explicitly updates one frozen selector
- **THEN** only that selector's captured set is replaced after conflict validation; unrelated frozen selectors remain unchanged

### Requirement: Resolve Context and Session sources deterministically
For each effective Run input, Session-added formal material SHALL take precedence over the shared Context Revision for the same Page; exclusions SHALL take precedence over every inclusion. Identical Page/Revision references SHALL be deduplicated. If independent Session selectors resolve the same Page to different Revisions, Folio SHALL reject the selector mutation atomically and SHALL NOT choose a Revision silently. Each effective Page SHALL map to at most one Revision.

#### Scenario: Session addition overrides the Context version
- **WHEN** a Page exists in both the published Context Snapshot and a Session addition with different captured Revisions
- **THEN** the Session's explicitly frozen Revision is the single effective Revision for that Page

#### Scenario: Exclusion wins over inclusion
- **WHEN** a Page is included by Context or Session but excluded by a Session selector
- **THEN** the Page is absent from the effective source map and search allowlist

#### Scenario: Deduplicate equal overlapping sources
- **WHEN** multiple selectors resolve the same Page to the same Revision
- **THEN** the effective Run input contains that Page/Revision once while retaining selector provenance

#### Scenario: Reject conflicting selector Revisions
- **WHEN** a selector update would make independent Session selectors resolve the same Page to different Revisions
- **THEN** Folio rejects the update, identifies conflicting selectors, and preserves the previously saved overlay

### Requirement: Respect the boundary between frozen Revisions and current Retrieval indexes
SES-01 SHALL NOT create historical Retrieval indexes. Since RET-01 serves only a current valid indexed Revision, a search result whose Revision does not equal the effective frozen Page Revision SHALL NOT be treated as a valid candidate for that frozen source. Future Tool Gateway/Context Engineering MUST use an authorized exact-Revision read or report the source unavailable/stale; it SHALL NOT substitute the current indexed Revision silently.

#### Scenario: Search index is newer than a frozen Session source
- **WHEN** the Session Scope freezes Revision N but RET-01 only indexes Revision N+1
- **THEN** the N+1 candidate is not accepted as evidence for the frozen source, and no historical vector index is assumed

### Requirement: Freeze mode and approved capabilities per Run
Each Run preparation SHALL capture one supported Agent mode and its server-approved capability identifiers. Client payloads SHALL NOT supply capability implementations. Later Session or Context changes SHALL affect later preparation only.

#### Scenario: Change mode between Runs
- **WHEN** the owner switches Session mode
- **THEN** later preparation uses the new mode while prior Turn metadata remains unchanged

#### Scenario: Reject client-supplied capability implementations
- **WHEN** a client supplies an unregistered capability or implementation path
- **THEN** Folio rejects it and resolves capabilities only from the server-side allowlist

### Requirement: Preserve CTX-01 Context snapshots and authorize exact source reads
A Session SHALL use the currently published Context Snapshot without implicitly refreshing it. Session resolution SHALL NOT mutate or publish a shared Context Snapshot. Every formal source read SHALL re-check current authorization and availability and return only the exact frozen Revision; it SHALL fail closed rather than substitute another Revision.

#### Scenario: Reuse a stale published Context Snapshot
- **WHEN** a formal Page changes after the published Context Snapshot and no explicit Context refresh occurs
- **THEN** the shared Context source retains its captured Revision

#### Scenario: Refuse an unavailable captured source
- **WHEN** a frozen Page is trashed, permanently deleted, unauthorized, or its captured Revision is unavailable
- **THEN** Folio withholds its body and does not substitute a newer source

### Requirement: Generate a simple Session title after the first successful user message
Folio SHALL derive a bounded default title from the first successfully committed user message whose content is approved for persistence. An owner-supplied rename SHALL take precedence.

#### Scenario: Title after an eligible successful turn
- **WHEN** an eligible first user message is committed to an untitled Session
- **THEN** Folio derives a bounded plain-text title from that retained message

#### Scenario: Do not derive title from omitted or failed content
- **WHEN** the first attempted Run fails, is cancelled, or its user content is omitted by retention policy
- **THEN** that content does not appear in the title

### Requirement: Delete only Session-owned data permanently
After explicit confirmation, deleting a Session SHALL permanently remove only that Session's configuration, overrides, Turns, business messages, sources, and native-history records. It SHALL NOT delete or modify the bound Context, Context snapshots, Workspace Knowledge, or other Sessions. No Session trash/recovery is provided.

#### Scenario: Delete a Session with saved history
- **WHEN** the owner confirms deletion of one Session
- **THEN** only that Session and its dependent rows are removed and all Context/Knowledge/other Session data remains unchanged

#### Scenario: Reject cross-owner deletion
- **WHEN** a caller attempts to delete a Session outside the authenticated owner or Workspace
- **THEN** Folio returns a non-disclosing unavailable-resource response and deletes nothing

### Requirement: Exclude advanced Session history features from SES-01
SES-01 SHALL provide no Session search, archive, branch, prior-message edit, or history-regeneration behavior, and SHALL NOT execute Runs.

#### Scenario: Request an unsupported history or execution operation
- **WHEN** a user attempts to branch, edit, regenerate, or execute a Run from SES-01
- **THEN** the operation is unavailable and the persisted linear history remains unchanged
