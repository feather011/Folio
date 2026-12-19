## ADDED Requirements

### Requirement: Bound tool-result context without weakening Run safety

The Runtime SHALL bound eligible historical tool-result content in a request-local model context while preserving valid Pydantic AI tool call and result pairing, current user input, frozen authorization, the trusted source ledger, and the complete-request hard budget. Omitted content SHALL be identified as omitted and SHALL NOT be treated as evidence. If the complete request still cannot safely fit, the Run SHALL fail safely.

#### Scenario: Long tool history is bounded

- **WHEN** older tool results would make a model request exceed its configured complete-request budget
- **THEN** eligible old result payloads are replaced in the model request copy with explicit omission markers while tool call and return identifiers remain valid

#### Scenario: Evidence and source checks survive context bounding

- **WHEN** a previous tool result is omitted from a subsequent model request
- **THEN** its trusted source identity and all required authorization and Citation checks remain intact

#### Scenario: No safe representation fits

- **WHEN** the required remaining context plus output and safety reserves exceeds the hard budget
- **THEN** the request is not sent and the Run fails safely

#### Scenario: Budget stop prevents a new source result from being delivered

- **WHEN** the research budget replaces a newly fetched Page, internal search result or web body with a stop notice before the model receives it
- **THEN** that undelivered result is not eligible as newly read Citation evidence or as proof the editable target was read

#### Scenario: A new tool result would consume the synthesis reserve

- **WHEN** a new research result would exhaust the remaining synthesis allowance but a stop notice still fits the hard budget
- **THEN** Folio stops exploration, returns the notice and permits synthesis from evidence already delivered, without treating the undelivered result as evidence

#### Scenario: Search identities fit after snippets are omitted

- **WHEN** a search result would consume the synthesis reserve but its Page identity index fits
- **THEN** Folio returns the index for authorized Page reads, marks omitted snippets as non-citable and continues within the hard budget

### Requirement: Require the frozen target body for whole-page proposals

For a whole-page Editing Proposal, Folio SHALL require the exact frozen target Page and Revision body to have been delivered to the model through Focus or an authorized Page read before staging the candidate. Read-only reference Pages SHALL NOT satisfy this condition. Selection-local edits SHALL continue to use their separately frozen anchor. The model request budget and current authorization checks SHALL remain in force.

#### Scenario: Only reference material has been read

- **WHEN** the model attempts to stage a whole-page Proposal having read only other Pages or metadata about the target
- **THEN** Folio requests the frozen target read and does not stage the Proposal

#### Scenario: Research stops before the target read

- **WHEN** planned Editing research has stopped and the target body has not yet been delivered
- **THEN** the exact authorized frozen target remains readable within the existing hard budget, without reopening unrelated research

### Requirement: Preserve untouched Blocks for a uniquely located local edit

For a local text edit without a client selection, Folio SHALL resolve the exact original text to a unique span in the authorized frozen target Revision and apply it using the existing anchored operation engine. Untouched Blocks SHALL preserve their identities, attributes, content, citations and nested structure.

#### Scenario: Edit one uniquely matching text span

- **WHEN** an Editing Run requests a local replacement and its original text uniquely identifies a span in the frozen target Revision
- **THEN** Folio applies the replacement to a copy and creates a reviewable Proposal while preserving all untouched content

#### Scenario: Local text is missing or repeated

- **WHEN** the supplied original text is absent or matches multiple spans in the target Revision
- **THEN** Folio rejects the operation without staging a Proposal or changing Knowledge

### Requirement: Bind verified model-visible Proposal dependencies automatically

For a Proposal, Folio SHALL automatically bind all authorized formal Page/Revision identities visible to the Run as retention dependencies, including metadata-only sources, without turning metadata into Citation evidence. Candidate creation and successful Turn commit SHALL retain the existing source authorization, lifecycle, immutability and transaction checks.

#### Scenario: Model omits a visible metadata source

- **WHEN** a Proposal is formed after a directory browse and the model does not list those sources
- **THEN** the server binds all visible formal identities as dependencies without creating Citation records

#### Scenario: New formal source arrives after candidate creation

- **WHEN** a new formal source is visible to the model after candidate creation but before successful commit
- **THEN** the transaction rejects the stale candidate or atomically revalidates and binds the complete dependency set

#### Scenario: Source loses access

- **WHEN** a bound source is unavailable or authorization is revoked before commit, preview or application
- **THEN** the affected operation fails safely and does not reveal the Proposal body
