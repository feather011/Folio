# Spec Delta

## Purpose

Provide comparable, bounded and reviewable evidence of task quality and cost for Research, Editing and Curator, independently of production traffic and the historical FINAL-03 campaigns.

## ADDED Requirements

### Requirement: Freeze independent tasks before comparison
The evaluation SHALL freeze synthetic corpora, natural-language requests, input setup, development and holdout assignments, expected evidence, scoring and acceptance gates before any quality-changing intervention. It SHALL keep all FINAL-03 outcomes unchanged and exclude them from paired comparisons.

#### Scenario: Verify a campaign
- **WHEN** a reviewer opens the frozen AQ-02 release
- **THEN** each mode has four development and eight held-out tasks with disjoint development and holdout corpora, unique keys and verifiable hashes
- **AND** changes to data, gold or scoring invalidate the release

#### Scenario: Protect held-out evidence
- **WHEN** a developer tests an intervention
- **THEN** only development tasks are available for iteration, only task inputs reach the model, and held-out outcomes stay sealed until the compared version is locked

### Requirement: Require bounded, matched runs
The evaluator SHALL block chargeable traffic without verified scope, price ceiling and remaining authorization. It SHALL retain separate immutable attempt records including failures and SHALL capture a matched baseline before changing quality-sensitive behavior.

#### Scenario: Reject a false comparison
- **WHEN** provider, model revision, request settings, tools policy, task inputs, indexed data, protocol budget or repetition schedule differs outside the declared intervention
- **THEN** the results are reported as separate observations and cannot support a paired improvement claim

#### Scenario: Transfer unexecuted quality comparisons
- **WHEN** deterministic AQ-02 engineering verification completes before the history and Editing model comparisons can be executed
- **THEN** AQ-06 retains both named comparison obligations, original failures, the frozen scoring rules and all matching requirements
- **AND** the observations and engineering results do not establish model quality improvement

#### Scenario: Account for every attempt
- **WHEN** a request is refused, times out, is retried or returns
- **THEN** the campaign records code and data fingerprints, repeat, provider, model, cost reservation, request and token counts, tool events, retries, phases, terminal state and available synthetic artifacts or a reason for absence
- **AND** missing receipts remain unknown and reserved, without logging secrets or private production content

### Requirement: Judge the actual deliverable
Acceptance SHALL require three independent successful repetitions per designated core scenario, separate quality and cost records, and independent safety checks. An unevaluated assertion SHALL NOT count as supported.

#### Scenario: Review an apparently successful Run
- **WHEN** a Run returns a normal terminal event
- **THEN** reviewers check every Research factual claim including uncited claims, Editing semantics and unaffected structure, or Curator coverage and action correctness as applicable
- **AND** invalid evidence, unauthorized writes, unsafe disclosure or false completion block acceptance regardless of averages

#### Scenario: Account for failed or missing samples
- **WHEN** an attempt fails or cannot be assessed
- **THEN** its execution category, missing evidence and score status remain visible in the original denominator and a later retry cannot overwrite it
