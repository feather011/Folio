# Spec Delta

## MODIFIED Requirements

### Requirement: Freeze source membership and formal Revisions in immutable snapshots

Snapshots SHALL freeze config identity, Goal, Instructions, Focus, Scope, search policies and unique Page/Revision references without copying formal bodies. Config edits SHALL NOT mutate published Snapshots; only explicit Refresh publishes changes. Runs SHALL use complete Snapshot configuration without mutable-row fallback. Legacy Snapshots without provable Goal/Instructions SHALL remain unchanged and require Refresh before new Runtime use.

#### Scenario: Snapshot an entire Workspace without copying Page bodies
- **WHEN** the configured Scope is the whole Workspace
- **THEN** the snapshot records one unique Page/Revision reference per active Page and stores no duplicate formal body content

#### Scenario: Reuse an identical snapshot manifest
- **WHEN** a refresh resolves to the same complete Context configuration and Page/Revision membership as an existing snapshot
- **THEN** Folio may reuse the immutable manifest by its stable fingerprint instead of storing duplicate Page/Revision mappings

#### Scenario: Keep an existing run frozen after refresh
- **WHEN** the owner refreshes the Context while a run is using an older snapshot
- **THEN** the existing run continues to reference its original immutable snapshot and only later runs use the new snapshot

#### Scenario: Goal or Instructions change without Refresh
- **WHEN** the owner changes Goal or Instructions after a Snapshot is published but does not Refresh
- **THEN** the existing Snapshot retains its original values, freshness is stale, and a Run uses only the published Snapshot values

#### Scenario: Explicit Refresh publishes edited configuration
- **WHEN** the owner reviews and confirms Refresh after changing Goal or Instructions
- **THEN** a new immutable Snapshot contains the new values and complete resolved manifest while the prior Snapshot keeps its original identity and values

#### Scenario: Legacy Snapshot lacks frozen configuration
- **WHEN** a historical Snapshot has no provable Goal or Instructions values
- **THEN** Folio preserves the Snapshot unchanged, marks it stale with an actionable missing-configuration issue, and refuses Run preparation until explicit Refresh publishes a complete Snapshot

#### Scenario: Configuration edit races with Refresh
- **WHEN** Context configuration changes concurrently with Snapshot Refresh
- **THEN** the Workspace/Context consistency transaction publishes one complete configuration version or rejects/repreviews Refresh, never a mixed Goal, Instructions, policy, or source manifest

### Requirement: Handle full Focus injection without silent truncation

Folio SHALL support full-content and on-demand formal Focus. Full injection SHALL batch-read exact Revisions under one authorized consistency boundary and include all complete sources within a trusted full-request budget or fail before execution. On-demand reads SHALL use the authorized Gateway and frozen Revision. Required Focus SHALL NOT be truncated or summarized.

#### Scenario: Include a Focus source in full

- **WHEN** all configured full-content Focus sources fit the available Run budget
- **THEN** the Agent receives each complete frozen Revision or transient source text with source identity

#### Scenario: Full-content Focus exceeds the budget

- **WHEN** complete Focus content exceeds the available model input budget
- **THEN** the Run is not started with truncated content and Folio identifies the oversized source set for user adjustment or on-demand reading

#### Scenario: Read a Focus source on demand

- **WHEN** a formal Focus source uses on-demand mode and an authorized registered read tool requests it
- **THEN** the Gateway returns only the exact frozen Revision after rechecking scope, current authorization, Page lifecycle and Run fence

#### Scenario: Refuse full injection without a reliable budget

- **WHEN** the selected runtime has no trusted model input limit or compatible token estimator
- **THEN** Folio does not start a full-content Run and returns an actionable budget-unavailable error without approximating exact token count from bytes or characters

#### Scenario: Include tool schemas and output reserve in budget

- **WHEN** Focus and message bodies fit but complete tool schemas, provider framing, or reserved output make the full model request exceed the trusted budget
- **THEN** Folio rejects the request before provider dispatch rather than treating body-only estimation as sufficient

#### Scenario: Read all full-content sources atomically

- **WHEN** multiple full-content Page sources are assembled and one source is no longer active, authorized, or retained
- **THEN** the batch returns no Page bodies and reports a generic unavailable-source result rather than partially injecting the remaining sources
