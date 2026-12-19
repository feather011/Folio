# Knowledge Workspace — Trash

## ADDED Requirements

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

## REMOVED Requirements

### Requirement: Delete only nodes with no children

**Reason**: Recoverable deletion supports both removing one level and archiving an entire subtree.

**Migration**: Move existing node deletes to the Workspace trash. Use the separate confirmed empty-trash action for permanent removal.
