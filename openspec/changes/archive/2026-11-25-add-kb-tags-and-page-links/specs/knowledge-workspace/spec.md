# KB-03 · Workspace tags and page links

## ADDED Requirements

### Requirement: Manage Workspace tags and Page assignments

Folio SHALL let the owner create, list, rename and delete Workspace tags, and list, add and remove tags on an active Page. Tag names SHALL be unique within the Workspace after Unicode normalization, whitespace normalization and case folding. Tag assignments SHALL allow many Pages per Tag and many Tags per Page.

#### Scenario: Normalize names and reject duplicates

- **WHEN** the owner saves a tag name with outer or repeated whitespace, or uses an equivalent name already present in this Workspace
- **THEN** Folio displays the normalized spacing and rejects a duplicate with a recoverable conflict without replacing the existing tag

#### Scenario: Update tags independently of Page history

- **WHEN** the owner adds or removes a tag on an active Page, or renames a tag it already uses
- **THEN** the Page shows the updated tags while its body, current revision and tree position remain unchanged

#### Scenario: Keep tag assignments consistent through deletion

- **WHEN** a Page enters the trash, is restored, or is permanently deleted, or the owner confirms deleting a Tag
- **THEN** Folio excludes trashed Pages from tag results, restores assignments to surviving Tags when a Page returns, clears assignments on permanent Page deletion, and removes all assignments to a deleted Tag

#### Scenario: Reject a tag or assignment outside the Workspace

- **WHEN** a user presents invalid credentials, supplies a Tag or Page from another Workspace, or requests tags on a Folder or a trashed Page
- **THEN** the API applies the existing authentication and Workspace ownership rules and makes no assignment change

### Requirement: Insert a stable internal Page link in a saved body

Folio SHALL let the owner find active target Pages by title with their directory paths, and insert a navigable internal link into the body. Each link SHALL carry the target Page ID and a fallback title. Saving SHALL verify that every newly added link points to an active Page in the authorized Workspace.

#### Scenario: Insert and follow a Page link

- **WHEN** the owner selects one of the Pages in the link picker, saves the body and follows the link
- **THEN** the exact target opens by its ID with the existing unsaved-work protection, including when multiple Pages share a name

#### Scenario: Reject an invalid new target

- **WHEN** a save introduces a link to a trashed, permanently deleted, foreign or non-Page target
- **THEN** the server rejects the new link without changing the saved body, revision or backlink results, and the editor retains the draft

### Requirement: Resolve Page links throughout the target lifecycle

Folio SHALL use the latest title for an active linked Page. The target ID SHALL survive renames, moves and restoration. An unavailable target SHALL be shown without a navigation action. Trashed links SHALL show the trash state, and permanently deleted links SHALL retain the fallback title in a broken state.

#### Scenario: Rename or move the target

- **WHEN** a linked Page is renamed or moved within its Workspace
- **THEN** the link still opens the same Page, uses its current title and reveals its current tree position without changing any referring body or revision

#### Scenario: Delete the target to trash, then restore it

- **WHEN** a linked Page goes to trash and later returns
- **THEN** the link displays the unavailable trash state and becomes navigable again after restoration, without a new save on the source Page

#### Scenario: Keep a permanently broken link readable

- **WHEN** a linked Page is permanently deleted
- **THEN** the source retains the link's fallback title, marks it broken and can still save unrelated edits while preserving the existing reference

### Requirement: Show backlinks from active saved source Pages

Folio SHALL list the distinct active source Pages whose current saved bodies link to the selected active Page in the same Workspace. Each source SHALL appear once with its current title and ancestor path. Folio SHALL show the number of unique sources and let the owner follow a source with the existing navigation protection.

#### Scenario: Count a source once and show its current metadata

- **WHEN** a saved Page refers to the target multiple times and the source is later renamed or moved
- **THEN** it appears as one source and the displayed title and path reflect its latest tree position

#### Scenario: Refresh backlinks for trash and body changes

- **WHEN** a source is moved to trash, restored, permanently deleted, saves a different body or restores an older body revision
- **THEN** backlinks match the source's current active status and saved body while previous revisions remain unchanged

#### Scenario: Leave backlinks unchanged after an unsuccessful write

- **WHEN** a body save or history restore fails authorization, target validation, revision checking or its transaction
- **THEN** no saved reference changes and no new body snapshot becomes current

## MODIFIED Requirements

### Requirement: Search the titles and saved text of Workspace pages

Folio SHALL search active Pages by title and latest saved body text in the selected Workspace. Keywords SHALL use case-insensitive literal substring matching, including a single Chinese character. Folio SHALL support a tag filter alone or in conjunction with the keyword. Results SHALL include Page ID, title, excerpt and current ancestor path. Title matches SHALL precede body-only matches, with at most 50 results.

#### Scenario: Search titles and body text

- **WHEN** a search term matches the title of one Page and a nested body block of another Page
- **THEN** both Pages appear, the title match appears first, and the body match includes a relevant excerpt and its current path

#### Scenario: Reflect current saved and active pages

- **WHEN** the user edits a Page, saves a new revision, moves it or puts it in trash
- **THEN** subsequent searches use the current title, latest saved body and path of active Pages, and exclude trashed Pages

#### Scenario: Return an empty result

- **WHEN** an authorized search term matches no Page
- **THEN** the API returns an empty result and the interface shows an explicit empty state

#### Scenario: Find tagged Pages with or without a keyword

- **WHEN** the owner selects a Workspace tag and optionally enters a keyword
- **THEN** Folio only returns active Pages carrying that tag and, when a keyword is present, matching that keyword

### Requirement: Navigate from debounced search results

Folio SHALL debounce keyword input and display loading, empty and recoverable error states for searches and tag filters. Results SHALL clear when both keyword and tag are absent. Opening a result SHALL select the Page and reveal it in the knowledge tree, using the same unsaved-work protections as ordinary navigation.

#### Scenario: Change terms while searching

- **WHEN** the user types several terms in quick succession or clears the search field
- **THEN** Folio waits for the latest nonblank term, or uses the active tag alone when the term is cleared, and earlier responses cannot replace the current selection's state

#### Scenario: Open a nested match with an edited page open

- **WHEN** the user clicks a nested Page result while another Page has unsaved changes
- **THEN** the existing confirmation protects the draft, and confirming navigation opens the matching Page and expands its ancestors

#### Scenario: Recover from a failed search

- **WHEN** a search or tag filter request fails
- **THEN** the interface presents the error, preserves the term and tag, and lets the user retry
