# Proposal

## Why

Folio now has a real Run Manager, authorized Knowledge tools, frozen Context inputs, source-ledger-backed citations, and user-reviewed Page Proposals, but it does not yet provide a research strategy that deliberately decomposes broad questions, checks evidence coverage, and searches again for unresolved gaps. Research Agent V1 will add that behavior for Folio's own Knowledge Base while preserving the existing Runtime, authorization, citation, and write-review boundaries.

## What Changes

- Add a Research mode strategy for simple grounded answers and multi-dimensional research briefs, reusing the existing Pydantic AI Core loop and registered Folio tools.
- Add an optional research-plan preview/confirmation flow, an in-memory structured ResearchState, evidence-aware iterative retrieval, bounded stopping outcomes, and truthful progress events.
- Generate concise answers or research briefs with citations resolved only from the active Run Source Ledger and existing Evidence/Citation contracts.
- Keep results in the Session by default. Saving follows one path: after a successful Research Run, the user selects an authorized existing Page and starts a separate Editing Run; that Run may produce a whole-Page Proposal under existing provenance and review rules. Research itself cannot create Proposals, write Knowledge, or create Pages.
- Clarify Agent governance so proposals target an existing Page, and explicitly preserve Research's read-only permission while saving starts a separate Editing Run, consistent with PRP-01.
- Define deterministic strategy tests, isolated live-provider acceptance, and browser scenarios for planning, iteration, citations, gaps, conflicts, cancellation, and proposal handoff.

## Capabilities

### New Capabilities

- `research-agent`: Folio-only grounded research planning, iterative evidence gathering, progress, and cited report behavior within an authorized Run.

### Modified Capabilities

- `agent-governance`: clarify the existing-Page Proposal contract and add the explicit user-initiated Research-to-Editing save boundary without expanding Research tools.

## Impact

- Affected modules are expected to include the existing Runtime mode/strategy selection, Tool Gateway and retrieval/read services, Run Source Ledger, Evidence/Citation resolution, Session product events, Session UI, and Proposal handoff. Exact extension points will follow the inspected code and remain within existing application-service authorization.
- No new Agent framework, Worker, queue, research database, web-search provider, or direct Knowledge write path is proposed. ResearchState is Run-scoped and in memory.
- RTM-01 is complete at 38/38, explicitly user-accepted and authorized for Sync/Archive on 2026-12-02. It is synced and archived in `../archive/2026-12-02-agent-runtime-v1/`; post-archive strict validation passed 11/11. EVD-01 and PRP-01 archive records and RTM task 0.1 record their completed authorized closeout; the CTX-01 report records its acceptance and archive. The Context Delta header has been corrected in the active RTM Change while retaining Goal/Instructions and original source-freezing scenarios.
- The plan trigger is confirmed: honor an explicit request to plan first; otherwise honor an explicit request to execute directly; run obviously simple questions directly; present a plan for obviously complex research; use one bounded structured classifier only for ambiguous requests. Classifier failure uses a safe user-selectable fallback and is not retried. A preview expires after ten minutes using server time.
