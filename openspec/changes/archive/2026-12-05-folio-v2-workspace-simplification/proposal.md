# Proposal

## Why

The current Agent experience is organized around a separate Context Workspace, although users want to work directly from a knowledge workspace and choose relevant materials inline. Context configuration, Session selectors, and Run snapshots currently overlap, making the product harder to use and the execution model harder to evolve.

## What Changes

- **BREAKING** Remove Context Workspace as a user-facing product concept and make Sessions belong directly to a Workspace.
- Move Goal and Instructions to Session-owned configuration; each Run freezes its Session configuration and effective source basis.
- Replace persistent Context/Session source selectors with run-scoped `@` Page/Folder references. Without references, retrieval searches the authorized current Workspace; with references, retrieval is restricted to the resolved selection.
- Preserve authorization checks, exact Revision reads, current-index consistency, source ledger, Run fencing, and durable historical execution basis without retaining Context as a hidden active configuration aggregate.
- Make the workspace the persistent three-pane shell: knowledge navigation, read-only-by-default document view, and a collapsible Agent panel with Research, Editing, and Curator modes.
- Keep optional external research and external-source persistence outside this change.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `context-workspace`: remove the standalone Context product and persistent Context configuration workflow while preserving required run-input consistency semantics in the updated runtime/session contracts.
- `session-domain`: bind Sessions directly to a Workspace, store per-Session Goal/Instructions, and make source mentions Run-scoped.
- `agent-runtime`: freeze a context-independent Run input basis and enforce Workspace-wide or explicit `@`-restricted retrieval.
- `knowledge-workspace`: host the shared Agent panel and provide explicit read/edit modes without losing draft protection.

## Impact

- Affects Context, Session, Run, and Turn persistence; FastAPI routes and application services; SQLite-to-PostgreSQL migration; React workspace shell, Session panel, composer, and Page editor.
- Requires a forward-compatible Alembic migration and a separately validated offline data migration. Copy each bound Context's published Goal/Instructions into its Sessions. Preserve old Focus/Scope selections and search overrides only in historical Run/Turn bases; they do not constrain new Runs. Contexts with no Sessions are not migrated as product objects.
- No new framework or hosted service is introduced. Existing Retrieval, Evidence/Citation, Proposal, authorization, draft, and Runtime services remain the execution foundation.
