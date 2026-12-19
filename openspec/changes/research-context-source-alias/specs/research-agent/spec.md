## ADDED Requirements

### Requirement: Research soft budget tries safe context compaction
The system SHALL attempt bounded compaction before a Research soft token stop, preserve authentic evidence and source identity, remeasure the complete request, and enforce the existing hard limits.

#### Scenario: Discovery metadata is compacted before stopping
- **WHEN** an exploration request would exceed its soft reserve and old discovery results can be compacted
- **THEN** the system preserves source identity and tool call pairing, remeasures the complete request, and continues only when the existing budget allows it

#### Scenario: Safe compaction cannot provide enough room
- **WHEN** safe compaction cannot fit within the exploration reserve
- **THEN** the system stops exploration using its existing bounded partial-result behavior

### Requirement: Run-local source aliases preserve evidence controls
The system SHALL resolve source aliases only through the current Run ledger, preserving existing source eligibility and authorization checks.

#### Scenario: Alias identifies a real read source
- **WHEN** the model selects a current Run alias for an eligible read source
- **THEN** the server maps it to the existing source identity before normal Evidence and Citation checks

#### Scenario: Alias is unknown or metadata only
- **WHEN** an alias is unknown, belongs to another Run, or identifies metadata without an eligible read
- **THEN** the system rejects it as evidence and does not fabricate a citation
