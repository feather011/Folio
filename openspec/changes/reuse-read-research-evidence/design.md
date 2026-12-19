# Design

## Context

R08 repeatedly fails with valid source IDs registered against a different dimension. The current implementation requires an identical source ID to be recorded separately for each dimension even when the exact Page has already been read and authorized in this Run.

## Goals / Non-Goals

Allow explicit per-dimension assessment of a trusted read without extra I/O. Do not allow metadata-only sources, arbitrary search leads, other Runs, revoked or stale sources, fabricated IDs, or unassessed dimensions to count as covered. No persistence migration or new Agent framework.

## Decisions

- Keep operations and source ledger Run-scoped. Source identity is eligible for cross-dimension reuse only when present in an actually completed `read` or `web_read` operation or Full Focus and marked retainable and evidence eligible. Same-dimension existing checks remain unchanged.
- Do not fabricate a new search or read event. Mark the existing assessment event as `shared_read` only after the assessment passes; retain the model's required explicit relevance/quality assessment.
- Continue to require real citations for covered/conflicted assessments. Run preflight and final transaction retain permission, revision and source lifecycle checks.
- Supply a bounded list of verified shared-read IDs to synthesis, separately from the per-dimension recorded IDs. Complete requests are still measured against the unchanged hard budget.
- An unsearched dimension with no assessed verified read remains incomplete. A rejected assessment does not mutate state.

## Risks / Trade-offs

Cross-dimension reuse is a model assessment, not objective fact verification; citation support quality remains separately evaluated. Showing IDs does not supply omitted text and never substitutes for authorization.
