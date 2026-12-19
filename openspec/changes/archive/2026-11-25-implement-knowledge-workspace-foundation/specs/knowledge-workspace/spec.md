# Knowledge Workspace — MVP-01

## ADDED Requirements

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

### Requirement: Delete only nodes with no children

An owner SHALL be able to delete a Folder or Page with no children. Folio MUST reject deletion while a node has children. After a user initiates deletion of a leaf Page, Folio MUST warn that the page and all its body revisions will be permanently deleted and require a separate explicit confirmation before sending the deletion request. The action SHALL be irreversible.

#### Scenario: Preserve a nonempty node on attempted deletion

- **WHEN** the owner attempts to delete a folder or page that contains children
- **THEN** the operation is rejected and the node, its children, and saved page data remain

#### Scenario: Cancel the second confirmation for a leaf page

- **WHEN** the owner initiates deletion of a leaf page and dismisses the permanent-deletion confirmation
- **THEN** the browser sends no deletion request and the page and all its revisions remain available

#### Scenario: Confirm permanent deletion of a leaf page

- **WHEN** the owner explicitly confirms permanent deletion after initiating deletion of a leaf page
- **THEN** the page disappears from navigation and its body and revision history can no longer be retrieved or restored through Folio

### Requirement: Persist a revision on explicit page save

An owner SHALL be able to open and edit a Page and explicitly save its native BlockNote JSON. Each successful save SHALL atomically make a new immutable body snapshot current. The history API SHALL list and return body revisions. Title, parent and other node metadata SHALL stay outside page revision history. This change SHALL provide no history restoration. Editing SHALL work without an Agent session.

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

## MODIFIED Requirements

### Requirement: One knowledge tree per Workspace

A Workspace SHALL group folders and pages in one acyclic tree. Each item SHALL have at most one structural parent in the same Workspace. A folder can contain folders and pages, and a page can contain only subpages. A folder or page without a parent appears at the Workspace root.

#### Scenario: Organize a subpage under a page

- **WHEN** a user creates a subpage inside a page that itself lives in a folder
- **THEN** the subpage appears under its parent page in the same Workspace tree
