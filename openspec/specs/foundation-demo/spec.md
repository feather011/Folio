# Foundation Demo Specification

## Purpose

Provide a repeatable local reference for the Folio editor, database persistence, and Agent streaming integrations. The demo records which behavior was verified locally and which integrations require hosted services.

## Requirements

### Requirement: Sample note editing and persistence

The local workspace SHALL load the sample note in BlockNote and persist its native JSON blocks on explicit save.

#### Scenario: Render and restore a custom block

- **WHEN** the workspace loads the saved note with a Folio callout block
- **THEN** BlockNote renders the callout with its persisted content

#### Scenario: Read back a saved edit

- **WHEN** the user edits the sample note, saves, and reloads the workspace
- **THEN** the workspace displays the saved content returned by the database

#### Scenario: Reject a stale save

- **WHEN** a save uses an earlier note version
- **THEN** the API returns a conflict and preserves the latest stored version

#### Scenario: Convert supported Markdown content

- **WHEN** the user exports the sample note or imports Markdown with a heading and bold text
- **THEN** the workspace returns a Markdown representation or renders the imported heading and bold text in BlockNote respectively

### Requirement: FastAPI health check and database validation

The demo SHALL expose a health endpoint and use the same Alembic migration and SQLAlchemy service to verify write and read operations against local SQLite and PostgreSQL.

#### Scenario: Verify the backend on a fresh database

- **WHEN** the app starts against a migrated local database and the client checks its health and saves an edit
- **THEN** the API reports the active mode and database dialect, and a subsequent read returns the committed version

### Requirement: Local agent stream

The workspace SHALL render streamed SDK text and the result of the single read-only sample note tool.

#### Scenario: Run without provider credentials

- **WHEN** the user sends a prompt in scripted mode
- **THEN** the real SDK runs the note tool against persisted content and assistant-ui displays the tool and response with a visible Mock mode label

#### Scenario: Receive incremental events over HTTP

- **WHEN** a client requests a scripted Agent run through the frontend's API proxy
- **THEN** the client receives a tool event before the stream ends, followed by text updates and a terminal event

### Requirement: Validation evidence

The integration report SHALL identify dependencies, compatibility, and observed, mocked, and unverified integration paths. The Supabase integration decision SHALL cover connection and migrations, JWT verification, private Storage and RLS.

#### Scenario: No hosted service credential is provided

- **WHEN** verifying the workspace in a credential-free environment
- **THEN** the report records the hosted provider paths as unverified and describes how to validate them separately
