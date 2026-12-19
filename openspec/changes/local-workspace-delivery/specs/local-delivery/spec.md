# Spec Delta

## Purpose

Define repeatable installation and recovery for Folio on one personal workstation, retaining local authorization and explicit review.

## ADDED Requirements

### Requirement: Local startup and readiness
The Compose deployment SHALL expose only a loopback web endpoint and run migrations before API and worker service, without embedding credentials in images.

#### Scenario: First start
- **WHEN** the owner starts an empty project with valid local configuration
- **THEN** extensions and schema are ready, the API requires owner authorization for data, and a saved page can be indexed by the worker

#### Scenario: Provider omitted
- **WHEN** generation credentials are absent
- **THEN** knowledge operations remain usable without simulated model output

### Requirement: Non-destructive recovery
The delivery procedure MUST support stopping, restarting, backing up and restoring into an independent empty target while preserving the owner identity.

#### Scenario: Recovery drill
- **WHEN** the backup is restored under a separate project and services restart
- **THEN** the original remains intact and the restored page and revision can be read by its owner

#### Scenario: Nonempty target
- **WHEN** recovery is attempted against an initialized application database
- **THEN** the procedure refuses to overwrite it
