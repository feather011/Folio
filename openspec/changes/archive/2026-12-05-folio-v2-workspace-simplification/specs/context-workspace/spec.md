# Spec Delta

## REMOVED Requirements

### Requirement: Persist a Context Workspace configuration
**Reason**: V2 removes Context Workspace as a user-facing product and configuration aggregate.
**Migration**: Copy each bound Session's published Context configuration into that Session during migration; do not create product objects for Contexts with no Sessions.

### Requirement: Keep formal knowledge as live references
**Reason**: Formal source selection becomes explicit per Run through `@` Page/Folder references.
**Migration**: Preserve exact Revision references in historical execution bases; resolve new references when a Run is admitted.

### Requirement: Preserve the editor when switching Context
**Reason**: Users no longer switch Contexts.
**Migration**: The persistent workspace shell keeps the selected Page and draft while Session or Agent mode changes.

### Requirement: Persist a reusable Context independently of Sessions
**Reason**: Context is removed as a reusable product entity.
**Migration**: Sessions become Workspace-owned and retain their own configuration and history.

### Requirement: Keep Focus and search Scope independent
**Reason**: Persistent Focus and Scope configuration is removed.
**Migration**: A Run's explicit `@` selector set constrains retrieval only for that Run; absent selectors mean the authorized current Workspace.

### Requirement: Select formal Focus and Scope sources by Page or Folder
**Reason**: Persistent Focus/Scope selectors are replaced by run-scoped mentions.
**Migration**: Resolve mentioned Pages and Folder descendants at Run admission, deduplicate Pages, and freeze exact Page/Revision references for that Run.

### Requirement: Configure retrieval Scope and search capabilities by Agent mode
**Reason**: Advanced per-Context/per-Session search configuration is removed from the product UI.
**Migration**: Keep the confirmed server-side mode defaults and independent capability registration; do not expose Context search-policy editing.

### Requirement: Freeze source membership and formal Revisions in immutable snapshots
**Reason**: Shared, refreshable Context snapshots are no longer the source of new Run inputs.
**Migration**: Freeze the resolved authorized source basis in an immutable Run input record; retain converted legacy bases for historical Turns.

### Requirement: Detect source changes and require explicit refresh
**Reason**: Users no longer maintain a published Context manifest or refresh it.
**Migration**: Each new Run resolves its own current source basis; an admitted Run remains frozen and each read still rechecks current authorization and availability.

### Requirement: Support run-scoped transient sources without changing shared Context
**Reason**: No shared Context exists to mutate.
**Migration**: Keep transient editor content, selections, and pasted text memory-only for the current Run under existing Runtime retention rules.

### Requirement: Resolve Session overrides through a non-persistent seam
**Reason**: Context overrides and persistent Session selectors are replaced by the Session's own configuration and Run-scoped mentions.
**Migration**: Preserve only per-Session Goal/Instructions and mode; pass `@` selectors as Run input without changing Session configuration.

### Requirement: Handle full Focus injection without silent truncation
**Reason**: Context Focus injection is removed from the user-facing product.
**Migration**: Mentioned Pages remain on-demand readable through authorized tools; any future explicit full-content injection must use the trusted Runtime budget and fail rather than truncate.

### Requirement: Preserve the boundary between frozen revisions and current-only Retrieval
**Reason**: The Context-specific requirement is superseded by the context-independent Run input contract.
**Migration**: Keep the same fail-closed rule under `agent-runtime`: current-only Retrieval must never substitute a different Revision for a frozen Run source.

### Requirement: Preserve immutable Context snapshot references when Knowledge is deleted
**Reason**: New execution records no longer reference Context snapshots.
**Migration**: Converted historical execution bases preserve opaque source identities without Knowledge foreign keys and do not block permanent deletion.

### Requirement: Resolve Focus injection modes deterministically
**Reason**: Focus injection modes are removed from V2.
**Migration**: Do not inject entire mentioned Pages automatically; the Agent reads only through authorized tools and explicit Run scope.

### Requirement: Publish snapshots from a consistent Workspace view
**Reason**: User-published Context refresh is removed.
**Migration**: Use the existing Workspace consistency boundary when resolving and freezing each Run's mentioned Page/Revision set.

### Requirement: Separate durable Context snapshots from run snapshots
**Reason**: The durable Context snapshot aggregate is removed.
**Migration**: Use one context-independent immutable Run input basis; historical Turns retain their converted basis for audit and replay policy.

### Requirement: Keep persistent external source ingestion outside CTX-01
**Reason**: V2 does not add persistent external sources; transient text remains Run-only and external research is a later capability.
**Migration**: No external-material records are created by this change.

### Requirement: Separate refresh preview categories
**Reason**: There is no Context refresh operation in V2.
**Migration**: Source membership is shown in the `@` picker and frozen at Run admission.
