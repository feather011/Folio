# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

### Requirement: Separate Research read permission from Editing proposal permission
Research mode SHALL remain read-only and SHALL NOT register Proposal candidate tools. Saving a committed Research report SHALL require an explicit user action selecting an authorized existing Page and a separate Editing Run. The Editing Run SHALL revalidate complete formal provenance and the target/base Revision before generating a full-body Proposal through its normal successful Turn transaction.

#### Scenario: Research cannot escalate to create a Proposal
- **WHEN** a Research Run attempts to generate or persist a Proposal
- **THEN** no Proposal tool or direct persistence path is available and the report remains a Session result

#### Scenario: User requests saving a committed research result
- **WHEN** a user selects Save on a successful Research report and chooses an authorized existing Page
- **THEN** a separate Editing Run with its own Context, scope, source validation and normal permissions prepares a Proposal for whole-Page user review

#### Scenario: Visible Citations are not complete provenance
- **WHEN** the Editing Run prepares a Proposal from a report
- **THEN** it revalidates all required formal source dependencies rather than assuming the visible Citation list is complete

#### Scenario: Unsafe provenance prevents Proposal preparation
- **WHEN** formal report dependencies cannot be safely re-read, replayed or currently authorized
- **THEN** no Proposal is persisted and no Knowledge change occurs
