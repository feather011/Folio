## ADDED Requirements

### Requirement: Persist independently validated partial candidates without declaring complete success
Folio SHALL permit a partial outcome to expose a candidate only after an independent atomic validation of owner, authorization, frozen Revision, edit scope, evidence, idempotency and candidate completeness. A Run-local tentative object alone SHALL NOT become a formal candidate and Knowledge writes SHALL continue to require user confirmation.

#### Scenario: Final explanation fails after a valid candidate
- **WHEN** final explanation fails and a candidate independently satisfies the partial-outcome contract
- **THEN** the system MAY persist the candidate in an explicit partial outcome without declaring a successful complete Turn

#### Scenario: Candidate cannot be independently verified
- **WHEN** the candidate has an unknown source, stale authorization, invalid target or incomplete content
- **THEN** the system SHALL NOT persist or present it as an approved review artifact
