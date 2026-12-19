# Knowledge Experience delta

## ADDED Requirements

### Requirement: Find active knowledge nodes by title

Folio SHALL provide a Workspace-wide title locator for active Folders and Pages in the authenticated owner's selected Workspace. Matching SHALL use literal case-insensitive substrings of the title. Each result SHALL show its node type and full ancestor path from the Workspace root. Selection SHALL use stable node IDs.

#### Scenario: Find a Folder or Page by title

- **WHEN** the user enters a term that matches the title of an active Folder and an active Page
- **THEN** both can appear with their type and complete parent path, including Page ancestors
- **AND** a match found exclusively in saved body text does not appear in the title locator and remains discoverable in the existing Page search

#### Scenario: Select one of two identically titled nodes

- **WHEN** the user opens a Page result with a duplicate title or chooses a Folder result
- **THEN** Folio opens the selected Page or selects and expands the selected Folder, and reveals its exact tree location by ID
- **AND** the existing safeguard for unsaved edits applies before changing the selection

#### Scenario: Limit results to currently authorized active nodes

- **WHEN** another Workspace or a trashed node contains a matching title, or a selected result has become unavailable
- **THEN** the refreshed locator omits nodes outside the active authorized tree, and Folio refuses to open an unavailable result
- **AND** a loss of access clears the locator's authorized result view

#### Scenario: Search and navigate with the keyboard

- **WHEN** an authorized user opens the locator, changes the term or selects a result with the keyboard
- **THEN** a visible button and a shortcut open the locator, arrow keys and Enter select a result, Escape dismisses it, and the locator reports loading, no matches or a retryable error for the latest query

### Requirement: Navigate from current page ancestry and recent pages

Folio SHALL show the open Page's ancestor path with navigable parent nodes. It SHALL list recently opened Pages for the current owner and Workspace in most-recent-first order and identify them by stable Page ID. Navigation SHALL use current active metadata and the existing safeguard for unsaved edits.

#### Scenario: Use a breadcrumb after a rename or move

- **WHEN** the user opens a nested Page or its ancestry changes
- **THEN** the breadcrumbs display the current full path, and choosing an ancestor navigates to its ID and reveals it in the tree

#### Scenario: Resume an active recent Page

- **WHEN** an authorized user reopens the Workspace with previously visited Pages
- **THEN** recent entries appear without duplicates using the latest title and path, and choosing one opens that Page by ID
- **AND** canceled or failed navigation does not record a visit

#### Scenario: Hide unavailable or foreign recent Pages

- **WHEN** a recorded Page has been trashed or permanently deleted, or another owner or Workspace is selected
- **THEN** the list contains only active Pages of the authorized owner and Workspace and offers no navigation to unavailable entries

## MODIFIED Requirements

### Requirement: Recover locally persisted page drafts

Folio SHALL automatically persist unsaved Page body edits in the current browser's IndexedDB, scoped to the authenticated owner, Workspace, Page and editing instance. The editor SHALL distinguish a draft from saved content, check the latest server revision when recovering it, and retain newer local edits or other editing instances when a save succeeds.

#### Scenario: Return to a Page with a draft

- **WHEN** the user reloads or reopens the Page in the same browser
- **THEN** the matching local draft is available for recovery and the editor identifies recovered content as unsaved
- **AND** discovering or recovering a draft does not submit it to the server

#### Scenario: Recover a draft with an outdated base

- **WHEN** the server revision has advanced since the draft was created
- **THEN** recovering the draft leaves the server unchanged, shows the version conflict, and requires an explicit decision before the draft can be saved against a new base

#### Scenario: Preserve local work across write outcomes

- **WHEN** a save fails, conflicts, or finishes after further edits
- **THEN** the affected unsaved content remains recoverable and success clears only the draft content that was actually saved
- **AND** edits made during a successful save remain unsaved and recoverable against the revision that save produced

#### Scenario: Isolate drafts when changing identity or page

- **WHEN** the user opens a different owner, Workspace or Page, including after a Page is deleted
- **THEN** the editor only offers drafts from the authorized Page identity it loaded

#### Scenario: Preserve a draft when another session trashes its Page

- **WHEN** the current authenticated session holds unsaved Page edits and the Page becomes unavailable during a save or tree refresh, including when local draft storage has failed
- **THEN** Folio keeps the current unsaved body accessible in the same authorized editing session and offers a way to copy it before the user leaves
- **AND** if that Page is restored, Folio checks its latest saved revision before allowing the draft to be saved

#### Scenario: Local storage or authorization changes before the editor closes

- **WHEN** an unsaved edit cannot be verified in local storage or the current access expires
- **THEN** Folio keeps the latest edit in tab memory under its original owner, Workspace, Page and writer identity until it is verified in storage, saved or explicitly discarded
- **AND** a changed or unauthenticated session cannot inspect or consume the retained draft

#### Scenario: Keep drafts from multiple tabs independently

- **WHEN** two tabs edit the same Page for the same owner and Workspace
- **THEN** each tab can persist its own draft and see distinct recovery candidates after reopening
- **AND** recovering or saving work in one tab does not replace the other tab's recoverable draft

#### Scenario: Recover pre-upgrade local drafts

- **WHEN** an authorized Page has a valid draft stored by the previous Folio version in the same browser
- **THEN** Folio makes that draft recoverable with the same scope and base version, even if the initial migration fails
- **AND** repeated migration does not duplicate a candidate or bring back a draft already removed through the new workflow
- **AND** migration clears the unchanged legacy copy only after the IndexedDB transaction commits and the migrated content is verified

### Requirement: Inspect and compare immutable page revisions

Folio SHALL show the Page's revision list and timestamps and display the complete selected historical body read-only. The owner SHALL be able to view that body alongside the latest loaded saved revision. Opening history SHALL leave any active unsaved draft intact.

#### Scenario: Compare a saved revision with an earlier snapshot

- **WHEN** the owner chooses a historical version and requests comparison
- **THEN** Folio displays both read-only bodies with their respective version numbers and preserves the editable draft

#### Scenario: Identify the current saved version in the timeline

- **WHEN** the owner opens the version list or restores an earlier version successfully
- **THEN** Folio displays the version number, save time and current-version marker for the current saved snapshot, distinct from the selected preview
- **AND** loading or retrying the list and preview leaves the editor's draft intact

### Requirement: Restore a page revision as a new snapshot

Folio SHALL explicitly confirm revision restoration and require the expected current version. A successful restore SHALL append a new immutable snapshot containing the selected body and update the editor. If the request is stale, unowned or otherwise fails, the saved body and local draft SHALL retain their prior state.

#### Scenario: Confirm restoration with unsaved body edits

- **WHEN** the owner requests restoration while their editor has unsaved changes
- **THEN** the confirmation explains that success replaces the current unsaved editor body, cancellation preserves the draft, and other editing instances retain their drafts

#### Scenario: Restore without altering older revisions

- **WHEN** the owner confirms restoration with the current version
- **THEN** the original snapshot remains available, the current revision increments, and the new snapshot contains the selected historical body
- **AND** the Page ID, title and position remain intact

#### Scenario: Refuse a competing restore

- **WHEN** another session changes the current revision before restoration
- **THEN** the API returns `409`, adds no snapshot, and the editor retains the draft and presents the conflict
- **AND** retrying restoration requires reviewing the refreshed current version and confirming again
