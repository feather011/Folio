# Spec Delta

## MODIFIED Requirements

### Requirement: Revalidate sources before returning candidates

Retrieval MUST recheck authorization and Page state before returning candidates. Provider calls MUST finish before the fresh response snapshot. Coverage, ranking, sources, and display metadata MUST use that snapshot, protected through assembly. Conflicts receive bounded retries and then fail without candidates.

#### Scenario: Scope is revoked during retrieval
- **WHEN** a Page becomes unauthorized, trashed, deleted or changes its current input while query embedding is in progress
- **THEN** the final snapshot re-resolves authorization and coverage, excludes inaccessible or stale candidates, and follows current-scope fallback rules.

#### Scenario: A source changes during final response assembly
- **WHEN** a Page edit, trash, deletion, Workspace ownership change or other authorization change races with final candidate and source resolution
- **THEN** the response is assembled from a snapshot protected against those writes, or the conflicting snapshot is retried without returning its stale candidates.

#### Scenario: Retrieval cannot establish a stable snapshot
- **WHEN** relevant writes conflict with every permitted final-snapshot attempt
- **THEN** Retrieval returns `409 scope_changed` after the configured bounded retry limit and returns no candidate from a stale snapshot.

#### Scenario: A newer Page input is not indexed yet
- **WHEN** the final snapshot observes an active Page whose current revision, title or lifecycle has no complete active Generation
- **THEN** the entire authorized request uses current literal fallback and does not return chunks from an older Generation.
