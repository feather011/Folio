# Spec Delta

## REMOVED Requirements

### Requirement: Persist each Session under one authenticated Workspace and fixed Context
**Reason**: Sessions are no longer bound to a Context.
**Migration**: Bind each Session directly to its authenticated Workspace and copy its former effective Context configuration into the Session.

### Requirement: Prevent deletion of a Context with bound Sessions
**Reason**: Context entities are removed.
**Migration**: No Context deletion workflow remains; Session lifecycle is independent.

### Requirement: Record the frozen basis for each successful Turn
**Reason**: The existing contract records a Context Snapshot as the root of the Turn basis.
**Migration**: Store the complete context-independent Run input basis on each Run and successful Turn, including Session configuration version, mode, capabilities, selectors, effective sources and search policy.

### Requirement: Freeze Session formal source and custom Scope selectors explicitly
**Reason**: Persistent per-Session Focus and Scope selectors are removed.
**Migration**: Resolve and freeze explicit `@` selectors separately for each Run.

### Requirement: Resolve Context and Session sources deterministically
**Reason**: Context/Session selector merging no longer exists.
**Migration**: Resolve one Run's mentions deterministically, deduplicate overlapping Page/Folder selections, and reject invalid or unauthorized selectors without widening scope.

### Requirement: Preserve CTX-01 Context snapshots and authorize exact source reads
**Reason**: New Sessions no longer consume Context snapshots.
**Migration**: Preserve exact Revision reads and current authorization checks through the context-independent Run input basis.

## ADDED Requirements

### Requirement: Bind each Session directly to one authenticated Workspace
Folio SHALL create and manage a Session under exactly one authenticated owner and Workspace, without requiring a Context entity or identifier.

#### Scenario: Create a Session in a Workspace
- **WHEN** an authenticated owner creates a Session in an accessible Workspace
- **THEN** the Session is owned by that Workspace and can be listed, opened, and deleted through Workspace-scoped routes

#### Scenario: Reject a Session from another Workspace
- **WHEN** a caller requests a Session outside the authenticated owner's Workspace
- **THEN** Folio returns the normal unavailable-resource response without exposing Session data

### Requirement: Store Goal and Instructions on the Session
Folio SHALL store editable Goal and Instructions on each Session; a Run SHALL freeze their values at admission and later edits SHALL affect only subsequent Runs.

#### Scenario: Create a Session without Goal or Instructions
- **WHEN** an owner creates a new Session and leaves the optional fields empty
- **THEN** the Session is usable and its Run receives empty Goal and Instructions

#### Scenario: Change instructions during an admitted Run
- **WHEN** the owner changes Session Goal or Instructions after a Run has been admitted
- **THEN** that Run continues using its frozen values and a later Run uses the updated values

### Requirement: Apply `@` source selectors only to one Run
Folio SHALL accept Page and Folder mentions as Run input. Without mentions, internal retrieval SHALL cover the authorized current Workspace; with mentions, retrieval SHALL be restricted to their resolved Pages for that Run.

#### Scenario: Search the Workspace without mentions
- **WHEN** an owner starts a Run without `@` selectors
- **THEN** registered internal search tools can search only active Pages authorized in the current Workspace

#### Scenario: Restrict a Run to mentioned sources
- **WHEN** an owner starts a Run with one or more valid Page or Folder mentions
- **THEN** internal search and formal reads are restricted to the deduplicated Pages resolved from those mentions

#### Scenario: Resolve a Folder mention
- **WHEN** a Run is admitted with a Folder mention
- **THEN** Folio resolves its active descendant Pages, including nested Page descendants, under the Workspace consistency boundary

#### Scenario: Reject an invalid or unauthorized mention
- **WHEN** a Run includes a missing, trashed, foreign, or otherwise unauthorized Page or Folder
- **THEN** admission fails closed and does not broaden the source range

### Requirement: Freeze the complete context-independent Run input basis
Each admitted Run SHALL persist an immutable basis containing the Session Goal/Instructions version, Workspace and Session identity, selected mode, approved capabilities, explicit selectors, resolved Page/Revision set, search policy, and a stable fingerprint. Successful Turns SHALL retain a reference to that basis.

#### Scenario: Preserve the basis after Session changes
- **WHEN** Session settings or Knowledge change after a Run is admitted
- **THEN** the Run and its successful Turn retain their original frozen basis and later Runs resolve a new basis

#### Scenario: Keep historical execution bases independent of Knowledge retention
- **WHEN** a source Page is permanently deleted after a successful Turn
- **THEN** its historical basis preserves non-sensitive source identity without a foreign key that blocks deletion or a copied Page body

### Requirement: Migrate legacy Context instructions and Run history
Folio SHALL copy each bound Context's published Goal and Instructions into its Sessions. Legacy Focus/Scope selections and search overrides SHALL be retained only in the historical Run/Turn bases that used them; they SHALL NOT constrain new Runs. A Context with no Sessions SHALL NOT create a new product object.

#### Scenario: Migrate Sessions sharing one Context
- **WHEN** several Sessions reference one Context and have historical Runs with different effective selectors or policies
- **THEN** each Session receives the published Goal/Instructions while each historical Run keeps its own original frozen basis

#### Scenario: Start a new Run after migration
- **WHEN** an owner starts a new Run in a migrated Session without `@` selectors
- **THEN** the Run uses the current Workspace-wide source range and established mode defaults, not legacy Focus/Scope selectors or overrides

#### Scenario: Migrate a Context with no Sessions
- **WHEN** a Context has no bound Session at migration time
- **THEN** no Session or Workspace configuration is fabricated from it

### Requirement: Retain established linear history and successful Turn semantics
Folio SHALL preserve the existing linear transcript, selective model-history persistence, idempotent successful Turn commit, and Session-owned deletion semantics after removing Context binding.

#### Scenario: Delete a Session after V2 migration
- **WHEN** its owner confirms permanent Session deletion
- **THEN** Folio removes that Session's configuration, Runs, Turns, messages, Evidence, Citations, and Proposals without deleting Workspace Knowledge or another Session's data
