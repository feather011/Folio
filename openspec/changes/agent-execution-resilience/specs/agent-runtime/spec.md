## MODIFIED Requirements

### Requirement: Execute Runs in the FastAPI process without holding database transactions
The Run Manager SHALL own one in-process asynchronous execution task independently from client subscriptions. Short database transactions SHALL protect admission, lease/fence updates, tool authorization and terminal commits. Lease renewal SHALL use database time and SHALL NOT revive an expired fence. It SHALL enforce configured duration and usage limits, recognize expired orphaned Runs, and SHALL NOT resume an unverified execution checkpoint after process loss.

#### Scenario: Execute a model and tools
- **WHEN** an admitted Run enters execution
- **THEN** model and tool calls occur outside long-lived database transactions while periodic ownership checks retain the execution fence

#### Scenario: Cancel or time out a Run
- **WHEN** the owner explicitly cancels a Run or its duration limit expires before commit
- **THEN** Folio cancels the task, records the correct terminal outcome and appends no successful Turn

#### Scenario: Process loss leaves an orphan
- **WHEN** a process-owned Run stops renewing its lease after a crash
- **THEN** a later authorized status or admission operation recovers it only after expiry and fencing checks

#### Scenario: Client connection is lost
- **WHEN** an active subscriber disconnects before completion
- **THEN** Folio detaches the subscriber without cancelling the executor, and allows authorized re-subscription

#### Scenario: Client disconnects during Committing
- **WHEN** the stream disconnects after the Run enters Committing
- **THEN** Folio detaches the stream without cancelling or relabeling the database outcome

#### Scenario: An expired lease cannot be revived
- **WHEN** a heartbeat arrives after the stored lease has expired
- **THEN** the database-time update rejects it and the old execution cannot dispatch tools or commit

#### Scenario: An external call returns after execution ownership is lost
- **WHEN** an external call returns after its Run lease or fence is no longer current
- **THEN** Folio discards the result and rechecks ownership before effective output, another tool or commit

#### Scenario: Terminal state recovery covers every active phase
- **WHEN** a Run in Created, Preparing, Running, or Committing loses its owner
- **THEN** a database-time and fence-checked recovery path preserves already committed success or records a safe terminal outcome
