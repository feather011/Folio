# Spec Delta

## ADDED Requirements

### Requirement: Integrate navigation, document, and Agent into one workspace
Folio SHALL present knowledge navigation, the selected document, and the Agent panel as coordinated areas of the current Workspace. The Agent panel SHALL be collapsible, and changing Session or Agent mode SHALL NOT change the selected document or discard its local draft.

#### Scenario: Collapse and reopen the Agent panel
- **WHEN** the owner collapses and then reopens the Agent panel
- **THEN** the selected Page and its editor state remain available

#### Scenario: Change Session or Agent mode
- **WHEN** the owner changes Session or switches between Research, Editing, and Curator
- **THEN** the middle document remains selected and any editor draft remains protected

### Requirement: Open Pages in read mode and enter editing explicitly
An active Page SHALL open in a read-only document view by default. The owner SHALL explicitly enter edit mode before changing its body; switching modes SHALL preserve the mounted document state and continue to use existing draft persistence, conflict detection, and save authorization.

#### Scenario: Open a Page
- **WHEN** the owner selects an active Page from navigation or a search result
- **THEN** Folio displays its saved content in read mode without enabling body edits

#### Scenario: Enter edit mode
- **WHEN** the owner explicitly chooses to edit the selected Page
- **THEN** the same Page content becomes editable and existing local draft protection remains active

#### Scenario: Return to reading with an unsaved draft
- **WHEN** the owner leaves edit mode while the Page contains unsaved changes
- **THEN** Folio preserves the draft and clearly indicates that it is unsaved; it does not silently discard or save it
