# Proposal

## Why

Folio already has a capable Run Manager, scoped Tool Gateway, internal and public research, Evidence/Citation, and whole-page Proposal review. Editing mode still lacks a safe document-authoring workflow: it cannot express anchored local changes, create a complete new document draft, or preserve the sources behind generated prose as part of the resulting document.

## What Changes

- Add an Editing Agent workflow for selection edits, cursor continuation, whole-page rewrites, and user-confirmed creation of a new Page.
- Represent edits as constrained operations against an exact base Revision; apply them deterministically to a server-side copy and submit a complete-page Proposal for existing Pages.
- Reuse Research tools and SourceLedger for fact-dependent work, with an optional research-first workflow for complex generation and explicit evidence-gap checks.
- Preserve eligible source references with the generated result and, when accepted, with the resulting immutable Page Revision; Session deletion alone does not erase document attribution, while explicit source deletion marks dependent citations unavailable.
- Establish a shared rich-content rendering and compatibility contract for reading, editing, Proposal review, and Agent conversation, including rendered LaTeX, Mermaid diagrams, and highlighted code; Markdown interchange may still report explicit downgrades.
- Separate the model generation protocol from canonical storage: generated full documents and sections use Markdown plus an explicit citation manifest, and a deterministic server converter creates validated BlockNote JSON. Existing local edit operations and their frozen anchors are unchanged.
- Extend only the relevant Governance, Runtime, and Evidence contracts. No model or Agent framework change is proposed.

## Capabilities

### New Capabilities
- `editing-agent`: Safe, research-aware document editing and creation through user-reviewed results.

### Modified Capabilities
- `agent-governance`: Permit explicitly user-confirmed creation of a new Page from an Editing draft while keeping Agent direct writes and Proposal-created Pages prohibited.
- `agent-runtime`: Editing web research is enabled by default and may be disabled per Run; the frozen tool registry, scope, budgets, data-minimization and SourceLedger guarantees still apply.
- `evidence-domain`: Preserve minimal source attribution with accepted Page Revisions independently of Run-bound Evidence, and support explicit source deletion through stable unavailable tombstones without retaining complete web pages.

## Impact

Expected areas include `frontend/src/page-editor.tsx`, `page-link-schema.tsx`, `proposal-review.tsx`, `session-panel.tsx`, backend `agent_runtime` tools and policy, the server-side Markdown AST converter, Proposal application, Knowledge Revision writes, Evidence/Citation resolution, Markdown import/export, Retrieval text extraction, Alembic, and SQLite-to-PostgreSQL migration. The follow-up protocol implementation adds no new database schema or Agent Loop.

## Confirmed Product Decisions

- **Editing web:** Enabled by default and can be disabled for each Run. A disabled Run does not register or indirectly call web tools.
- **Complex plans:** Show the concise plan and continue automatically in the same Run; do not pause indefinitely for approval.
- **Revision citations:** A saved document keeps minimal source identity/link and cited excerpt metadata after Session deletion. Explicit source deletion marks all dependent citations unavailable. Internal-source reads still require current authorization and lifecycle checks; no complete webpage is retained.
- **New Page creation:** Preview the transient generated draft, choose a destination, then explicitly confirm direct Page creation through the Knowledge write service. Do not use Proposal or start another Editing Run.
