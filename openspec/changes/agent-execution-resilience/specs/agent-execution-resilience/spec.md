## ADDED Requirements

### Requirement: Recover only classified safe failures within the original Run budget
The system SHALL classify failures and use bounded recovery only when the attempted operation is safe to retry and its outcome is known. Every retry and recovery SHALL consume the original Run's limits, and unknown side effects, lost fences, cancellation and authorization failures SHALL fail closed.

#### Scenario: Temporary known provider failure
- **WHEN** a provider explicitly reports an authorized retryable transient failure with a known outcome
- **THEN** the system MAY retry with bounded backoff while checking cancellation, deadline and remaining resources

#### Scenario: Confirmed pre-dispatch connection failure
- **WHEN** the transport proves the request was not dispatched because connection establishment failed
- **THEN** the Runtime MAY make at most two additional attempts, charging each physical request to the same Run and rechecking cancellation, deadline, lease and remaining budget before dispatch

#### Scenario: Request delivery is not proven absent
- **WHEN** a read/write timeout, HTTP error, rate limit, provider error or other transport failure occurs after dispatch may have started
- **THEN** the Runtime SHALL NOT retry automatically and SHALL preserve any outstanding output reservation

#### Scenario: Provider outcome is unknown
- **WHEN** the request may have been sent but its outcome or charge is unknown
- **THEN** the system SHALL preserve the ambiguity and SHALL NOT blindly replay it

### Requirement: Preserve exact evidence in bounded page reads
The system SHALL allow a long frozen authorized Page to be read in bounded portions with exact Revision and source locations. Only delivered text is eligible as evidence, and truncation and continuation SHALL be explicit.

#### Scenario: Read a later page segment
- **WHEN** a Run requests a later segment of an authorized frozen Revision
- **THEN** the returned source locators SHALL match that segment and SHALL NOT make unseen text citable

### Requirement: Allow a subscriber to reconnect to the same local Run
The system SHALL keep one fenced in-process executor independent of client connection and permit authenticated re-subscription while preserving explicit cancellation and database-authoritative terminal status.

#### Scenario: Disconnect during running
- **WHEN** a subscriber disconnects before the execution ends
- **THEN** execution SHALL continue within its original resource limits and an authorized subscriber MAY reconnect without starting another Run

#### Scenario: Process is lost
- **WHEN** the owning process stops and the lease expires
- **THEN** the system SHALL recover a safe terminal status without resuming an unverified execution checkpoint

### Requirement: Account resources across recovery attempts
The system SHALL track model requests, tool calls, elapsed time, estimated input, settled output and outstanding reservations against the original Run's finite configurable limits.

#### Scenario: Recovery follows a failed request
- **WHEN** a Run retries or recovers an operation
- **THEN** resources already used or reserved SHALL remain charged against the same Run limits

### Requirement: Reserve and settle model output
The system SHALL reserve the configured output allowance before dispatch and settle it only from a valid response usage receipt.

#### Scenario: Verified output settles the request reservation
- **WHEN** a provider returns a valid output token count within the request's reservation
- **THEN** the Run SHALL atomically replace that reservation with the verified output count before another model request can be dispatched

### Requirement: Preserve unverified resource usage
The system SHALL retain conservative reservations when request delivery or usage cannot be verified.

#### Scenario: Output usage is unknown
- **WHEN** a request outcome or output usage cannot be verified
- **THEN** Folio SHALL preserve the outstanding reservation and SHALL NOT treat unknown output as zero

### Requirement: Report safe recovery progress
The system SHALL stream a bounded recovery state only for classified retries, without changing Run success, authorization or resource state.

#### Scenario: Bounded retry status is streamed
- **WHEN** a known safe provider retry is scheduled or completed
- **THEN** the current subscriber MAY receive a bounded recovery-state event that does not change the Run's success, authorization, or resource state

### Requirement: Preserve finalization capacity under configured request limits
Research SHALL stop exploration before consuming the last model request needed for synthesis. Planned document generation SHALL preserve its required section, candidate, and final-review request reserve. An unresolved required source or evidence gap SHALL remain incomplete and SHALL NOT be represented as a completed result.

#### Scenario: Ordinary Research reaches its final request reserve
- **WHEN** only one model request remains in a Research Run
- **THEN** Folio SHALL prepare synthesis without advertising further exploration tools, and any unmet evidence requirement SHALL remain unresolved
