## Purpose

Define how the Agent can read Context materials, present its work, and propose changes to the formal knowledge base.

## Requirements

### Requirement: Explicit source authorization for every access

The Agent MUST access resources through Folio application services. The service MUST check both current user permission and inclusion in the Run's server-frozen effective Workspace scope on each access. Without `@` selectors the scope is the active Workspace; supplied selectors narrow it. The active Page, backlinks, and search results SHALL NOT expand the frozen scope.

#### Scenario: Deny a source outside the explicit selection

- **WHEN** the Agent requests an unselected source that is currently visible in the editor or linked from an allowed note
- **THEN** the application service denies access and keeps the source out of the Agent response

#### Scenario: Deny a selected source after permission is removed

- **WHEN** the Agent accesses a selected source after the user loses access to it
- **THEN** the application service denies the read

### Requirement: Context-based assistance with visible evidence

Within the authorized frozen Run scope, the Agent SHALL support questions, cross-note retrieval, summaries, drafting, and knowledge relationship suggestions. Folio SHALL expose sources and operation results to the user.

#### Scenario: Review sources from a Context answer

- **WHEN** the Agent answers a question using selected notes and runs a note tool
- **THEN** the user can see the sources and the operation result alongside the reply

### Requirement: Review one page per knowledge proposal
Each Agent Proposal SHALL target one existing page and display the proposed difference. The user SHALL accept or reject the proposal as a whole. The formal knowledge change MUST be applied only after acceptance. The proposal service MUST check the user's permission and the base version at application time. Agent Proposals SHALL NOT create Pages.

#### Scenario: Reject an Agent proposal
- **WHEN** the user rejects a pending proposal
- **THEN** the proposal becomes rejected and the formal page remains unchanged

#### Scenario: Accept a current proposal
- **WHEN** the authorized user accepts a proposal whose base version is current
- **THEN** Folio applies the proposed change and records the acceptance

#### Scenario: Detect a stale proposal
- **WHEN** the target page has changed since the proposal's base version and the user attempts to accept it
- **THEN** Folio preserves the current page and requires a regenerated proposal and fresh review

#### Scenario: Do not create a Page through a Proposal
- **WHEN** an Agent proposes saving content without selecting an existing authorized Page
- **THEN** Folio does not create a Page or persist a Proposal

### Requirement: Keep Research tools read-only while allowing user-authorized report creation
Research mode SHALL remain unable to write Knowledge or register Proposal candidate tools. Saving a successful Research report as a new Page SHALL require a separate explicit user action through the Knowledge application service after preview, destination selection, final confirmation, and current source revalidation. This operation is user-authorized Knowledge creation, not an Agent write, Proposal, or Editing Run.

#### Scenario: Research cannot escalate to create a Proposal
- **WHEN** a Research Run attempts to generate or persist a Proposal
- **THEN** no Proposal tool or direct persistence path is available and the report remains a Session result

#### Scenario: User requests saving a committed research result
- **WHEN** a user chooses Save on a successful Research report, previews it, selects an authorized Folder or Workspace root, and confirms
- **THEN** Folio revalidates the report's complete formal and external source dependencies and creates one report Page through the Knowledge application service without an Editing Run or Proposal

#### Scenario: Visible Citations are not complete provenance
- **WHEN** Folio prepares a report Page from a Research result
- **THEN** it validates all report source dependencies recorded by the successful Turn and does not assume the visible Citation list alone is complete

#### Scenario: Unsafe provenance prevents report creation
- **WHEN** any required formal source is no longer authorized or available, an external source was removed, or a source association cannot be verified
- **THEN** Folio creates no Page and reports that the report cannot be safely saved

#### Scenario: Report save rechecks its destination
- **WHEN** the selected Folder or Workspace becomes unavailable before the user confirms
- **THEN** Folio creates no Page and asks the user to select an available destination

#### Scenario: Report save uses the Knowledge write service
- **WHEN** a user confirms a report save
- **THEN** Page creation, initial immutable Revision, and Retrieval index intent use the authorized Knowledge application write path in one transaction

#### Scenario: No Page is created without explicit confirmation
- **WHEN** the user cancels report preview or has not selected and confirmed a destination
- **THEN** the report remains in Session and Folio creates no Page

#### Scenario: Research mode cannot create a Proposal
- **WHEN** a Research Run attempts to call or invoke a Proposal capability
- **THEN** no Proposal tool is registered and no Proposal is persisted

#### Scenario: A saved Page is independent from later Session deletion
- **WHEN** a Session or one of its external source records is later deleted after a report Page was created
- **THEN** Folio preserves the user-owned Page as independent Knowledge content

### Requirement: Allow user-authorized creation from an Editing document draft
An Editing Run SHALL NOT write directly to Knowledge. A new-Page draft SHALL remain outside formal Knowledge until the user previews, selects an authorized destination, and confirms. Creation SHALL use the Knowledge application service with transactional destination/source validation; it SHALL NOT use Proposal or start another Editing Run.

#### Scenario: Keep an unconfirmed Editing draft transient
- **WHEN** Editing generates a document for a new Page and the user has not confirmed creation
- **THEN** a bounded Run-bound staged preview may be persisted outside formal Knowledge, but no Page, Revision, or Retrieval intent exists

#### Scenario: Refresh a staged preview
- **WHEN** the user refreshes while the staged draft is still active
- **THEN** Folio re-fetches the same authorized preview without creating a Page

#### Scenario: Cancel staged creation
- **WHEN** the user cancels a staged draft before confirming
- **THEN** its candidate content is cleared and later confirmation cannot create a Page

#### Scenario: Create after user confirmation
- **WHEN** the user confirms a reviewed Editing draft and its destination and all required sources remain valid
- **THEN** the Knowledge service creates one Page and initial immutable Revision with source references in the same transaction

#### Scenario: Replay a successful confirmation
- **WHEN** the same authorized create request is replayed after a lost response with the same bound parameters
- **THEN** the original Page identity is returned and no duplicate Page or initial Revision is created

#### Scenario: Reject a stale destination or source
- **WHEN** the destination Folder or a required formal/external source becomes unavailable before confirmation
- **THEN** no Page is created and the result does not reveal restricted source details

#### Scenario: Keep Proposal creation restricted to existing Pages
- **WHEN** Editing prepares a candidate for an existing Page
- **THEN** it uses the existing whole-page Proposal contract; it does not use Proposal as a Page-creation mechanism
