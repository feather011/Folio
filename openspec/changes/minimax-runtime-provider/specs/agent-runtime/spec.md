## ADDED Requirements

### Requirement: Budgeted MiniMax provider

Folio SHALL enable MiniMax-M2.7 only through an explicitly configured official endpoint with a verified complete-request token counter, bounded output and existing authorization checks.

#### Scenario: Complete request contains tools

- **WHEN** a MiniMax request includes instructions, history and tool schemas
- **THEN** the provider token endpoint counts the complete request and Folio adds a conservative margin before dispatch

#### Scenario: Counter or usage is unavailable

- **WHEN** the provider counter fails, reported usage is missing or exceeds its safe estimate
- **THEN** the affected Run fails closed and cannot commit a successful Turn

#### Scenario: Unapproved endpoint or model

- **WHEN** a different endpoint or model is supplied without an explicitly validated adapter
- **THEN** Folio does not enable the MiniMax Runtime

#### Scenario: Source revoked during external call

- **WHEN** a model-visible source becomes unavailable during the model call
- **THEN** existing authorization revalidation prevents a successful Turn from committing
