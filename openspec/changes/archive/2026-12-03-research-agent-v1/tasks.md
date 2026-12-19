# Tasks

## 1. Apply Preconditions and Research Strategy Contract

- [x] 1.1 Before Apply, verify EVD-01 and PRP-01 acceptance plus completed Sync/Archive; verify CTX-01 acceptance, archive status, and its report; obtain the user's separate RTM-01 acceptance and Sync/Archive authorization, complete that closeout, resolve the Context Delta header mismatch, and record the exact `openspec validate --all --strict` result before implementation. RSA-01 approval does not satisfy RTM-01 authorization.
- [x] 1.2 Implement the confirmed plan trigger priority (explicit plan request > explicit direct request > obvious simple direct > obvious complex plan > one bounded structured classifier for ambiguity); add TestModel cases and the safe no-retry user-choice fallback on classifier failure.
- [x] 1.3 Add Research strategy and plan-preview contracts that use existing authenticated Session, frozen Context Snapshot, Session basis, mode and SearchPolicy; verify stale basis, unauthorized owner, expiry, and concurrent active Run behavior with service/API tests.

## 2. Bounded Plan Preparation and Review

- [x] 2.1 Implement bounded plan preparation without creating a Run row, appending Session history, or acquiring an active-Run lease; enforce request/token/concurrency/time bounds and a ten-minute server-time expiry; verify the Session remains available while the user reviews.
- [x] 2.2 Bind the ephemeral plan handle to owner, Workspace, Session, original user request, mode, Context Snapshot ID/fingerprint, Session history/source config versions, effective SearchPolicy, complete plan/version, and expiry; verify tampering, cross-owner/Session/request reuse, expiry, and material basis changes reject admission.
- [x] 2.3 Implement confirm, edit, and skip transitions for goal, dimensions, and deliverable; make confirmation idempotent, preserve a still-valid preview after failed admission, atomically revalidate the basis at admission, and verify skip hides review but retains the internal plan.
- [x] 2.4 Add deterministic TestModel/API tests for the priority policy, explicit intent, ambiguous classification, classifier failure without retry, simple direct execution, complex preview, edited/confirmed/skipped plan, ten-minute expiry, repeated confirmation, failed admission, tampering, and basis changes.

## 3. In-Memory ResearchState and Core Integration

- [x] 3.1 Implement framework-independent bounded ResearchState value contracts for goal/deliverable, required dimensions, coverage, verified Ledger IDs, actual operation/results, search fingerprints, gaps, conflicts, discovered dimensions, stage, remaining resources, and stop cause; ensure state gates future tools and final output; verify invalid IDs, malformed state, duplicate searches, unsearched-complete dimensions, out-of-scope discoveries, and illegal transitions are rejected.
- [x] 3.2 Adapt the current Runtime so Research mode receives its strategy, state and structured output through Core 2.77.0 FunctionToolset/RunContext, prepared tool definitions and Agent.output_validator; retain execution-time state checks for tools requested together, and verify Core owns the loop, cancellation, streaming and validation without a Folio loop or assumed history_processors hook.
- [x] 3.3 Preserve Editing and Curator policies and Research's frozen independent search switches; verify disabled keyword/semantic tools are absent and cannot be invoked by an adapter fallback.
- [x] 3.4 Add deterministic integration tests that distinguish shared Core behavior from Research-only strategy behavior and verify existing Editing/Curator Run tests remain unchanged.

## 4. Evidence-Gap Retrieval and Evaluation

- [x] 4.1 Connect dimension-targeted search to the existing keyword/semantic Tool Gateway and current-only Retrieval contract; verify Scope, Page/Revision identity, tags, literal degradation through enabled methods, and whole-request refusal without partial candidates on frozen/current Revision mismatch with isolated PostgreSQL tests. Verified in the full SQLite/PostgreSQL Pytest run and targeted PostgreSQL Research/Gateway suites.
- [x] 4.2 Record actual search results and exact Page reads in ResearchState using only Source Ledger IDs; verify unsupported, duplicate, unavailable, or unauthorized sources cannot enter state or later citations.
- [x] 4.3 Implement structured per-dimension dimensions/coverage, relevance, quality, agreement, conflict, gap and next-search proposals as qualified model assessments; validate source identity, actual operations, transition, scope and shape deterministically; verify no objective fact-check claim and no sufficiency inferred from source count.
- [x] 4.4 Exercise iterative decisions with TestModel fixtures for evidence-sufficient, missing-evidence, conflicting-source, and newly discovered-dimension cases; assert the next search and stop behavior differs according to fixture evidence rather than merely proving that a search tool can be called.
- [x] 4.5 Separate exploration and synthesis budgets; before each exploration request validate full effective input, schemas, protocol/tool results, provider request limit, output reserve and remaining time, and preserve one complete synthesis request; stop searches once synthesis starts. Verify soft exploration exhaustion can produce a partial report only when synthesis fits; hard insufficiency fails before dispatch or follows Runtime failure semantics.

## 5. Stop Outcomes, Reports, Citations, and Proposal Handoff

- [x] 5.1 Implement typed Research stop reasons and map complete, partial-with-gaps, Runtime failure, authorization/source invalidation, fence loss, and user cancellation to distinct existing Run terminal outcomes; verify no hard failure or cancellation becomes a successful partial result.
- [x] 5.2 Produce concise direct answers for simple questions and structured briefs for complex research, distinguishing cited source findings, model inference, conflicts, uncertainty, and gaps; verify the format does not overstate unsupported facts.
- [x] 5.3 Resolve all final anchors through the live Source Ledger and existing Evidence/Citation commit contracts; verify fabricated IDs, unavailable Revisions, and uncited model reference numbers are not persisted as evidence.
- [x] 5.4 Keep output in Session by default. A user Save action selects an authorized existing Page and starts a separate Editing Run under its own normal Context/permissions; revalidate/reconstruct all formal report provenance, not just displayed Citations, and target/base Revision before a full-body Proposal. Test unsafe provenance refusal, no Research Proposal tool/direct persistence/privilege elevation, no Page creation, no auto-accept, and no direct Knowledge mutation.
- [x] 5.5 Add SQLite and real PostgreSQL transaction tests for successful report/Citation commit, source revalidation failure, cancellation, and atomic rollback; verify existing Session idempotency and Evidence rules remain intact. The failure-injection rollback passed on both SQLite and PostgreSQL in the full backend suite.

## 6. Session Events and Research UI

- [x] 6.1 Extend the versioned Folio NDJSON contract with allowlisted plan, dimension, search, read, conflict, and stop events derived from actual validated operations; verify event order, run correlation, safe payloads, and no chain-of-thought/raw restricted tool data.
- [x] 6.2 Add a compact Session plan review flow for confirm, edit, skip, expiry, and basis invalidation; verify it never displays a stale plan as active and does not hold an active Run while awaiting input.
- [x] 6.3 Render actual research activity, citations, conflicts, evidence gaps, completion/partial/failure/cancel status, and user-initiated Save-to-existing-Page that starts a separate Editing Run; verify provisional stream text is not shown as committed history before durable success.
- [x] 6.4 Add Vitest coverage for plan state, event parsing, dimension progress, citations, conflict/gap display, disabled search methods, failure/cancel states, and proposal handoff.
- [x] 6.5 Add Playwright coverage on the real Folio API for simple Q&A, plan confirm/edit/skip, evidence-gap iteration, conflict display, Citation resolution, basis change, cancellation, and Save through a separate Editing Run/whole-Page review; verify no Research Proposal creation or unauthorized Knowledge write, and inspect browser console/network failures.

## 7. Full Acceptance and Traceability

- [x] 7.1 Run targeted deterministic TestModel, SQLite, and isolated PostgreSQL suites for every Research requirement; report each evidence type separately and do not treat contract doubles as real domain tests. Deterministic/SQLite/PostgreSQL targeted suites and the complete backend regression passed; live Ollama/Provider checks remain separately tracked in 7.3.
- [x] 7.2 Run the full Pytest, Vitest, Playwright, TypeScript, Vite production build, and `openspec validate --all --strict` suites; attach exact commands and passed/failed/skipped counts. Results and environment-gated skips are recorded in the RSA validation report.
- [x] 7.3 Run an authorized live-provider Research acceptance using isolated synthetic Knowledge fixtures for sufficient, missing, and conflicting evidence, with real PostgreSQL and Ollama retrieval; verify actual tool use, citations, stop decisions, and successful Turn commit without external web access or real user notes. Verified 2026-12-03 with all three scenarios passing; see the final validation report and ignored `.local/rsa01/live-results.json` evidence.
- [x] 7.4 Reconcile every Research and modified Agent Governance scenario against implementation and test evidence; document known gaps and confirm EVD/PRP/RTM prerequisite status without syncing or archiving automatically. The traceability matrix records completed scenarios, current regression evidence, and the live-provider blocker; prerequisite Changes are archived.

## Workflow follow-up

- After implementation, wait for user acceptance. Only after separately authorized prerequisite closeout and acceptance may this Change be synced and archived; do not infer archive authorization from completed tasks.
