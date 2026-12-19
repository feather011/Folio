# KB-01 · Workspace page search

## ADDED Requirements

### Requirement: Search the titles and saved text of Workspace pages

Folio SHALL search active Pages by their title and latest saved body text within the selected Workspace. The query SHALL match a literal substring regardless of case, including a single Chinese character. Each result SHALL include the Page ID, title, a short excerpt and its current ancestor path. Folio SHALL order title matches before body-only matches and return at most 50 results.

#### Scenario: Search titles and body text

- **WHEN** a search term matches the title of one Page and a nested body block of another Page
- **THEN** both Pages appear, the title match appears first, and the body match includes a relevant excerpt and its current path

#### Scenario: Reflect current saved and active pages

- **WHEN** the user edits a Page, saves a new revision, moves it or puts it in trash
- **THEN** subsequent searches use the current title, latest saved body and path of active Pages, and exclude trashed Pages

#### Scenario: Return an empty result

- **WHEN** an authorized search term matches no Page
- **THEN** the API returns an empty result and the interface shows an explicit empty state

### Requirement: Enforce Workspace scope for search

Folio SHALL derive the caller's identity from the existing authentication context and enforce Workspace ownership before reading search data. Search SHALL access only the selected Workspace and SHALL work independently of Agent availability.

#### Scenario: Refuse an unauthenticated or out-of-scope search

- **WHEN** a request has missing or invalid credentials, or an authenticated caller requests a Workspace they cannot access
- **THEN** the API returns `401` for invalid credentials or `404` for an inaccessible Workspace, with no search results

#### Scenario: Keep results in the selected Workspace

- **WHEN** the same term appears in Pages of two Workspaces owned by the same user
- **THEN** the results include only Pages of the selected Workspace

### Requirement: Navigate from debounced search results

Folio SHALL debounce search input, display loading, empty and recoverable error states, and clear results for blank input. Opening a result SHALL select the Page and reveal it in the knowledge tree, using the same unsaved-work protections as ordinary navigation.

#### Scenario: Change terms while searching

- **WHEN** the user types several terms in quick succession or clears the search field
- **THEN** Folio waits for the latest nonblank term, and responses for earlier terms do not replace the latest displayed state

#### Scenario: Open a nested match with an edited page open

- **WHEN** the user clicks a nested Page result while another Page has unsaved changes
- **THEN** the existing confirmation protects the draft, and confirming navigation opens the matching Page and expands its ancestors

#### Scenario: Recover from a failed search

- **WHEN** the search request fails
- **THEN** the interface presents the error, preserves the term, and lets the user retry
