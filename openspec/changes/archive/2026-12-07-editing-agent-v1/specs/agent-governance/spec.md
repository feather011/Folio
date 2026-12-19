# Spec Delta

## ADDED Requirements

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
