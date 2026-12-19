# agent-runtime Specification

## Purpose

Defines the Folio-owned execution lifecycle that connects frozen Session and Run inputs to Pydantic AI Core, authorized domain tools, streamed user feedback, and an atomic successful Turn commit.

## Requirements

### Requirement: Admit a Run from trusted and frozen Session state
Folio SHALL create a Run only for an authenticated owner and an active Session in the owner's Workspace. Before model execution it SHALL freeze the Session Goal/Instructions, selected mode, approved capability set, Run-scoped `@` selectors, resolved Page/Revision basis, search policy, history version, and a context-independent input fingerprint; client identity and capability implementations SHALL be ignored or rejected.

#### Scenario: Reject a foreign Session
- **WHEN** an authenticated owner submits a Run for a Session outside their Workspace
- **THEN** Folio returns a non-disclosing unavailable-resource response and creates no Run

#### Scenario: Freeze the supported mode and tools
- **WHEN** a Run is admitted with a supported explicit or recommended mode
- **THEN** its persisted non-sensitive basis records the selected mode and server-approved capabilities, and later Session changes affect only later Runs

#### Scenario: Reject unavailable mode or capability
- **WHEN** a requested mode or capability is not enabled by the server policy
- **THEN** Folio rejects admission without registering that tool or starting model execution

#### Scenario: Freeze Session instructions and source selection
- **WHEN** a Run is admitted with Session instructions and zero or more valid `@` selectors
- **THEN** the immutable basis contains those exact instructions, selectors, and resolved Page/Revision references without reading mutable Context configuration

### Requirement: Allow at most one active Run per Session
Folio SHALL enforce one active Run per Session through database-backed atomic admission, with a unique active-run constraint and a per-execution fence. Different Sessions MAY execute concurrently. A repeated submission identifier SHALL resolve to its existing authorized Run and MUST NOT create duplicate execution.

#### Scenario: Compete to start two Runs in one Session
- **WHEN** two requests concurrently attempt to start different Runs for the same Session
- **THEN** exactly one is admitted and the other receives an active-run conflict without queueing

#### Scenario: Run different Sessions concurrently
- **WHEN** owners start Runs in two distinct authorized Sessions
- **THEN** both may execute without a process-wide serialization lock

#### Scenario: Replay a submission identifier
- **WHEN** an authorized client retries a previously accepted submission identifier
- **THEN** Folio returns that Run's current or terminal status without starting another execution or disclosing it to a foreign owner

#### Scenario: An old cancel request arrives after a new Run starts
- **WHEN** a delayed cancellation request names a prior terminal Run while a later Run is active in the same Session
- **THEN** Folio leaves the later Run unchanged and returns the prior Run's authoritative status

### Requirement: Execute Runs in the FastAPI process without holding database transactions
The Run Manager SHALL own an in-process asynchronous execution task, while short database transactions protect admission, lease/fence updates, tool authorization boundaries, and terminal commits. Lease renewal SHALL use database time and SHALL NOT revive an already expired execution fence. It SHALL enforce configured duration and usage limits, recognize expired orphaned Runs, and SHALL NOT resume model or tool execution after process loss.

#### Scenario: Execute a model and tools
- **WHEN** an admitted Run enters execution
- **THEN** model requests and tool execution occur outside long-lived database transactions while periodic ownership checks retain the current execution fence

#### Scenario: Cancel or time out a Run
- **WHEN** the owner explicitly cancels a Run or its duration limit expires before commit
- **THEN** Folio cancels the in-process task, records a terminal cancelled/failed outcome, and appends no successful Turn

#### Scenario: Process loss leaves an orphan
- **WHEN** a process-owned Run stops renewing its lease after a crash
- **THEN** a later authorized status or admission operation marks it abandoned only after lease expiry and fencing checks, without resuming it or affecting a live process lease

#### Scenario: Client connection is lost
- **WHEN** the active streaming request is cancelled by a client disconnect before completion
- **THEN** the server treats it as Run cancellation, releases execution ownership safely, and commits no successful Turn

#### Scenario: Client disconnects during Committing
- **WHEN** the stream disconnects after the Run has atomically entered Committing
- **THEN** the server detaches the stream without cancelling or relabeling the database outcome

#### Scenario: An expired lease cannot be revived
- **WHEN** a heartbeat arrives after the stored lease has expired, even if no replacement process has claimed the Run
- **THEN** the conditional database-time update rejects the heartbeat and the old execution cannot dispatch further tools or commit

#### Scenario: An external call returns after execution ownership is lost
- **WHEN** a model, tokenizer, embedding, or other external call returns after the Run lease/fence is no longer current
- **THEN** Folio discards its result and rechecks ownership before emitting effective output, dispatching another tool, or committing

#### Scenario: Terminal state recovery covers every active phase
- **WHEN** a Run in Created, Preparing, Running, or Committing loses its owning process or reaches its deadline
- **THEN** a database-time and fence-checked recovery path either completes an already committed success or records a safe failed/cancelled terminal outcome without leaving the Session permanently blocked

### Requirement: Register only mode- and policy-approved Tool Gateway tools
The Gateway SHALL construct each Run's toolset from server-side mode policy and its frozen independent keyword/semantic search switches. Page reading and tree browsing SHALL remain independent baseline tools; disabled search tools SHALL NOT be registered. Every invocation SHALL use Folio application services that revalidate actor, Workspace, frozen scope, lifecycle and current authorization.

#### Scenario: Apply mode search defaults
- **WHEN** a Run uses Research, Editing, or Curator without an overriding search switch
- **THEN** Research and Curator register keyword and semantic search, while Editing registers keyword search only

#### Scenario: Disable one search capability
- **WHEN** a frozen Run policy disables keyword or semantic search
- **THEN** the corresponding tool is absent from the model's registered toolset while authorized page reading and tree browsing remain available

#### Scenario: Deny an out-of-scope read
- **WHEN** a model tool call requests a Page not in the Run's effective frozen scope
- **THEN** the Gateway returns a safe denial and no source body reaches the model

#### Scenario: Propose rather than directly mutate
- **WHEN** the model produces a knowledge change
- **THEN** the Gateway may stage only a validated Evidence candidate, one-Page Proposal candidate, or Curator plan candidate and cannot directly save, rename, move, delete, accept, or reject Knowledge

#### Scenario: Stage a Curator plan without applying it
- **WHEN** a Curator model proposes Knowledge organization operations
- **THEN** the Gateway may stage only validated curation-plan candidates bound to the Run's authorized frozen scope, and the model receives no direct Knowledge mutation tool

#### Scenario: Apply a staged Curator action only after confirmation
- **WHEN** a Curator plan action is confirmed by its authorized owner
- **THEN** Folio invokes the corresponding Knowledge application service outside the model toolset after revalidating permission and expected target state

#### Scenario: Reject direct or unapproved mutation
- **WHEN** a model attempts to save, rename, move, tag, link, delete, accept, or reject Knowledge outside a confirmed curation-plan action or existing Proposal contract
- **THEN** no write capability is registered and Knowledge remains unchanged

#### Scenario: A disabled search mode has no indirect path
- **WHEN** only keyword or only semantic search is enabled for a Run
- **THEN** its registered tool invokes only that retrieval mode and neither the disabled mode nor a mixed/fallback path runs implicitly

### Requirement: Preserve exact source versions across tools
Formal reads SHALL use the exact frozen Page/Revision reference through the Context/Knowledge service boundary. Retrieval SHALL remain current-index-only; if any requested frozen Revision differs from current authorized Retrieval input, the whole retrieval operation SHALL fail closed and SHALL NOT return a partial or substituted result.

#### Scenario: Read an unchanged frozen Page
- **WHEN** a tool reads a Page whose frozen Revision remains available and authorized
- **THEN** it returns that exact Revision with stable Folio source identity

#### Scenario: Retrieval index does not match the frozen Revision
- **WHEN** a search scope includes a frozen Page whose current indexed Revision differs
- **THEN** the tool returns an explicit stale/unavailable outcome with no candidates from old or newer Revisions

#### Scenario: Permission or lifecycle changes before a read
- **WHEN** a source is revoked, trashed, or permanently deleted before a tool read
- **THEN** the service returns a generic unavailable-source result with no restricted title, path, or body

### Requirement: Assemble model context with authorized history and a trusted dynamic budget
Context Engineering SHALL assemble instructions, authorized Focus, eligible complete history, current input, registered tool definitions, and bounded tool results under a trusted budget. Before each provider request it SHALL bound the complete outgoing request, including protocol overhead and output reserve; post-response limits alone are insufficient. It SHALL preserve complete Turn/tool groups and never silently truncate required content.

#### Scenario: Include complete Full Focus
- **WHEN** all required Full Focus content and the current request fit the trusted budget
- **THEN** every selected exact Revision is included in full before execution starts

#### Scenario: Reject an oversized required Focus
- **WHEN** complete Full Focus exceeds the trusted budget
- **THEN** the Run does not start with truncated Focus and returns an actionable scope/budget error

#### Scenario: Exclude an unauthorized historical source
- **WHEN** a prior message or model-history group refers to a source that is no longer authorized or available
- **THEN** that source-bound group is excluded from model replay while the separately retained business transcript remains readable under Session rules

#### Scenario: Tool output grows the next request
- **WHEN** a tool result is appended during execution and the next model request exceeds the remaining input budget
- **THEN** Folio stops safely before sending that request and does not silently truncate or summarize the result/history

#### Scenario: Tool schemas and protocol overhead exceed budget
- **WHEN** messages and tool results fit but registered JSON schemas, provider protocol overhead, or output reserve exceed the provider's trusted request budget
- **THEN** Folio rejects the model request before network dispatch and reports a safe budget-unavailable outcome

#### Scenario: The provider cannot count the complete request reliably
- **WHEN** neither a verified provider counter nor a compatible tokenizer plus validated serialization overhead can bound the complete outgoing request
- **THEN** Folio fails closed before sending the request instead of treating response-reported UsageLimits as a preflight guarantee

### Requirement: Keep temporary input and execution diagnostics out of durable storage
Run prompt text, transient editor content/selections/paste text, raw unauthorized or unclassified tool output, and derivatives that cannot be reliably classified SHALL remain in memory only. Durable Run diagnostics SHALL use allowlisted codes and bounded non-sensitive metadata; no prompt, tool arguments/results, or content hashes of transient text may be logged or persisted.

#### Scenario: Run contains a transient editor selection
- **WHEN** a user supplies transient editor text to an admitted Run
- **THEN** it is available only to that in-memory Run and is absent from Run rows, Turn history, proposal candidates, logs, and failure diagnostics unless independently eligible under existing persistence policy

#### Scenario: An output cannot be classified for retention
- **WHEN** a model or tool produces content whose source and retention eligibility cannot be reliably established
- **THEN** Folio omits the affected native-history group or rejects the candidate instead of persisting it

### Requirement: Track actual Run sources and retention eligibility
For each model-visible input and tool result, Folio SHALL maintain an in-memory source ledger that records verified formal source identities/locators, transient status, sensitivity, and retention eligibility. Evidence, Citation, and Proposal candidates SHALL reference ledger-backed identities; model-authored labels or citation numbers SHALL NOT establish provenance.

#### Scenario: Record a formal source entering model context
- **WHEN** a Page revision, Block/span, Focus source, authorized history group, or tool result enters a model request
- **THEN** the ledger records the server-verified Page/Revision and available Block/span locator without duplicating the durable source body

#### Scenario: Reject an unsupported evidence claim
- **WHEN** an Evidence or Proposal candidate references a source or excerpt absent from the Run ledger, or mismatched to its verified Revision/locator
- **THEN** Folio rejects the candidate and does not persist it with the successful Turn

#### Scenario: Render structured citations from verified identities
- **WHEN** a final answer contains citations
- **THEN** Folio resolves citation anchors to ledger-backed Evidence candidates and stable persisted Citation/Evidence IDs rather than parsing model-generated numeric Markdown labels

#### Scenario: A derived statement has ambiguous provenance
- **WHEN** Folio cannot reliably classify a derived statement's source or retention eligibility
- **THEN** it omits that statement from durable content or rejects the dependent candidate rather than treating it as safe by default

### Requirement: Reauthorize formal sources before each model request
Before each provider request and before final persistence, Folio SHALL revalidate the current authorization and lifecycle of every formal source required by the effective pending context. A revocation or unavailable source SHALL be removed only when complete safe context can be rebuilt; otherwise the Run SHALL terminate without committing a Turn.

#### Scenario: A source is revoked before the next request
- **WHEN** access to a formal source used in prior history or Focus is revoked between model/tool steps
- **THEN** Folio rebuilds the whole affected message/tool group without that source or terminates before sending another request

#### Scenario: A source is revoked during a provider call
- **WHEN** a provider call returns after a source in its request lost access
- **THEN** Folio discards the result for future model/tool use, rechecks the fence and authorization, and prevents final persistence of dependent content

#### Scenario: Final persistence finds a stale source
- **WHEN** a source required by the Run or its persisted candidates is no longer active and authorized at commit
- **THEN** the whole success transaction is rejected and no Turn, Evidence, Citation, Proposal, or successful Run state is committed

### Requirement: Commit successful Run results through one atomic owner
The Run Manager SHALL coordinate one caller-owned transaction that commits terminal Run success and delegates to Session's existing successful-Turn service for business messages, eligible native history, Evidence/Citations and Proposals. It SHALL include the Run fence and expected Session history version; any failure SHALL roll back all writes. Failed, cancelled, timed-out, or stale-fenced Runs SHALL NOT commit a Turn.

#### Scenario: Commit a successful Run
- **WHEN** execution completes and the Run still owns its fence and expected Session history version
- **THEN** Run success, Turn, eligible history, Evidence/Citations, Proposal candidates, and Session sequence/activity metadata become visible atomically

#### Scenario: A commit participant fails
- **WHEN** any Run, Session, Evidence, Proposal, or index-intent write fails
- **THEN** the transaction rolls back completely and the Run is recorded as failed in a separate safe terminal update where possible

#### Scenario: A stale execution tries to commit
- **WHEN** an expired or superseded execution submits a successful result
- **THEN** the fence check rejects it and no Turn or dependent domain record is committed

#### Scenario: The success response is lost
- **WHEN** an authorized retry presents the same Run and canonical persisted-result digest
- **THEN** Folio returns the original committed Turn and record identities without duplicating effects, after ownership validation

#### Scenario: Cancellation races with commit admission
- **WHEN** cancellation competes with the atomic Running-to-Committing transition
- **THEN** exactly one transition wins; if Committing wins, cancellation cannot interrupt or rewrite the atomic outcome

#### Scenario: Database success is followed by a response error
- **WHEN** the success transaction commits but the stream or HTTP response fails afterward
- **THEN** persisted Succeeded status and Turn remain authoritative, and retry/status reads return the committed result rather than changing it to Failed

### Requirement: Expose real Run status and stable streamed events
Folio SHALL expose authenticated Run start, cancellation, and status operations and stream ordered Folio NDJSON events using the existing version 1 envelope and frontend parser. Event payloads SHALL expose approved tool progress and safe summaries only; Pydantic AI event objects and raw restricted tool results SHALL remain server-side.

#### Scenario: Stream real model output and tools
- **WHEN** a real or deterministic-test Core run emits text and registered tool activity
- **THEN** the client receives ordered text/tool/terminal events correlated to the persisted Run ID through the existing protocol adapter

#### Scenario: Read Run status after completion
- **WHEN** the owner refreshes or reopens a Session after a Run ends
- **THEN** an authenticated status request reports the persisted terminal outcome and the successful business transcript is loaded from Session storage

#### Scenario: Reject another owner's Run status request
- **WHEN** a caller queries a Run belonging to another owner or Workspace
- **THEN** the API returns a non-disclosing unavailable-resource response

#### Scenario: Refresh while a Run is active
- **WHEN** the user reloads a Session while its Run is still active
- **THEN** the UI fetches the owner-scoped current/recent Run status and authoritative committed transcript without replaying or duplicating execution

#### Scenario: Keep provisional stream text out of durable history
- **WHEN** the UI receives text deltas before a successful database commit
- **THEN** it treats them as provisional in-memory content and does not persist them as Session history or client cache

#### Scenario: Publish terminal events from database state
- **WHEN** a Run reaches a terminal outcome or its stream/HTTP response fails
- **THEN** every terminal response is derived from the persisted Run state, and a committed success cannot be reported as failed

### Requirement: Keep Runtime scope bounded
Runtime V1 SHALL use Pydantic AI Core for the agent loop, model protocol, tool-call execution and streaming primitives while Folio owns Run policy and domain authorization. It SHALL NOT implement task queues, independent Agent workers, checkpoints/resume, automatic history summaries, branching, multi-agent orchestration, or Research-specific planning workflows.

#### Scenario: Process restart interrupts execution
- **WHEN** the application process stops while a Run is active
- **THEN** the Run is treated as abandoned after its lease expires and is not resumed from a checkpoint

#### Scenario: A request asks for a deferred capability
- **WHEN** a client requests checkpoint resume, branching, automatic summary, or Research planning
- **THEN** Folio reports that the operation is unavailable and does not mutate Session history

### Requirement: Enforce Workspace-wide or explicit Run-scoped internal retrieval
Internal retrieval SHALL search only active Pages authorized in the current Workspace when a Run has no `@` selectors. When selectors are present, every retrieval and formal read SHALL be restricted to their resolved Page set and SHALL NOT fall back to the whole Workspace.

#### Scenario: Search the default Workspace range
- **WHEN** a registered search tool executes in a Run without explicit selectors
- **THEN** the service searches only the Pages resolved from the authenticated Workspace at Run admission and applies current authorization/lifecycle checks

#### Scenario: Keep an explicit selection narrow
- **WHEN** a registered search tool executes in a Run with explicit Page or Folder selectors
- **THEN** the service applies the frozen resolved Page allowlist and returns no candidate outside it

#### Scenario: Refuse a stale frozen Revision candidate
- **WHEN** current-only Retrieval returns a candidate whose Revision differs from the Run's frozen Revision for that Page
- **THEN** the candidate is rejected or the retrieval operation fails closed according to the existing consistency contract, without substituting another Revision

### Requirement: Revalidate Run source access without widening its frozen range
Formal source reads SHALL recheck current owner, Workspace, Page lifecycle, and source authorization. A frozen Run basis SHALL NOT preserve access after revocation, and an unavailable source SHALL NOT cause the search range to widen.

#### Scenario: Revoke a mentioned source during a Run
- **WHEN** a Page in the frozen `@` source set is trashed, deleted, or becomes unauthorized before a tool read
- **THEN** the service withholds its body and does not search or read outside the frozen set

#### Scenario: Default Workspace changes during a Run
- **WHEN** Workspace Knowledge changes after the Run was admitted without selectors
- **THEN** the Run does not silently add or remove Pages from its frozen membership, while each access still rechecks current authorization and lifecycle and fails closed if the source has changed or become unavailable

### Requirement: Gate public research tools for Editing Runs
Editing web research SHALL be enabled by default with a per-Run opt-out frozen at admission. A disabled Run SHALL omit both public tools and any provider fallback. Enabled queries SHALL follow RSA-02 data minimization; this reduces exposure but is not an absolute leak-prevention guarantee. Web operations SHALL retain existing SSRF, SourceLedger, budget, cancellation, and source-revalidation checks.

#### Scenario: Register public tools by default
- **WHEN** an Editing Run is admitted without changing the default web setting
- **THEN** the Gateway may register the existing `web_search` and `web_read` capabilities and record their actual outputs in the Run SourceLedger

#### Scenario: Disable public tools for one Run
- **WHEN** the user disables web research before an Editing Run is admitted
- **THEN** the Gateway omits both public capabilities and the Run cannot contact a provider indirectly

#### Scenario: Do not send internal note content to search providers
- **WHEN** the Run submits a public search query
- **THEN** the query is derived from the user's research need with internal source excerpts, credentials, and sensitive configuration excluded

#### Scenario: Revalidate sources after public research
- **WHEN** an external read completes or an Editing result is prepared for persistence
- **THEN** Folio applies the existing Run fence, budget, cancellation, SourceLedger, and final source-validation rules before another model request or commit
