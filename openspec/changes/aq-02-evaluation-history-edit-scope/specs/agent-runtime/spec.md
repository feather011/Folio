# Spec Delta

## ADDED Requirements

### Requirement: Select complete authorized history within the request budget
The Runtime SHALL admit the newest contiguous eligible Turn suffix that fits after mandatory content, actual tool definitions, protocol overhead, safety margin and output reserve. It SHALL keep the current exchange and complete call/return groups intact, distinguish exclusions from truncation and register only the included historical dependencies. Authorization SHALL be checked again before dispatch and commit.

#### Scenario: Exceed the available history budget
- **WHEN** the newest valid Turn fits but the next older Turn does not
- **THEN** only the newer Turn is sent, without partial tool returns, skipped gaps or dependencies on the discarded Turn

#### Scenario: Mandatory request cannot fit
- **WHEN** the current mandatory request alone exceeds the trusted limit or no reliable count exists
- **THEN** the Run fails safely before that provider request without raising limits or truncating mandatory input

#### Scenario: Revalidate after prior delivery
- **WHEN** a necessary historical source loses access after inclusion
- **THEN** the next dispatch or successful commit is blocked, and previous access cannot authorize further use

### Requirement: Preserve safe internal follow-up references
The Runtime MAY offer a non-evidentiary pointer to an unambiguous retained internal citation of the immediately preceding successful Turn. It SHALL verify ownership, retention, current access and exact Page/Revision membership in this Run's source scope. It SHALL NOT replay a suppressed answer, old tool payload, transient data, stale alias or a replacement Revision through that pointer.

#### Scenario: Follow up on an eligible citation
- **WHEN** a previous source-bound answer has no replayable native body and exactly one eligible cited internal Page and Revision
- **THEN** an in-budget reference can guide a new authorized read but cannot independently support a new citation or candidate
- **AND** only newly delivered eligible evidence can support the new answer

#### Scenario: Denied, missing or ambiguous referent
- **WHEN** the prior target is ambiguous, outside the current scope, stale, deleted, withdrawn, transient or not reliably classified
- **THEN** the Runtime withholds the pointer and protected content and allows clarification or independent authorized research

### Requirement: Bind Editing scope to a single Run
The Runtime SHALL bind one effective edit scope, target and applicable anchor to preparation, admission, submission identity and frozen execution. Tool discovery, invocation and candidate construction SHALL all respect that immutable grant.

#### Scenario: Try to widen an active Run
- **WHEN** instructions, a forged tool call, a mismatched plan handle or a reused submission attempts to change the grant
- **THEN** no broader candidate is staged and the existing Run cannot be widened

#### Scenario: Start a newly authorized action
- **WHEN** the user explicitly expands editing scope after ending the old action
- **THEN** a new Run with a distinct submission revalidates the target and freezes the new scope and current Revision independently
