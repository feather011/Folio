## ADDED Requirements

### Requirement: Use bounded task-directed curation
Curator SHALL select bounded inspection, reading, comparison and organization activities relevant to the user's request within the frozen authorized scope and existing Run limits. Structural inspection SHALL NOT be represented as full semantic reading.

#### Scenario: Structural inspection
- **WHEN** the user asks for structural health or organization problems
- **THEN** Curator uses relevant deterministic inspection findings and identifies the inspected authorized scope and any limit
- **AND** it does not claim to have semantically read every inspected Page

#### Scenario: Targeted semantic analysis
- **WHEN** the user requests semantic relationships, comparison or topics
- **THEN** Curator uses actual authorized Page content or bounded excerpts relevant to that request and labels conclusions derived from them as model analysis
- **AND** it reports remaining unexamined material rather than implying complete coverage

#### Scenario: Bounded exploration ends
- **WHEN** the available scope, evidence or existing Run budget prevents completion
- **THEN** Curator reports the actual partial result and outstanding scope without inventing findings or implying that all content was read

#### Scenario: Repeated or unavailable sources
- **WHEN** previously obtained evidence is still usable and authorized
- **THEN** Curator may reuse it within the same Run without repeatedly reading the same content
- **AND** unavailable or revoked sources cannot be used or exposed

### Requirement: Distinguish curation coverage categories
Folio SHALL distinguish the number and scope of Pages structurally inspected, excerpts delivered as evidence, whole Page bodies delivered, and Pages or actions included in a proposed organization plan. Counts SHALL be derived from actual authorized operations and SHALL identify partial or unavailable coverage.

#### Scenario: Inspection and reading differ
- **WHEN** inspection examines metadata for a larger set than the Pages read for semantic analysis
- **THEN** the user can distinguish structural inspection coverage from excerpt and full-body reading coverage

#### Scenario: One Page has several excerpts
- **WHEN** multiple excerpts or repeated reads refer to one frozen Page Revision
- **THEN** Page coverage counts it once per applicable coverage category while preserving actual excerpt provenance

#### Scenario: Candidate is not a completed action
- **WHEN** a plan contains proposed actions
- **THEN** proposed action coverage is distinguished from actions actually confirmed and applied by the owner

### Requirement: Stage a requested plan without redundant recommendations
Curator SHALL permit a requested reviewable organization plan to be staged directly from valid, authorized evidence and allowlisted actions without requiring separate recommendations for those actions. The authoritative persisted Artifact determines whether a reviewable plan exists.

#### Scenario: Direct plan request
- **WHEN** the user requests a plan for valid organization actions and the required evidence is available
- **THEN** Curator may stage one reviewable plan without first emitting duplicate ordinary recommendations
- **AND** Knowledge remains unchanged until explicit owner confirmation and existing revalidation succeeds

#### Scenario: Mixed analysis and plan
- **WHEN** the user requests both analysis and a plan
- **THEN** Folio may present checkable analysis and the staged plan, with their evidence and statuses distinguished

#### Scenario: No eligible action
- **WHEN** the available evidence does not justify a valid action or no recommendation is needed
- **THEN** Folio reports the limitation or no-op and does not present a nonexistent plan or confirmation entry

#### Scenario: Failed Turn or stale action
- **WHEN** Turn commit fails, authorization is revoked, or an action's frozen basis becomes stale
- **THEN** no uncommitted plan is presented as successful and no unauthorized or stale Knowledge write occurs
