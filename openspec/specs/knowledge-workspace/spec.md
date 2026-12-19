## Purpose

Folio provides a personal knowledge workspace with independent knowledge management and a first-class Agent experience. This spec records the confirmed product baseline. The delivery scope of each phase is specified in its change.

## Requirements

### Requirement: One knowledge tree per Workspace

A Workspace SHALL group folders and pages in one acyclic tree. Each item SHALL have at most one structural parent in the same Workspace. A folder can contain folders and pages, and a page can contain only subpages. A folder or page without a parent appears at the Workspace root.

#### Scenario: Organize a subpage under a page

- **WHEN** a user creates a subpage inside a page that itself lives in a folder
- **THEN** the subpage appears under its parent page in the same Workspace tree

### Requirement: Independent knowledge management

Folio SHALL support rich-text page editing, Markdown, tags, Properties, bidirectional page links with backlinks, and full-text search independently of Agent availability.

#### Scenario: Find and edit a page with the Agent idle

- **WHEN** the user searches their knowledge base with no Agent conversation running
- **THEN** the user can open a matching page and edit its content

#### Scenario: Follow a backlink

- **WHEN** a page links to another page in the knowledge base
- **THEN** the target page exposes a backlink to the linking page without altering either item's structural parent

### Requirement: Local owner and default Workspace

Folio SHALL accept a local access token only in local development mode. On first access the authenticated owner SHALL receive an empty default Workspace. Subsequent access SHALL reuse that Workspace. Existing demo notes SHALL remain accessible through the separate local demo.

#### Scenario: Open the workspace on first and subsequent visits

- **WHEN** an owner with no default Workspace enters a valid token and later reopens Folio
- **THEN** the first visit shows an empty tree and later visits return the same Workspace with any saved items

#### Scenario: Reject local credentials outside local development

- **WHEN** a request presents a local development token outside local development mode
- **THEN** the credential does not authorize any knowledge access

#### Scenario: Preserve previous demo edits

- **GIVEN** the technical demo contains a saved edit
- **WHEN** the owner opens their first formal Workspace
- **THEN** the new tree is empty and the demo still returns the previously saved edition

### Requirement: Ownership on every knowledge request

The backend MUST derive `owner_id` from trusted server-side authentication context. Folio MUST verify ownership on every knowledge read or write, including access to workspaces, nodes, pages, revisions and operation targets. Invalid credentials SHALL receive `401`. A missing or out-of-scope resource SHALL receive `404` without disclosing its existence or changing any data.

#### Scenario: Deny missing or invalid credentials

- **WHEN** a request to a knowledge API carries no token or an invalid token
- **THEN** the API returns `401` and neither reads nor writes knowledge data for the request

#### Scenario: Prevent reads and writes outside the Workspace scope

- **WHEN** an authenticated user requests another owner's Workspace or supplies a node, page, revision or parent from outside the authorized Workspace
- **THEN** the resource is treated as unavailable and the request has no data effect

#### Scenario: Ignore caller claims of ownership

- **WHEN** a caller attempts to select or override `owner_id` through request data
- **THEN** the request cannot access data under that claimed identity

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

### Requirement: Move a node within the Workspace tree

An owner SHALL be able to move a Folder or Page to the root or to an allowed parent in the same Workspace. A successful move SHALL preserve the identity, descendants, and page content. Folio MUST reject a move to the node itself, a descendant, or a parent of an incompatible type, leaving the persisted tree unchanged.

#### Scenario: Move an item with descendants

- **WHEN** the owner moves a folder and its subtree into another allowed folder
- **THEN** the moved folder appears under the destination with the same descendants, and its pages still open with their saved content

#### Scenario: Reject a cyclic move or an incompatible parent

- **WHEN** a user moves a node under itself or a descendant, or attempts to put a folder under a page
- **THEN** the API rejects the move and the original hierarchy is retained

#### Scenario: Keep the tree acyclic during concurrent moves

- **WHEN** two concurrent moves would form a cycle if both succeeded
- **THEN** the final stored hierarchy is acyclic and the incompatible move is rejected

### Requirement: Persist a revision on explicit page save

An owner SHALL be able to open and edit a Page and explicitly save its native BlockNote JSON. Each successful save SHALL atomically make a new immutable body snapshot current. The history API SHALL list and return body revisions. Title, parent and other node metadata SHALL stay outside page revision history. Editing SHALL work without an Agent session.

#### Scenario: Read the saved content and earlier revision

- **WHEN** the owner opens a page, saves a formatted edit, and reloads the workspace
- **THEN** the editor shows the saved structure and incremented revision, and the history API still returns the earlier snapshot

#### Scenario: Read body history after a rename or move

- **WHEN** the owner renames or moves a page and then reads its body history
- **THEN** the page has the same body revisions and each snapshot contains no historical node title or position

### Requirement: Preserve conflicting page drafts

A save MUST supply the page revision on which the draft is based. A stale save SHALL return `409` and create no new revision. The editor SHALL surface the conflict and keep the unsaved draft available until the user decides how to proceed.

#### Scenario: Resolve competing saves without lost updates

- **WHEN** two editors save changes from the same page revision
- **THEN** one save succeeds, the other receives `409` and keeps its draft, and the API exposes only the successful new revision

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

### Requirement: Enforce Workspace scope for search

Folio SHALL derive the caller's identity from the existing authentication context and enforce Workspace ownership before reading search data. Search SHALL access only the selected Workspace and SHALL work independently of Agent availability.

#### Scenario: Refuse an unauthenticated or out-of-scope search

- **WHEN** a request has missing or invalid credentials, or an authenticated caller requests a Workspace they cannot access
- **THEN** the API returns `401` for invalid credentials or `404` for an inaccessible Workspace, with no search results

#### Scenario: Keep results in the selected Workspace

- **WHEN** the same term appears in Pages of two Workspaces owned by the same user
- **THEN** the results include only Pages of the selected Workspace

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

### Requirement: Export a Workspace as a Markdown ZIP

Folio SHALL allow an owner to download the complete active tree within the supported transfer limits. Folders SHALL map to directories and Pages to Markdown files. The manifest SHALL carry every node's type, path and parent path, preserving child Pages and empty Folders. The ZIP SHALL omit other Workspaces, trash, drafts and history.

#### Scenario: Export a tree with duplicate titles and child Pages

- **WHEN** the Workspace contains identical sibling titles, an empty Folder and a Page with child Pages
- **THEN** the ZIP has unique portable paths, working relative references within the archive, and sufficient manifest metadata to reconstruct the hierarchy on import

#### Scenario: Follow a relative reference across directories

- **WHEN** an exported Page links to another Page in a different folder of the same package
- **THEN** the Markdown uses a path relative to the source file and reimport resolves that path to the corresponding newly assigned Page ID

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

### Requirement: Import portable metadata and rebuild Page links

Folio SHALL create new Page IDs for newly imported files, map tags through existing Workspace tag semantics, and resolve relative links using portable paths. Unresolved references SHALL keep readable text and an original destination, without becoming an active Folio link. Folio SHALL ignore imported Page IDs as identities.

#### Scenario: Round-trip a linked archive

- **WHEN** the owner imports a Workspace ZIP into an empty Workspace
- **THEN** supported body content, tags and typed hierarchy are recreated under new Page IDs, and resolved links and backlinks point to the corresponding new Pages

#### Scenario: Handle a missing or previously imported target

- **WHEN** a relative link cannot be resolved in the import, or its manifest target is an exact previously imported active Page at the same destination
- **THEN** Folio reports and keeps the unresolved reference as text, or links to the authorized previously imported Page respectively

### Requirement: Apply a confirmed Markdown import atomically

Folio SHALL recheck the authorized destination and the reviewed preview before making changes. It SHALL atomically create the planned nodes, first body revisions, tag assignments and link index. It SHALL prevent retries of the same source and destination from creating duplicates.

#### Scenario: A reviewed destination changes before apply

- **WHEN** a concurrent change would alter the reviewed import plan
- **THEN** Folio writes nothing and asks the owner to refresh and confirm the updated preview

#### Scenario: Write fails during an import

- **WHEN** validation, node creation or index writing fails before the import commits
- **THEN** Folio rolls back the batch, preserves existing knowledge and shows an actionable error

### Requirement: Bound Markdown transfers to authorized files and Workspaces

Folio SHALL validate identity and Workspace on export, preview and apply. It SHALL bound archive entries, paths, upload size and expanded bytes, reject unsafe member paths and unsupported archives, and keep filesystem access limited to the selected transfer files. Import SHALL not retrieve or execute embedded content.

#### Scenario: Reject unsafe archives without effects

- **WHEN** a ZIP exceeds the entry or actual decompressed byte limit, contains unsafe paths, duplicate paths, a non-regular member or uses an unsupported encrypted format
- **THEN** Folio reports the restriction, creates no knowledge data and writes no archive member to a filesystem path

#### Scenario: Refuse a foreign Workspace or preview

- **WHEN** another identity or Workspace is supplied for an export, destination or preview
- **THEN** Folio applies the existing `401` or `404` rules and discloses no source content or destination records

### Requirement: Move a knowledge node to the Workspace trash

Folio SHALL let the Workspace owner delete any active Folder or Page by moving it to trash. The default SHALL move only the selected node to trash and reparent its direct children to its former parent or the Workspace root. The owner SHALL be able to explicitly choose to move the entire active subtree to trash. Both modes SHALL preserve saved bodies and all their revisions.

#### Scenario: Keep children when removing a level

- **WHEN** the owner deletes a nonempty Folder or Page using the default option
- **THEN** the selected node leaves the active tree, its direct children take its former parent, and those children retain their IDs, descendants, saved bodies and revisions

#### Scenario: Move all descendants to trash

- **WHEN** the owner explicitly chooses and confirms deletion of an entire subtree
- **THEN** the active tree excludes the node and its descendants together, and the trash lists them as a single recoverable entry

#### Scenario: Cancel deletion or review a changed selection

- **WHEN** the owner cancels deletion or the affected node set or child destination has changed since the displayed confirmation
- **THEN** the attempted operation leaves both the active tree and trash unchanged, and Folio requires a fresh confirmation for a changed selection

### Requirement: Restore a trash entry to a valid location

Folio SHALL let the owner restore a trash entry to its original parent if that parent is active and valid, or to the Workspace root otherwise. Restore SHALL retain node IDs, archived hierarchy, saved bodies and revisions. Children previously kept in the active tree SHALL retain their current positions.

#### Scenario: Restore an entire subtree

- **WHEN** the owner restores a subtree entry whose original parent is active and valid
- **THEN** the subtree returns beneath that parent with its recorded hierarchy and revisions

#### Scenario: Restore a parent whose children were kept

- **WHEN** the owner restores a node that was deleted with the keep-children option
- **THEN** only the selected node is restored, and the formerly promoted children stay at their current positions

#### Scenario: Restore an entry with an unavailable parent

- **WHEN** the owner restores an entry whose original parent is itself in trash or was permanently deleted
- **THEN** the entry is restored at the same Workspace root with the archived hierarchy intact

### Requirement: Empty the Workspace trash after confirmation

Folio SHALL provide an explicit action to empty the current Workspace trash. The confirmation SHALL state that the affected nodes and all their saved revisions will be permanently deleted. Folio SHALL permanently delete only entries in the confirmed scope after explicit user confirmation.

#### Scenario: Cancel or confirm emptying trash

- **WHEN** the owner opens the empty-trash confirmation
- **THEN** cancellation preserves every entry, while confirmation removes the listed entries and their revisions permanently and leaves the active tree intact

#### Scenario: Trash contents change before confirmation

- **WHEN** the trash changes after the owner has reviewed the scope of an empty-trash operation
- **THEN** the request leaves all entries untouched and the owner can review the updated scope before confirming again

### Requirement: Isolate trashed knowledge and apply changes atomically

The backend SHALL derive the owner from trusted authentication and verify ownership for each trash list, delete, restore and empty operation. Ordinary tree and page APIs SHALL expose only active nodes. Every delete, restore and empty operation SHALL apply atomically within a single Workspace.

#### Scenario: Access an archived or out-of-scope node

- **WHEN** a caller uses an ordinary page or history route for an archived node, or supplies a node or trash entry outside the authorized Workspace
- **THEN** the API returns `404` to an authenticated caller and the request leaves all data unchanged

#### Scenario: A trash operation fails partway

- **WHEN** a write fails while moving children, archiving or restoring a subtree, or emptying the trash
- **THEN** the whole operation rolls back and the active tree, trash and revision history retain their prior states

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
