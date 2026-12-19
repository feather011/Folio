## ADDED Requirements

### Requirement: Reuse authorized read evidence across dimensions

Research MAY explicitly assess a previously read, authorized and evidence-eligible source for another dimension of the same Run without performing a duplicate read. Folio SHALL retain the actual source identity and revision, current authorization checks, per-dimension assessment and required Citation. An unsearched or unassessed dimension without such verified evidence SHALL remain incomplete.

#### Scenario: One read supports two dimensions

- **WHEN** an authorized Page was read in the current Run for one dimension and the model explicitly assesses the same verified source for another dimension
- **THEN** Folio may record reuse and evaluate that dimension without fabricating a second Page read

#### Scenario: Search lead cannot be reused as a read

- **WHEN** the only source for another dimension is an unverified search lead or directory metadata
- **THEN** Folio rejects treating it as a shared read or as verified Citation evidence

#### Scenario: Revoked or unavailable source

- **WHEN** access to a shared source is revoked or its frozen Revision is unavailable
- **THEN** the normal preflight and final source revalidation deny the affected operation or commit

#### Scenario: Missing evidence remains a gap

- **WHEN** a required dimension has no applicable verified read and has not been searched or assessed
- **THEN** Folio does not mark the dimension covered and reports the missing evidence
