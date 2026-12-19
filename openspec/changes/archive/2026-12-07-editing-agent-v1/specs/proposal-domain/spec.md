# Spec Delta

## ADDED Requirements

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
