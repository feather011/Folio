## REMOVED Requirements

### Requirement: Select plan review according to confirmed priority
**Reason**: 用户已确认普通研究默认直接运行，不再按请求复杂度进行额外分类。

**Migration**: 使用下列普通与深度研究选择要求；深度计划继续保留依据冻结、有效期和确认保护。

## ADDED Requirements

### Requirement: Select ordinary or deep research
Research SHALL default to ordinary research without a model classification request. The user MAY explicitly choose deep research, or confirm a model suggestion to upgrade in a new Run. Deep research SHALL present a plan for user review before execution.

#### Scenario: Ordinary question starts directly
- **WHEN** a user sends a Research request without selecting deep research
- **THEN** the Run starts without an additional plan classifier or mandatory plan confirmation
- **AND** the model may search, read and follow up within the frozen scope and budget

#### Scenario: Explicit deep research
- **WHEN** a user selects deep research
- **THEN** Folio prepares a bounded plan preview, permits review and modification, and freezes the confirmed plan in the subsequent Run

#### Scenario: Suggested upgrade requires confirmation
- **WHEN** the Agent suggests deeper research during an ordinary Run
- **THEN** no new Run or broader authorization is created until the user confirms the new scope and budget

#### Scenario: Review does not hold an active Run
- **WHEN** a plan is awaiting user confirmation or expires
- **THEN** no active Run lease is held and an expired or invalid plan cannot start a Run

### Requirement: Research citations use selected Run identities
Folio SHALL derive citation anchors and durable identities from inline Run-scoped source markers selected by the model, validate evidence and current authorization, and require exact verified external excerpts.

#### Scenario: Unknown or unavailable source
- **WHEN** a marker refers to an unknown, undelivered, unauthorized or stale source
- **THEN** Folio rejects the answer and does not guess a replacement or create evidence

#### Scenario: Internal and public references
- **WHEN** a report selects eligible internal and public sources
- **THEN** the server calculates citation offsets and checks the exact public excerpt before atomic Turn commit


## MODIFIED Requirements

### Requirement: Maintain a validated Run-scoped ResearchState
Each deep Research Run SHALL keep a bounded in-memory ResearchState for its goal, dimensions, coverage, verified sources, operations, gaps, conflicts, resources, stage, and stop cause. Folio validates state and actual authorized operations; state controls next tools and final output. It is not a durable research task, and source count alone does not prove sufficiency.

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
Deep Research SHALL begin with relevant retrieval, evaluate coverage and source quality for each dimension, and request additional targeted searches only for unresolved gaps. LLM assessments SHALL be presented as analysis, not objective fact verification.

#### Scenario: Search a specific unresolved gap
- **WHEN** an assessed research dimension lacks relevant or sufficiently varied evidence
- **THEN** Research derives a bounded search objective for that gap and uses only enabled search tools

#### Scenario: Stop unnecessary retrieval when evidence is sufficient
- **WHEN** the validated ResearchState records adequate coverage for the active dimensions and no material unresolved gap
- **THEN** Research proceeds to synthesis without another search round

#### Scenario: Preserve conflicting viewpoints
- **WHEN** authorized sources make materially conflicting claims
- **THEN** Research records the conflict and carries each supporting source into synthesis without unsupported arbitration

#### Scenario: Ordinary research chooses proportionate evidence gathering
- **WHEN** an ordinary Research Run answers a question
- **THEN** the model may search, read and follow up within the frozen scope and budget without mandatory dimension assessment
- **AND** it must distinguish supported findings, inference and evidence gaps

### Requirement: Stop research with an explicit outcome
Deep Research SHALL separate exploration from synthesis and reserve capacity for one complete final synthesis request. Before exploration, Folio preflights the full request, provider limits, and remaining time; once synthesis begins, no more search is allowed. Soft research stops may yield complete or partial reports if synthesis fits. Runtime hard failures, provider errors, authorization loss, fence loss, and cancellation remain failures, never successful partial reports.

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

#### Scenario: Ordinary research respects hard Runtime boundaries
- **WHEN** ordinary Research answers directly or reports insufficient evidence
- **THEN** it remains subject to full request budget, cancellation, authorization, fence and provider failure semantics
- **AND** no fabricated evidence or successful partial result substitutes for a hard failure
