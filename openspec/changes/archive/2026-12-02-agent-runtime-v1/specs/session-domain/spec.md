# Spec Delta

## MODIFIED Requirements

### Requirement: Commit successful Turns atomically and idempotently

Folio SHALL atomically commit Run success, Turn, compliant messages/history, frozen basis, eligible Evidence/Citations/Proposals and Session activity/sequence. Failed/cancelled Runs SHALL append no Turn or pending content. Owner checks SHALL precede replay; authorized Run ID/canonical persisted-result digest replay detection SHALL precede stale history-version rejection.

#### Scenario: Persist one successful Run result
- **WHEN** the Run Manager submits a complete result while holding the current Run fence
- **THEN** Folio stores the Run, Turn and all eligible dependent records together, advances Session history/activity metadata, and applies an eligible automatic title

#### Scenario: Roll back a failed Turn commit
- **WHEN** any write in a successful-Turn transaction fails
- **THEN** no Run success, Turn, message, model-history state, sequence, title, or activity update from that commit becomes visible

#### Scenario: Replay the same commit after response loss
- **WHEN** an authorized owner resubmits the same Run ID and identical canonical persisted-result digest, even with an old expected history version
- **THEN** Folio returns the original Run and Turn without duplicating records

#### Scenario: Reject conflicting duplicate Run ID
- **WHEN** an authorized owner submits an existing Run ID with different eligible persisted content, retention annotations, or frozen policy
- **THEN** Folio rejects the replay and leaves the committed Run and Turn unchanged

#### Scenario: Do not expose another owner's idempotent result
- **WHEN** a caller submits a Run ID belonging to a Session they do not own
- **THEN** Folio returns the ordinary unavailable-resource response before revealing whether that Run ID exists

#### Scenario: Cancellation competes with the success commit
- **WHEN** a cancellation request races the Run's atomic transition into Committing
- **THEN** the winning database transition is authoritative; once Committing wins, cancellation cannot partially roll back or relabel the Turn

#### Scenario: Committed success survives a lost response
- **WHEN** the success transaction committed but the client did not receive the terminal event
- **THEN** status/retry returns the original successful Run and Turn, and no later exception changes the persisted success into failure

### Requirement: Exclude advanced Session history features from SES-01
Session history SHALL remain linear and SHALL NOT support search, archive, branch, prior-message edit, or history regeneration. RTM-01 adds real Run execution without changing those exclusions.

#### Scenario: Request an unsupported history or execution operation
- **WHEN** a user attempts to branch, search, archive, edit, or regenerate prior messages, or requests an execution operation not provided by RTM-01
- **THEN** the operation is unavailable and persisted linear history remains unchanged
