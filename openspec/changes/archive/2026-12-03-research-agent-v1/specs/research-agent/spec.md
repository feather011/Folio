# Spec Delta

## Purpose

Defines Folio-only research behavior that uses the authorized Knowledge Base to iteratively gather and assess evidence, produce cited results, and preserve existing Run and Proposal governance.

## ADDED Requirements

### Requirement: Research only the authorized Folio Knowledge Base
Research runs SHALL use only the current Run's frozen Context and Session source basis through server-authorized Folio tools. Research SHALL NOT access the public internet or use model output to establish source identity or authorization.

#### Scenario: Research stays inside the frozen Folio scope
- **WHEN** Research searches or reads sources for a Run
- **THEN** each operation uses only the Run's frozen, currently authorized source basis and Folio Knowledge services

#### Scenario: Internet research is unavailable
- **WHEN** a Research request asks for information outside the user's Folio Knowledge Base
- **THEN** Folio reports that this Research Agent has no external-web source and does not perform a network search

### Requirement: Select plan review according to confirmed priority
Folio SHALL follow the confirmed priority: explicit plan request, explicit direct request, obvious simple request, obvious complex request, then one bounded classifier for ambiguity. Classifier failure SHALL offer a safe user choice without retry. Plans SHALL expose goals, dimensions, and deliverables, never private reasoning.

#### Scenario: Simple grounded question proceeds directly
- **WHEN** the request is classified as a simple, single-focus question
- **THEN** Research begins without requiring plan confirmation

#### Scenario: Complex request offers a plan
- **WHEN** the request is classified as complex research
- **THEN** Folio presents a structured plan for review before the research Run starts

#### Scenario: Explicit plan request has priority
- **WHEN** the user explicitly asks to see or prepare a plan
- **THEN** Folio prepares a plan preview regardless of heuristic simplicity

#### Scenario: Explicit direct request has priority after explicit plan intent
- **WHEN** the user explicitly requests a direct answer and has not requested a plan
- **THEN** Folio starts without plan review

#### Scenario: Ambiguous request uses one bounded classifier
- **WHEN** neither user intent nor obvious request shape determines the path
- **THEN** Folio makes exactly one bounded structured classification request and follows its valid simple/complex result

#### Scenario: Classifier failure uses a safe choice
- **WHEN** the ambiguous-request classifier fails, times out, or returns invalid structure
- **THEN** Folio does not retry or create a Run and offers the user a direct-run or prepare-plan choice

#### Scenario: User edits or confirms a plan
- **WHEN** the user edits the proposed goal, dimensions, or deliverable and confirms it
- **THEN** the confirmed plan becomes the frozen plan input for the subsequent Run

#### Scenario: User skips the plan display
- **WHEN** the user chooses to skip plan review
- **THEN** Folio continues internal research analysis using the generated plan without presenting a confirmation gate

#### Scenario: Review does not hold an active Run
- **WHEN** a plan is awaiting user confirmation or expires
- **THEN** no active Run lease is held indefinitely, and an expired or invalid plan must be regenerated before it can start a Run

#### Scenario: Plan preview expires after ten minutes
- **WHEN** ten minutes of server time pass after preview creation
- **THEN** confirm, edit, and skip cannot admit a Run using that preview and the user is asked to prepare it again

#### Scenario: Preparation is bounded and creates no Run
- **WHEN** plan classification or preparation is in progress
- **THEN** it is bounded by configured request, token, concurrency, and time limits, enforces existing authorization/full-request budget/source safety, and creates no Run, lease, Session message, or durable research task

### Requirement: Bind a plan to its frozen run basis
A reviewed plan SHALL bind owner, Workspace, Session, original request, mode, Context Snapshot identity, Session basis versions, effective SearchPolicy, plan version/content, and server-time expiry. Actions validate all bindings and authorization. Confirmation is idempotent; admission atomically revalidates the basis, expiry, authorization, and active-Run constraint. A failed admission does not consume a still-valid plan.

#### Scenario: Context or Session basis changes during plan review
- **WHEN** the Context Snapshot, Session source overrides, mode, or effective search policy changes before Run admission
- **THEN** Folio refuses the stale plan and asks the user to prepare or review a plan against the new basis

#### Scenario: Plan review expires
- **WHEN** the bounded plan-review lifetime expires before Run admission
- **THEN** Folio does not start the Run from the expired plan and offers to regenerate it

#### Scenario: Reject plan tampering, cross-owner reuse, or another request
- **WHEN** a plan handle is altered, used by another owner/Session, or submitted with a different original request
- **THEN** Folio rejects the action without disclosing plan contents or creating a Run

#### Scenario: Repeated confirmation does not create duplicate Runs
- **WHEN** the same valid preview confirmation is retried after a lost response
- **THEN** Folio returns the existing admitted Run outcome and does not admit a duplicate

#### Scenario: Failed admission preserves a valid preview
- **WHEN** admission fails for a transient constraint while the plan remains valid
- **THEN** the preview remains usable until expiry or basis invalidation

### Requirement: Maintain a validated Run-scoped ResearchState
Each Run SHALL keep a bounded in-memory ResearchState for its goal, dimensions, coverage, verified sources, operations, gaps, conflicts, resources, stage, and stop cause. Folio validates state and actual authorized operations; state controls next tools and final output. It is not a durable research task, and source count alone does not prove sufficiency.

#### Scenario: Add a discovered research dimension
- **WHEN** a model identifies a relevant dimension not present in the confirmed plan
- **THEN** Folio validates and records it in the current Run state and may pursue it within the Run's remaining bounds

#### Scenario: Reject malformed state updates
- **WHEN** a model proposes an invalid dimension, source identity, status transition, or duplicate search step
- **THEN** Folio rejects the state update and does not treat it as verified research progress

#### Scenario: State affects available next operations
- **WHEN** a required dimension remains unresolved or is assessed complete
- **THEN** the next permitted research operations and final report reflect that state, and Folio does not emit progress for an operation that did not occur

#### Scenario: Concurrent tool calls obey the actual research stage
- **WHEN** a model response requests multiple tools and an earlier operation changes the stage to synthesis or stopped
- **THEN** every remaining tool body rechecks the state before execution and no exploration is dispatched after the stopping boundary

#### Scenario: Do not mark an unsearched required dimension complete
- **WHEN** a required plan dimension has no actual search/read evidence assessment
- **THEN** Folio does not treat the ResearchState as complete for that dimension

#### Scenario: Bound a discovered dimension
- **WHEN** a model proposes a new dimension outside the original goal, frozen scope, or remaining budget
- **THEN** Folio rejects or records it as out of scope without searching it

### Requirement: Iterate retrieval according to evidence gaps
Research SHALL begin with relevant retrieval, evaluate coverage and source quality for each dimension, and request additional targeted searches only for unresolved gaps. LLM assessments SHALL be presented as analysis, not objective fact verification.

#### Scenario: Search a specific unresolved gap
- **WHEN** an assessed research dimension lacks relevant or sufficiently varied evidence
- **THEN** Research derives a bounded search objective for that gap and uses only enabled search tools

#### Scenario: Stop unnecessary retrieval when evidence is sufficient
- **WHEN** the validated ResearchState records adequate coverage for the active dimensions and no material unresolved gap
- **THEN** Research proceeds to synthesis without another search round

#### Scenario: Preserve conflicting viewpoints
- **WHEN** authorized sources make materially conflicting claims
- **THEN** Research records the conflict and carries each supporting source into synthesis without unsupported arbitration

### Requirement: Respect explicit independent search capabilities
Research SHALL use keyword and semantic retrieval only when each capability is enabled for the frozen Run. Disabled search capabilities SHALL NOT be invoked directly, indirectly, or through a fallback; independent authorized tree browsing and exact Page reading retain their existing behavior.

#### Scenario: One search capability is disabled
- **WHEN** a Run has keyword or semantic retrieval disabled
- **THEN** Research does not call that method and uses only other enabled methods and independent read tools

#### Scenario: Retrieval is degraded or stale
- **WHEN** RET-01 returns authorized literal-degradation candidates
- **THEN** Research uses only those valid candidates through enabled capabilities without expanding scope or substituting another Revision

#### Scenario: Frozen version mismatch rejects the whole retrieval request
- **WHEN** the Gateway detects a frozen/current Revision mismatch for a retrieval request
- **THEN** it returns no candidate from that request, including no partially filtered mixed-version result, and Research cannot use a newer Revision as a substitute

### Requirement: Validate evidence and citations against trusted runtime records
Every source assessment and report Citation SHALL resolve to a verified identity in the active Run Source Ledger and existing Evidence/Citation contract. Model-authored labels, unsupported source IDs, or claims of evidence sufficiency SHALL NOT create source identity.

#### Scenario: Render a report Citation
- **WHEN** the final output cites one or more sources
- **THEN** Folio resolves each citation anchor to Ledger-backed Evidence and emits stable Citation identities for the successful Turn

#### Scenario: Reject a fabricated reference
- **WHEN** the final output names a source absent from the Run Source Ledger or with an unavailable frozen Revision
- **THEN** Folio rejects or removes the unsupported Citation and does not persist it as Evidence

### Requirement: Stop research with an explicit outcome
Research SHALL separate exploration from synthesis and reserve capacity for one complete final synthesis request. Before exploration, Folio preflights the full request, provider limits, and remaining time; once synthesis begins, no more search is allowed. Soft research stops may yield complete or partial reports if synthesis fits. Runtime hard failures, provider errors, authorization loss, fence loss, and cancellation remain failures, never successful partial reports.

#### Scenario: Complete with sufficient evidence
- **WHEN** the evidence assessment meets the approved completion rule for the requested scope
- **THEN** Research completes and produces a concise result with its citations

#### Scenario: Complete partially when evidence is unavailable
- **WHEN** authorized searches find no additional useful source, authorized scope is exhausted, or the bounded Research exploration allowance ends while the reserved synthesis request still fits
- **THEN** Research may produce a partial result that names unresolved gaps and the stop reason

#### Scenario: Do not disguise a Runtime failure as a partial report
- **WHEN** full-request preflight or a hard budget fails, a provider exception occurs, authorization is revoked, the Run fence is lost, or the user cancels
- **THEN** Runtime applies its failure or cancellation semantics and does not report a successful partial research result

#### Scenario: Stop exploration when synthesis reserve would be consumed
- **WHEN** another exploration request would leave insufficient trusted capacity for a complete synthesis request
- **THEN** Folio does not dispatch that exploration request and proceeds to synthesis if the reserved request is still valid

#### Scenario: Reserve complete synthesis input and output
- **WHEN** Folio decides whether another exploration request may be dispatched
- **THEN** it checks remaining provider requests, complete instructions/Focus/history/current input/tool schemas/Tool Calls/full results, output reserve, protocol overhead and time, and fails before dispatch if reliable capacity cannot be established

#### Scenario: No search after synthesis begins
- **WHEN** the final synthesis stage has begun
- **THEN** no additional retrieval tool call is dispatched

### Requirement: Separate source facts, inference, uncertainty, and gaps
Research briefs SHALL distinguish source-supported findings from model synthesis and uncertainty, present conflicting supported viewpoints with their Citations, and identify uncovered dimensions without asserting unsupported facts.

#### Scenario: Present supported findings and inference
- **WHEN** Research synthesizes multiple verified sources
- **THEN** the result distinguishes cited source-supported statements from cross-source inference and indicates material uncertainty

#### Scenario: Report insufficient evidence
- **WHEN** a requested dimension lacks adequate authorized evidence
- **THEN** the result states what remains unanswered instead of filling the gap with an uncited claim

### Requirement: Save research results only through a separate Editing Run
Research results SHALL remain in Session by default. Saving requires explicit user action, an authorized existing Page, and a separate Editing Run. That Run revalidates report provenance and target/base Revision before a full-body Proposal. Unsafe provenance is rejected. Research cannot register Proposal tools, elevate privileges, persist Proposals, create Pages, or write/accept Knowledge changes.

#### Scenario: Keep an unrequested brief in the Session
- **WHEN** a Research Run succeeds and the user has not requested a Knowledge change
- **THEN** the result is stored only through the existing compliant Session Turn path

#### Scenario: Save a report through a separate Editing Run
- **WHEN** a successful Research report is in Session, the user explicitly requests saving and selects an authorized existing Page
- **THEN** Folio starts a separate Editing Run, revalidates all report source provenance and the target/base Revision, and only that Editing Run may persist a complete one-Page Proposal for user review without changing the Page

#### Scenario: Do not persist a Proposal outside a successful Run
- **WHEN** the user invokes save without a separately admitted successful Editing Run that produces an eligible candidate
- **THEN** Folio does not persist a Proposal or change Knowledge

#### Scenario: Research mode cannot create a Proposal
- **WHEN** a Research Run attempts to call or invoke a Proposal capability
- **THEN** no Proposal tool is registered and no Proposal is persisted

#### Scenario: Refuse a report whose provenance cannot be reconstructed safely
- **WHEN** the separate Editing Run cannot re-read and reauthorize every required formal source for the report
- **THEN** Proposal preparation is rejected and the report remains only in Session

#### Scenario: Citation list does not establish full report provenance
- **WHEN** a report has displayed Citations and additional formal source dependencies
- **THEN** the Editing Run revalidates all necessary formal dependencies, not only the displayed Citations, under its own normal Context and permissions

#### Scenario: No existing Page is selected
- **WHEN** the user asks to save research but no eligible existing target Page is selected
- **THEN** Folio keeps the result in Session and does not create a Page or bypass Proposal governance

### Requirement: Show truthful Research progress in the Session interface
The Session interface SHALL present plan review, validated research stages, retrieved/read activity, conflicts, gaps, and final Citations from actual Run events. It SHALL NOT fabricate percentages, evidence coverage, or private reasoning.

#### Scenario: Show actual retrieval progress
- **WHEN** the Run performs an authorized search or exact Page read
- **THEN** the interface displays a safe event derived from that actual operation and its persisted/verified status

#### Scenario: Hide unverified progress after failure or cancellation
- **WHEN** a Run fails, is cancelled, or loses source authorization before commit
- **THEN** the interface marks the Run terminal outcome and does not present provisional output as a committed research report
