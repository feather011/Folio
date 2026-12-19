# agent-foundation Specification

## Purpose

Defines Folio-owned runtime contracts that let later Agent capabilities execute with trusted identity, explicit Context scope, safe framework extensions, and a stable client event stream.

## Requirements

### Requirement: Build each product Agent run from trusted application context
Folio SHALL construct each product Agent run from an authenticated actor and a server-validated Workspace and Context scope. Model output and tool arguments SHALL NOT establish identity, ownership, or authorization. The isolated local sample demo is not a product Agent run and SHALL remain limited to its sample-note fixture.

#### Scenario: A tool requests an unselected Page
- **WHEN** a model-generated tool call requests a Page outside the run's explicit Context selection
- **THEN** Folio denies the request through its application service and returns no Page content to the run

#### Scenario: A caller supplies another actor's identity
- **WHEN** a client attempts to set or override the actor identity in an Agent request
- **THEN** Folio ignores client identity fields and uses only the authenticated request principal

#### Scenario: The local demo requests a note
- **WHEN** the local sample demo runs without Workspace authentication
- **THEN** its only knowledge input is the built-in sample-note fixture and it cannot read general Workspace data

### Requirement: Freeze Context inputs for one run

At run creation, Folio SHALL freeze the current published Context snapshot, including its formal Page-to-Revision mappings and selected transient inputs. A newer saved Page Revision or changed Context selection MUST NOT enter a run until the owner explicitly refreshes the Context and starts a later run. Access to every referenced input MUST still be authorized when it is read.

#### Scenario: Context membership changes during a run

- **WHEN** the user adds or removes a source after an Agent run has started
- **THEN** the existing run retains its frozen source selection and the changed selection is used only by a later run after explicit refresh

#### Scenario: A frozen source loses authorization

- **WHEN** the user loses access to a frozen source before a tool reads it
- **THEN** the application service denies that read and withholds the source content

#### Scenario: A frozen Page is permanently deleted

- **WHEN** a Page captured by a run snapshot is permanently deleted before a direct source read
- **THEN** the read fails with a generic unavailable-source outcome, returns no body, and does not alter the immutable run snapshot or block Knowledge deletion

#### Scenario: A Page is edited after the run snapshot

- **WHEN** a Page's current Revision changes after the Context snapshot was published
- **THEN** a run created before explicit Context refresh may read only the exact frozen Revision while the Page remains active and authorized, while a current-only Retrieval tool refuses the mismatch instead of silently returning the newer Revision

#### Scenario: Start a later run without refreshing stale Context

- **WHEN** a Page changes after the published Context snapshot and the owner starts a run without refreshing
- **THEN** the run reuses the published snapshot and exposes its stale state; it does not capture or substitute the latest Page Revision

#### Scenario: Refresh before a later run

- **WHEN** the owner explicitly refreshes a stale Context and then starts a later run
- **THEN** that run freezes the newly published Context snapshot and its currently authorized saved Revisions

### Requirement: Prevent mixed-revision Retrieval in a frozen run
The Tool Gateway SHALL use RET-01 Retrieval only when each requested Page's frozen Revision equals the current authorized Revision served by Retrieval. It MUST NOT request historical vector indexes or substitute a newer Revision; a mismatch or unavailable Page fails closed and requires an explicit Context refresh/new run.

#### Scenario: The current index is newer than the frozen Context
- **WHEN** a frozen run requests Retrieval for a Page whose current effective Revision is newer than the Revision captured by the run
- **THEN** the Gateway returns a version-stale outcome without returning candidates from either Revision

#### Scenario: A frozen Page is trashed or deleted
- **WHEN** a frozen run requests Retrieval for a Page that has entered the trash or was permanently deleted
- **THEN** the Gateway returns no candidate or source content for that Page

#### Scenario: A source changes during Retrieval
- **WHEN** current Revision or authorization changes during a Retrieval call
- **THEN** the Gateway exposes no candidate whose Revision differs from the frozen run snapshot and requires a fresh run when the frozen version is no longer available through the permitted read path

### Requirement: Keep framework execution behind Folio-owned boundaries
Folio SHALL use Pydantic AI execution and allowlisted Harness capabilities through an adapter that receives Folio-defined run dependencies. Typed `RunContext` and restricted dependencies are not a sandbox. Framework components SHALL NOT own Folio identity, source authorization, Context state, proposal decisions, or direct Knowledge Base writes; Folio business services MUST authorize each sensitive operation.

#### Scenario: A capability attempts direct knowledge mutation
- **WHEN** a framework capability is enabled for an Agent run
- **THEN** it has no direct database write authority and can affect formal knowledge only through an authorized Folio application service and the approved proposal flow

#### Scenario: A capability is not enabled for a run
- **WHEN** a run is created without a particular Harness capability
- **THEN** tools and behavior supplied only by that capability are unavailable in that run

#### Scenario: A client requests an unapproved capability
- **WHEN** a client or model requests a capability identifier outside the server-side allowlist for the selected mode
- **THEN** Folio rejects the capability request and does not attach or execute it

#### Scenario: A typed dependency carries an unauthorized request
- **WHEN** a capability uses a Folio service port with an out-of-scope resource identifier
- **THEN** the business service rechecks authorization and denies access regardless of the dependency's Python type

### Requirement: Expose a stable Folio run event stream
Folio SHALL translate framework output, tool lifecycle, completion, cancellation, and failures into a versioned application event contract. Framework-specific event objects and unauthorized tool data MUST NOT be returned directly to clients.

#### Scenario: A run streams text and tool activity
- **WHEN** the framework emits text and an authorized tool call/result during a run
- **THEN** the client receives ordered Folio events correlated to that run and tool call without needing framework-specific event parsing

#### Scenario: A run fails or is cancelled
- **WHEN** execution fails or the client cancels the stream
- **THEN** Folio emits or records a terminal failure/cancellation state and does not report the run as successfully completed

### Requirement: Recommend an Agent mode while preserving user choice
Folio SHALL automatically recommend an Agent mode from the request and available capabilities, and SHALL allow the user to choose another supported mode for that run. A recommendation MUST NOT silently replace an explicit user choice.

#### Scenario: The user accepts the recommended mode
- **WHEN** a run is created without an explicit mode choice
- **THEN** Folio selects the recommended supported mode and records the selected mode for the run

#### Scenario: The user switches modes
- **WHEN** the user explicitly selects another supported mode before starting the run
- **THEN** Folio executes that mode or returns a clear availability error without silently reverting to the recommendation

### Requirement: Preserve the approved Agent capability sequence
Folio SHALL add Agent domain capabilities through the approved staged sequence without making later-domain functionality a prerequisite of the Foundation runtime.

#### Scenario: A later domain module extends the runtime
- **WHEN** a later Agent capability is introduced
- **THEN** it integrates through the Folio-owned contracts and does not require Framework types or direct persistence access to escape through unrelated domain modules

### Requirement: Report Foundation test evidence within its actual boundary
Foundation acceptance SHALL distinguish real framework/runtime behavior, contract tests using domain-service test doubles, and later domain acceptance. A test double MUST NOT be reported as proof that Context, Session, Evidence, Proposal, or Retrieval business behavior is implemented.

#### Scenario: The Core adapter runs with a deterministic test model
- **WHEN** Foundation tests exercise the pinned Core adapter and an approved test capability with a deterministic model
- **THEN** the report identifies this as real framework execution without claiming a live-provider or complete domain integration

#### Scenario: A downstream service is replaced by a test double
- **WHEN** an adapter contract test uses a fake Context, Evidence, or Proposal service
- **THEN** the report labels it as a contract test and leaves the corresponding real domain acceptance unverified
