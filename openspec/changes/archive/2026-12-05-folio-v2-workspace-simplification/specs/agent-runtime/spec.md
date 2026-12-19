# Spec Delta

## MODIFIED Requirements

### Requirement: Admit a Run from trusted and frozen Session state
Folio SHALL create a Run only for an authenticated owner and an active Session in the owner's Workspace. Before model execution it SHALL freeze the Session Goal/Instructions, selected mode, approved capability set, Run-scoped `@` selectors, resolved Page/Revision basis, search policy, history version, and a context-independent input fingerprint; client identity and capability implementations SHALL be ignored or rejected.

#### Scenario: Reject a foreign Session
- **WHEN** an authenticated owner submits a Run for a Session outside their Workspace
- **THEN** Folio returns a non-disclosing unavailable-resource response and creates no Run

#### Scenario: Freeze the supported mode and tools
- **WHEN** a Run is admitted with a supported explicit or recommended mode
- **THEN** its persisted non-sensitive basis records the selected mode and server-approved capabilities, and later Session changes affect only later Runs

#### Scenario: Reject unavailable mode or capability
- **WHEN** a requested mode or capability is not enabled by the server policy
- **THEN** Folio rejects admission without registering that tool or starting model execution

#### Scenario: Freeze Session instructions and source selection
- **WHEN** a Run is admitted with Session instructions and zero or more valid `@` selectors
- **THEN** the immutable basis contains those exact instructions, selectors, and resolved Page/Revision references without reading mutable Context configuration

## ADDED Requirements

### Requirement: Enforce Workspace-wide or explicit Run-scoped internal retrieval
Internal retrieval SHALL search only active Pages authorized in the current Workspace when a Run has no `@` selectors. When selectors are present, every retrieval and formal read SHALL be restricted to their resolved Page set and SHALL NOT fall back to the whole Workspace.

#### Scenario: Search the default Workspace range
- **WHEN** a registered search tool executes in a Run without explicit selectors
- **THEN** the service searches only the Pages resolved from the authenticated Workspace at Run admission and applies current authorization/lifecycle checks

#### Scenario: Keep an explicit selection narrow
- **WHEN** a registered search tool executes in a Run with explicit Page or Folder selectors
- **THEN** the service applies the frozen resolved Page allowlist and returns no candidate outside it

#### Scenario: Refuse a stale frozen Revision candidate
- **WHEN** current-only Retrieval returns a candidate whose Revision differs from the Run's frozen Revision for that Page
- **THEN** the candidate is rejected or the retrieval operation fails closed according to the existing consistency contract, without substituting another Revision

### Requirement: Revalidate Run source access without widening its frozen range
Formal source reads SHALL recheck current owner, Workspace, Page lifecycle, and source authorization. A frozen Run basis SHALL NOT preserve access after revocation, and an unavailable source SHALL NOT cause the search range to widen.

#### Scenario: Revoke a mentioned source during a Run
- **WHEN** a Page in the frozen `@` source set is trashed, deleted, or becomes unauthorized before a tool read
- **THEN** the service withholds its body and does not search or read outside the frozen set

#### Scenario: Default Workspace changes during a Run
- **WHEN** Workspace Knowledge changes after the Run was admitted without selectors
- **THEN** the Run does not silently add or remove Pages from its frozen membership, while each access still rechecks current authorization and lifecycle and fails closed if the source has changed or become unavailable
