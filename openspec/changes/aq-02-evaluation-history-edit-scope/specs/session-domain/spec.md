# Spec Delta

## ADDED Requirements

### Requirement: Persist only a self-contained current Turn increment
For each successful Turn, the Session SHALL retain at most one newly versioned native bundle containing only the current Turn’s approved messages. It SHALL NOT reclassify inherited history as current content or retain restricted material through a derivative. If safe separation, eligibility or complete call/return pairing cannot be proven, it SHALL omit the entire native increment and preserve the existing business retention decision.

#### Scenario: Three safe Turns
- **WHEN** three consecutive safe messages A, B and C complete using prior history
- **THEN** each retained bundle includes only its own exchange and the third request, when the budget fits, contains A and B exactly once before C
- **AND** an idempotent retry of a successful submission does not add another exchange

#### Scenario: Ambiguous or prohibited content
- **WHEN** a new native group has an unmatched tool call, duplicate call identity, unproven boundary, transient selection, restricted tool content or ineligible source-derived text
- **THEN** no such native content or derived digest is persisted, and the business transcript still follows its own display and retention rules

#### Scenario: Aborted Turn
- **WHEN** cancellation wins before commit or the success transaction fails
- **THEN** no partial native group, business exchange or candidate is retained

### Requirement: Read legacy native history conservatively
The Session SHALL identify bundle semantics by explicit version, keep old rows unchanged and exclude unverifiable multi-Turn, incompatible, damaged or ambiguous packages from replay without breaking transcript reads.

#### Scenario: Existing mixed-version Session
- **WHEN** a legacy package may include previous Turns and a subsequent approved increment is valid
- **THEN** replay does not import the ambiguous prefix, the new increment remains independently selectable and the separately authorized transcript remains readable
- **AND** message similarity or repeated prompt text is never used to deduplicate distinct Turns
