# Spec Delta

## REMOVED Requirements

### Requirement: Separate Research read permission from Editing proposal permission

Reason: The old requirement couples Research report saving to Editing proposal authority and no longer matches the confirmed user-authorized direct report-Page creation flow.

Migration: Use the added requirement `Keep Research tools read-only while allowing user-authorized report creation`. Proposal creation and acceptance remain unavailable to Research tools.

## ADDED Requirements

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
