# Spec Delta

## MODIFIED Requirements

### Requirement: Edit a frozen document target without mutating Knowledge
An Editing action SHALL bind to one editable Page and immutable base Revision, separate from its read-only source scope. For existing targets the user SHALL authorize exactly one range of typed operations or an explicit whole-document replacement, applied deterministically to a copy. Formal Knowledge remains unchanged until user acceptance.

#### Scenario: Apply a local edit to a selected range
- **WHEN** a user selects text in an active Page and asks Editing to revise it
- **THEN** the Run receives the exact base Page/Revision, a stable block/path anchor, the selected text and its verified locator, and the resulting operation is applied only to an in-memory copy

#### Scenario: Preserve concurrent editor changes
- **WHEN** the editor draft or server Revision changes after the action's base was captured
- **THEN** the generated candidate remains bound to the captured base, does not replace the editor draft, and cannot be accepted against a different current Revision

#### Scenario: Reject an invalid or ambiguous operation
- **WHEN** an operation targets a missing or ambiguous block, its expected text does not match, its range is invalid, or its operation sequence cannot be applied deterministically
- **THEN** Folio rejects that operation set and creates no Proposal

#### Scenario: Keep source access read-only
- **WHEN** a Run can read a referenced Page in its frozen source scope
- **THEN** operations targeting that source Page are rejected unless it is also the single separately authorized edit target

#### Scenario: Validate a cross-block Unicode selection
- **WHEN** a selection spans multiple blocks and includes supplementary Unicode characters or rich-text marks
- **THEN** the client sends ordered path-qualified segments with code-point ranges and exact base text, and the server validates each segment and applies only the captured selection while preserving unaffected content/marks

#### Scenario: Protect a dirty local draft
- **WHEN** an Editing action or Proposal acceptance is requested while the target Page has an unsaved local draft
- **THEN** Folio asks the user to save or discard first and does not send, replace, or clear that IndexedDB draft

#### Scenario: Continue writing at a captured cursor
- **WHEN** a user requests continuation at a cursor in an active Page
- **THEN** Folio captures a stable insertion anchor against the base Revision and inserts generated blocks at that anchor in the candidate copy without changing formal content

#### Scenario: Rewrite the whole document
- **WHEN** a user explicitly selects full-document rewrite for the target Page
- **THEN** the generated complete BlockNote document is validated against the base Revision and presented as one whole-page candidate

## ADDED Requirements

### Requirement: Expose only range-appropriate Editing candidates
The workspace SHALL show the effective scope before sending. An existing target without an anchor or explicit whole-page grant SHALL default to exact page-local edits. Missing or contradictory required anchors SHALL be rejected. Selecting read-only material SHALL NOT authorize editing it.

#### Scenario: Bound selection or cursor
- **WHEN** a Run is created from a selection or cursor
- **THEN** only replacement within the selected segments or insertion at the cursor respectively is available as a writing action
- **AND** direct whole-page, planned full-document, unrelated range and draft submissions are rejected even if invoked without the tool picker

#### Scenario: Local page change
- **WHEN** a user authorizes a local change without a captured selection
- **THEN** a replacement requires a unique exact location in the frozen target and preserves all unaffected text, identities, formatting, citations and nested structures
- **AND** an absent or ambiguous match cannot fall back to rewriting the page

#### Scenario: Explicit rewrite or new document
- **WHEN** the user explicitly grants whole-document editing or chooses a new document without an editable target
- **THEN** the former can only produce a complete reviewed Proposal for the authorized Page and the latter can only produce a draft for separate creation confirmation
- **AND** section assembly cannot change the authorized destination or bypass explicit review

#### Scenario: Change the scope from the workspace
- **WHEN** a user switches from a narrow edit to a broader one
- **THEN** the workspace presents the new target and scope, invalidates stale preparation and requires an explicit new submission without mutating the active Run or local draft

#### Scenario: Confirm a permitted change
- **WHEN** a valid existing-page Proposal is reviewed
- **THEN** rejection changes no Knowledge and acceptance rechecks source permissions and current Revision and atomically saves at most one new Revision with its links and index intent
