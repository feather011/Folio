# Proposal

## Why

Folio already has a Curator mode with authorized browsing, reading, keyword search, semantic search, and Evidence candidates, but it does not yet help users understand relationships across their notes or carry a reviewable organization task through to a safe outcome. A dedicated Curator capability can turn those foundations into user-initiated, evidence-backed knowledge maintenance without background edits or a second Agent runtime.

## What Changes

- Add a Curator workflow for scoped knowledge inspection, relationship and duplicate candidates, tag and folder organization recommendations, and a readable knowledge-health report.
- Keep deterministic checks (tree integrity, missing targets, exact duplicates, existing tag/link state) in Folio services; use the model for semantic grouping, explanations, and uncertain recommendations.
- Add a bounded, immutable-at-review curation plan that presents source-backed findings and proposed operations for explicit user review.
- Allow only explicitly confirmed, currently authorized, conflict-checked operations through Knowledge application services. Never let the model directly write, delete, merge, or silently reorganize Pages.
- Reuse Runtime, Tool Gateway, Retrieval, Knowledge services, tags, links, Evidence/Citation, and single-Page Proposal; add no new Agent framework or background curator.
- Deliver in three independently verifiable slices: **CUR-01 inspection and findings**, **CUR-02 organization recommendations and relationship map**, and **CUR-03 review and confirmed execution**.

## Capabilities

### New Capabilities
- `curator-agent`: User-initiated, scoped knowledge inspection and evidence-backed curation plans with explicit review and safe execution.

### Modified Capabilities
- `agent-governance`: Align source authorization and assistance scope with V2's frozen Workspace/`@` Run scope, retiring the removed Context product dependency.
- `agent-runtime`: Define Curator-specific read/analysis and plan-staging tool registration, with no public-web tools and no direct write tools.

## Impact

- Affected areas: Agent Runtime and Tool Gateway, Retrieval/Knowledge application services, tags, Page links, proposal review, workspace/Agent UI, and automated tests.
- CUR-01 is read-only and introduces no persisted curation state. CUR-02 produces reviewable findings and proposed operations. CUR-03 adds the smallest plan persistence and confirmation boundary needed for safe multi-item execution.
- Database changes, if needed for plan identity/idempotency, will be isolated to CUR-03 and use the existing Alembic chain and SQLite-to-PostgreSQL migration utility.
- No internet search, automatic cleanup, Page deletion/merge, new graph visualization, or unrelated workspace redesign is included.
