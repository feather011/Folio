# KB-05 · Knowledge Base quality

## MODIFIED Requirements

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

#### Scenario: Preserve a draft when another session trashes its Page

- **WHEN** the current authenticated session holds unsaved Page edits and the Page becomes unavailable during a save or tree refresh, including when local draft storage has failed
- **THEN** Folio keeps the current unsaved body accessible in the same authorized editing session and offers a way to copy it before the user leaves
- **AND** if that Page is restored, Folio checks its latest saved revision before allowing the draft to be saved

#### Scenario: Local storage or authorization changes before the editor closes

- **WHEN** an unsaved edit cannot be verified in local storage or the current access expires
- **THEN** Folio keeps the latest edit in tab memory under its original owner, Workspace, Page and writer identity until it is verified in storage, saved or explicitly discarded
- **AND** a changed or unauthenticated session cannot inspect or consume the retained draft

### Requirement: Export an active Page as portable Markdown

Folio SHALL let the Workspace owner download the current saved body of an active Page as UTF-8 Markdown, with its title and tag names in portable front matter. Representable body structure SHALL be retained. Folio SHALL report content degradations and preserve readable text for unavailable links.

#### Scenario: Export a Page with a draft

- **WHEN** the user exports a Page while its editor contains unsaved changes
- **THEN** the file contains the latest saved body, current title and current tags, and the draft and version history stay unchanged

#### Scenario: Degrade references outside the single Page export

- **WHEN** the saved body links to another Page that is outside the single-file download
- **THEN** the file preserves the target title as readable text with an explicit out-of-scope marker, and the interface reports the degradation

#### Scenario: Download a Page from a Workspace outside ZIP limits

- **WHEN** an authorized Page satisfies the single-file transfer limits and an unrelated Workspace branch exceeds ZIP path or node limits
- **THEN** Folio exports the selected Page and applies its existing reference degradation rules
- **AND** Folio reads only the selected saved revision, its tags and the display titles of authorized referenced Pages, and exports self-references using a safe relative filename

### Requirement: Preview Markdown files and directory imports

Folio SHALL let an owner select one or more Markdown files or a ZIP for an authorized destination. Before writing, Folio SHALL show planned Folder, Page and Tag counts, conflicts, skipped items and content warnings. The user SHALL be able to cancel or choose between skipping and renaming existing-name conflicts.

#### Scenario: Preview a generic ZIP

- **WHEN** the owner selects a valid ZIP with nested directories and Markdown files
- **THEN** the preview shows its Folder and Page hierarchy, uses the metadata title or filename for each Page, and writes no knowledge data

#### Scenario: Review a destination collision or repeated source

- **WHEN** the destination contains a same-kind naming conflict or the same source was already imported at that destination
- **THEN** Folio distinguishes same-destination repetitions by normalized source path and content, previews skipped or renamed items, and keeps existing Pages and versions intact

#### Scenario: Inspect the selected files and a Page body before importing

- **WHEN** the owner selects or drops a valid transfer batch
- **THEN** Folio prepares its import plan automatically, shows compact counts alongside the file entries, and waits for explicit confirmation before writing
- **AND** opening a Page entry with a pointer or keyboard shows a read-only preview of that source Page, with embedded content inactive
- **AND** closing the Page preview returns to the same reviewed plan and writes no knowledge data

#### Scenario: Change the destination or collision policy

- **WHEN** the owner changes the destination or collision policy for the selected transfer batch
- **THEN** Folio regenerates the plan and makes confirmation available after the updated preview is ready

#### Scenario: Handle separate source Folders with the same title

- **WHEN** more than one source Folder would map to the same existing destination Folder
- **THEN** the preview allows at most one of those source Folders to reuse that destination and lists the remaining branches as skipped or renamed according to the selected collision policy
- **AND** confirmation preserves the reviewed branch structure
- **AND** skipping a Folder skips its subtree, while renaming puts the entire subtree beneath the renamed Folder and keeps links scoped to the original full source paths

### Requirement: Create and navigate knowledge items

An owner SHALL be able to create a Folder or Page at the root or beneath a valid parent, rename either kind, and navigate the persisted hierarchy. Siblings SHALL be allowed to share a name. Every node's unique identity SHALL be its ID. A new Page SHALL start with an editable blank document and initial revision. A name change SHALL preserve the node's ID, descendants, and saved page body.

#### Scenario: Create, rename and reopen after reload

- **WHEN** the owner creates a folder and a page inside it, then renames the folder or page and reloads Folio
- **THEN** the tree shows the saved names and the page opens with the same identity and contents

#### Scenario: Create an editable blank page

- **WHEN** the owner opens a newly created page
- **THEN** the editor shows a blank document at revision 1

#### Scenario: Operate on one of two siblings with the same name

- **WHEN** the owner creates two siblings with the same name and renames one of them
- **THEN** both siblings have distinct IDs and the operation changes only the selected ID

#### Scenario: Retry opening a Page after a temporary read failure

- **WHEN** an active Page fails to load on its first request
- **THEN** Folio keeps the selected Page and offers a direct retry for its contents

#### Scenario: View a long title at a narrow viewport

- **WHEN** an accepted node name contains a long unbroken word and the Page is open at a narrow viewport
- **THEN** the Page heading allows the name to wrap within the document and the Page actions remain reachable
