# Spec Delta

## MODIFIED Requirements

### Requirement: Explicit source authorization for every access
The Agent MUST access resources through Folio application services. The service MUST check both current user permission and inclusion in the Run's server-frozen effective Workspace scope on each access. Without `@` selectors the scope is the active Workspace; supplied selectors narrow it. The active Page, backlinks, and search results SHALL NOT expand the frozen scope.

#### Scenario: Deny a source outside the explicit selection
- **WHEN** the Agent requests an unselected source that is currently visible in the editor or linked from an allowed note
- **THEN** the application service denies access and keeps the source out of the Agent response

#### Scenario: Deny a selected source after permission is removed
- **WHEN** the Agent accesses a selected source after the user loses access to it
- **THEN** the application service denies the read

### Requirement: Context-based assistance with visible evidence
Within the authorized frozen Run scope, the Agent SHALL support questions, cross-note retrieval, summaries, drafting, and knowledge relationship suggestions. Folio SHALL expose sources and operation results to the user.

#### Scenario: Review sources from a Context answer
- **WHEN** the Agent answers a question using selected notes and runs a note tool
- **THEN** the user can see the sources and the operation result alongside the reply
