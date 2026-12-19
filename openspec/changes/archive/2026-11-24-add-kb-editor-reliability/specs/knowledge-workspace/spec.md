# KB-02 · Draft recovery and page history

## MODIFIED Requirements

### Requirement: Persist a revision on explicit page save

An owner SHALL be able to open and edit a Page and explicitly save its native BlockNote JSON. Each successful save SHALL atomically make a new immutable body snapshot current. The history API SHALL list and return body revisions. Title, parent and other node metadata SHALL stay outside page revision history. Editing SHALL work without an Agent session.

#### Scenario: Read the saved content and earlier revision

- **WHEN** the owner opens a page, saves a formatted edit, and reloads the workspace
- **THEN** the editor shows the saved structure and incremented revision, and the history API still returns the earlier snapshot

#### Scenario: Read body history after a rename or move

- **WHEN** the owner renames or moves a page and then reads its body history
- **THEN** the page has the same body revisions and each snapshot contains no historical node title or position

## ADDED Requirements

### Requirement: Recover locally persisted page drafts

Folio SHALL persist unsaved Page body edits in the current browser, scoped to the authenticated owner, Workspace, Page and editing instance. The editor SHALL distinguish a draft from saved content, check the latest server revision when recovering it, and retain newer local edits or other editing instances when a save succeeds.

#### Scenario: Return to a Page with a draft

- **WHEN** the user reloads or reopens the Page in the same browser
- **THEN** the matching local draft is available for recovery and the editor identifies recovered content as unsaved

#### Scenario: Recover a draft with an outdated base

- **WHEN** the server revision has advanced since the draft was created
- **THEN** recovering the draft leaves the server unchanged, shows the version conflict, and requires an explicit decision before the draft can be saved against a new base

#### Scenario: Preserve local work across write outcomes

- **WHEN** a save fails, conflicts, or finishes after further edits
- **THEN** the affected unsaved content remains recoverable and success clears only the draft content that was actually saved

#### Scenario: Isolate drafts when changing identity or page

- **WHEN** the user opens a different owner, Workspace or Page, including after a Page is deleted
- **THEN** the editor only offers drafts from the authorized Page identity it loaded

### Requirement: Inspect and compare immutable page revisions

Folio SHALL show the Page's revision list and timestamps and display the complete selected historical body read-only. The owner SHALL be able to view that body alongside the latest loaded saved revision. Opening history SHALL leave any active unsaved draft intact.

#### Scenario: Compare a saved revision with an earlier snapshot

- **WHEN** the owner chooses a historical version and requests comparison
- **THEN** Folio displays both read-only bodies with their respective version numbers and preserves the editable draft

### Requirement: Restore a page revision as a new snapshot

Folio SHALL explicitly confirm revision restoration and require the expected current version. A successful restore SHALL append a new immutable snapshot containing the selected body and update the editor. If the request is stale, unowned or otherwise fails, the saved body and local draft SHALL retain their prior state.

#### Scenario: Restore without altering older revisions

- **WHEN** the owner confirms restoration with the current version
- **THEN** the original snapshot remains available, the current revision increments, and the new snapshot contains the selected historical body

#### Scenario: Refuse a competing restore

- **WHEN** another session changes the current revision before restoration
- **THEN** the API returns `409`, adds no snapshot, and the editor retains the draft and presents the conflict
