# proposal-domain Specification

## Purpose

Defines owner-authorized, whole-page body proposals that preserve formal Knowledge until explicit review and apply only against the exact base Revision.

## Requirements

### Requirement: Keep pending proposals separate from formal Knowledge
A Proposal SHALL target one existing Page and one exact immutable base Revision, and SHALL store a complete candidate BlockNote document. Creating or reviewing a Proposal SHALL NOT change the formal Page body.

#### Scenario: Create a pending body proposal
- **WHEN** an authorized successful Turn submits an eligible candidate for an existing Page
- **THEN** Folio stores the complete validated candidate and base Revision while leaving the Page and its current Revision unchanged

#### Scenario: Reject an ineligible candidate
- **WHEN** a candidate is malformed, exceeds configured size limits, contains disallowed document content, or lacks persistence eligibility
- **THEN** Folio rejects it without creating a pending Proposal or changing Knowledge

### Requirement: Bind proposals to authorized provenance
A Proposal SHALL be scoped to its owner, Workspace, target Page, base Revision, originating Session, and successful Turn. It SHALL record every formal Page/Revision source on which the candidate depends, independently of optional Citation links. Proposal records SHALL NOT use Knowledge foreign keys that prevent Page or Revision deletion.

#### Scenario: Reject cross-scope proposal provenance
- **WHEN** Proposal provenance names a Page, Revision, Session, Turn, or Citation outside the authenticated owner's authorized Workspace and successful Turn
- **THEN** Folio rejects the Proposal and persists no cross-scope relation

#### Scenario: Do not make Knowledge deletion depend on proposals
- **WHEN** Knowledge permanently deletes a Page or its revisions that are referenced by a Proposal
- **THEN** the database does not block deletion through a Proposal-to-Knowledge foreign key

#### Scenario: Require complete formal-source provenance
- **WHEN** a candidate contains content derived from formal Knowledge but the complete authorized Page/Revision source set cannot be established
- **THEN** Folio rejects persistence rather than treating optional Citations as the complete source-authorization record

### Requirement: Persist a Proposal only with its successful Turn
An eligible Proposal SHALL be committed in the same outer transaction as its successful Session Turn and approved business messages. Proposal persistence SHALL use the caller-owned unit of work and SHALL NOT commit independently.

#### Scenario: Commit proposal with successful Turn
- **WHEN** a successful Turn includes an eligible Proposal candidate and all participating domain writes succeed
- **THEN** the Turn and Proposal become visible together in one commit

#### Scenario: Roll back proposal on Turn failure
- **WHEN** Turn, Evidence, or Proposal persistence fails before the outer transaction commits
- **THEN** no partial Turn, Evidence, or Proposal records become visible

### Requirement: Revalidate target and supporting sources for review and application
Proposal preview and acceptance SHALL check current owner authorization, target availability, and every recorded formal source's current availability and authorization inside the same consistency boundary as the content read or write. Optional Citation references SHALL NOT replace the complete Proposal source manifest. Transient, sensitive, or uncertain-derived content SHALL NOT persist in the candidate, rationale, or source metadata.

#### Scenario: Preview with authorized sources
- **WHEN** an authorized owner previews a pending Proposal and its target and all recorded sources are active and readable
- **THEN** Folio reads the exact base Revision and returns the candidate and review representation in one consistent authorization boundary

#### Scenario: Refuse preview after source revocation
- **WHEN** the owner loses access to the target or any required supporting source
- **THEN** Folio withholds candidate, base content, title, and path and returns a non-disclosing unavailable result

#### Scenario: Hide cached review content after revalidation fails
- **WHEN** a previously loaded proposal detail is revalidated after its target or a required source becomes unavailable
- **THEN** the review client hides the cached candidate and base content while showing only the non-disclosing unavailable state

#### Scenario: Refuse application after a supporting source becomes unavailable
- **WHEN** a target is still current but a recorded supporting source is trashed, deleted, or no longer authorized
- **THEN** Folio refuses acceptance without changing the Page or Proposal status

#### Scenario: Reject content with unsafe provenance
- **WHEN** transient input, selection text, pasted material, sensitive tool output, or uncertain-derived content would be persisted directly or through a candidate, rationale, or metadata
- **THEN** Folio omits or rejects the affected Proposal before durable storage

### Requirement: Preserve and gate proposals across target lifecycle changes
A stale Proposal SHALL remain stored and SHALL NOT apply. A trashed target SHALL preserve candidate content while denying preview and application. Restoring the target SHALL require revalidation of current authorization and the exact base Revision before preview or application.

#### Scenario: Preserve but hide Proposal while target is trashed
- **WHEN** the target Page enters the Recycle Bin
- **THEN** the candidate remains stored, but preview and application are denied without disclosing restricted content

#### Scenario: Revalidate after target restoration
- **WHEN** the target Page is restored
- **THEN** preview or application succeeds only if current authorization and the exact base Revision are still valid

#### Scenario: Keep stale Proposal after target edit
- **WHEN** the target remains active but its current Revision differs from the Proposal base
- **THEN** the Proposal remains stored and reviewable as permitted by source authorization, while application is refused

### Requirement: Clear sensitive Proposal copies after permanent source deletion
Permanent deletion of a Proposal target or required formal source SHALL clear candidate body, rationale, and other sensitive derived copies in the same Knowledge deletion transaction, retaining only necessary non-sensitive Proposal metadata.

#### Scenario: Clear sensitive Proposal copies after permanent source deletion
- **WHEN** Knowledge permanently deletes a target or recorded supporting source
- **THEN** candidate body, rationale, and any other sensitive derived copy are cleared in the same deletion transaction while required non-sensitive status and audit metadata remain

#### Scenario: Revoke source access without exposing Proposal content
- **WHEN** target or supporting-source authorization is revoked
- **THEN** preview and acceptance fail closed and do not disclose candidate, source body, title, or path

### Requirement: Keep Proposal data subordinate to Session lifecycle
Deleting a Session SHALL delete its Proposal data without changing Knowledge or reverting an already accepted Page Revision.

#### Scenario: Delete Session-owned Proposal records
- **WHEN** an owner confirms Session deletion
- **THEN** all Proposal data owned by that Session is removed and an already accepted Knowledge Revision remains unchanged

### Requirement: Review a complete proposal before application
Folio SHALL present the base document and complete candidate as a reviewable difference, preserve supported BlockNote formatting and internal links in stored content, and allow only whole-proposal acceptance or rejection. A diff SHALL be a review representation and SHALL NOT become a separate write protocol.

#### Scenario: Review rich document changes
- **WHEN** a reviewer opens a Proposal whose candidate changes formatting, lists, headings, tables, code, or internal links
- **THEN** Folio displays the relevant changes without silently hiding supported structural or link changes

#### Scenario: Reject a proposal as a whole
- **WHEN** an authorized reviewer rejects a pending Proposal
- **THEN** Folio marks it rejected and leaves the formal Page unchanged

#### Scenario: Retry the same terminal action
- **WHEN** a Proposal is already accepted or rejected and the same operation is retried
- **THEN** Folio returns the original terminal result without side effects or another Page Revision

#### Scenario: Reject the opposite terminal action
- **WHEN** a Proposal is already accepted or rejected and the opposite operation is requested
- **THEN** Folio returns a state conflict and performs no business write

### Requirement: Apply only against the exact current base Revision
Acceptance SHALL be an explicit user-authorized operation. Folio SHALL require the target Page to be active and authorized and its current Revision ID to equal the Proposal's base Revision ID. On success, Folio SHALL append a new immutable Revision through the Knowledge write path and persist the accepted Proposal result in the same transaction, including the normal Retrieval intent. Folio SHALL NOT auto-merge or silently overwrite a newer Revision.

#### Scenario: Accept a current proposal atomically
- **WHEN** an authorized user accepts a pending Proposal and its active Page still has the exact base Revision
- **THEN** Folio appends a new immutable Page Revision, records the accepted state and resulting Revision, and commits the Knowledge and Retrieval intent changes atomically

#### Scenario: Reject a stale proposal
- **WHEN** the target Page's current Revision differs from the Proposal base Revision at acceptance time
- **THEN** Folio preserves the current Page and requires a newly generated Proposal and fresh review

#### Scenario: Roll back a failed acceptance
- **WHEN** appending the new Revision, recording the Retrieval intent, or updating Proposal state fails
- **THEN** Folio rolls back all acceptance effects and leaves the Page and Proposal in their pre-operation state

#### Scenario: Competing proposals use Revision CAS
- **WHEN** two Proposals based on the same Revision are accepted concurrently
- **THEN** at most one appends a new Revision and the other receives a stale-base conflict without partial writes

### Requirement: Protect unsaved editor drafts during acceptance
The review client SHALL warn and require the user to resolve a local unsaved draft for the target Page before acceptance. The client-side check SHALL NOT replace the server's current-Revision authorization and CAS checks.

#### Scenario: Preserve a local draft
- **WHEN** the target Page has a recoverable unsaved IndexedDB draft and the user attempts acceptance
- **THEN** Folio requires the user to save, copy, or discard the draft explicitly before sending the acceptance request

#### Scenario: Protect edits from another browser context
- **WHEN** another tab or device changes the Page after the review was loaded
- **THEN** the server rejects acceptance on the stale base and does not overwrite the other edit

### Requirement: Make terminal Proposal actions idempotent by operation
Repeating an operation that already placed a Proposal in the same terminal state SHALL return its original result without side effects. Requesting the opposite terminal state SHALL return a state conflict. Replayed successful-Turn submissions SHALL identify the original Proposal and SHALL NOT recreate content that was permanently cleared.

#### Scenario: Replay Accept after a lost response
- **WHEN** the same authorized Accept is retried after the first request committed but its response was lost
- **THEN** Folio returns the original accepted Revision and does not append another Revision

#### Scenario: Replay Reject
- **WHEN** the same authorized Reject is retried after the Proposal was rejected
- **THEN** Folio returns the original rejected result without additional changes

#### Scenario: Reject the opposite terminal action
- **WHEN** a rejected Proposal is accepted or an accepted Proposal is rejected
- **THEN** Folio returns a state conflict and performs no business write

#### Scenario: Do not resurrect permanently cleared candidate content
- **WHEN** an idempotent successful-Turn replay references a Proposal whose candidate was cleared after permanent source deletion
- **THEN** Folio returns the original Proposal identity and cleared state without restoring the candidate body

### Requirement: Keep Proposal lifecycle isolated from Knowledge and other sessions
Deleting a Session SHALL remove its owned Proposal data according to Session cascade semantics without reverting an already accepted Knowledge Revision. An unavailable or unauthorized target SHALL never be applied. Target trash, restore, permanent deletion, and source-access revocation SHALL follow the explicit lifecycle rules in this specification.

#### Scenario: Delete a Session with accepted proposals
- **WHEN** an owner confirms deletion of a Session containing an accepted Proposal
- **THEN** Session-owned Proposal history is removed while the accepted Knowledge Revision remains unchanged

#### Scenario: Refuse application to unavailable target
- **WHEN** a Proposal target is trashed, permanently deleted, or not currently authorized
- **THEN** Folio refuses application and does not disclose restricted target details

### Requirement: Preserve complete verified Editing provenance in a Proposal
An Editing Proposal MAY depend on verified formal or public-web sources. Its complete dependency record SHALL be independent of displayed Citation nodes. Preview and acceptance SHALL revalidate every dependency; Proposal remains a single-Page candidate and SHALL NOT directly change Knowledge before acceptance.

#### Scenario: Persist an internally and externally sourced candidate
- **WHEN** a successful Editing Run submits a candidate with both formal Page sources and public Web Read sources recorded in its SourceLedger
- **THEN** Folio persists a complete dependency manifest and only the source/citation references proven by that Run

#### Scenario: Reject incomplete source provenance
- **WHEN** candidate content depends on a formal or external source that cannot be verified from the Run SourceLedger and successful-Turn Citation/Evidence records
- **THEN** Folio rejects the Proposal rather than treating the visible Citation list as a complete authorization manifest

#### Scenario: Revalidate external sources at review and acceptance
- **WHEN** a user previews or accepts a Proposal whose external source has been removed or whose source association is no longer available
- **THEN** Folio withholds affected content or refuses acceptance without mutating Knowledge

### Requirement: Materialize candidate citations with the accepted Revision
When an Editing Proposal contains stable citation references in its candidate BlockNote document, accepting the Proposal SHALL create the new immutable Page Revision and its verified document source references in the same transaction as the Proposal's accepted status and Retrieval intent. The candidate renderer SHALL show the citation semantics and changed citation anchors. Rejecting a Proposal SHALL NOT create Revision-owned citation references.

#### Scenario: Accept a citation-bearing Proposal
- **WHEN** the user accepts a current, authorized Proposal containing validated citation anchors
- **THEN** the resulting immutable Revision contains the same anchors and their source identity/locator references are atomically recorded for later resolution

#### Scenario: Reject a citation-bearing Proposal
- **WHEN** the user rejects a citation-bearing candidate
- **THEN** no Page Revision or durable document citation reference is created

#### Scenario: Prevent citation loss in the review display
- **WHEN** a Proposal adds, removes, or changes a citation anchor
- **THEN** the review marks that change as a meaningful document change and does not hide it in raw serialization

#### Scenario: Preserve Revision-owned citations after Session deletion
- **WHEN** a citation-bearing Proposal has been accepted and its originating Session is later deleted
- **THEN** the accepted Page Revision and its document-owned source references remain unchanged; Run Evidence/transcript cleanup does not cascade into them

#### Scenario: Preserve citation anchors through later document revisions
- **WHEN** a later ordinary edit leaves a citation anchor unchanged or a user restores a historical Revision containing citations
- **THEN** the new Revision records the exact resulting citation anchors and stable source references, without changing prior Revisions

#### Scenario: Invalidate citation after source deletion
- **WHEN** the user explicitly deletes an external source referenced by an accepted Revision
- **THEN** the source reference is tombstoned and its excerpt is cleared while the saved document body remains unchanged and displays that Citation as unavailable
