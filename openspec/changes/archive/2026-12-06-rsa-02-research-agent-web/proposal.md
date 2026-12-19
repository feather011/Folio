# Proposal

## Why

Research Agent V1 is deliberately limited to Folio's own knowledge base, so it cannot answer time-sensitive questions or cite public web material. RSA-02 adds a bounded public-HTML research path while preserving the existing Run, source-ledger, citation, and authorization boundaries.

## What Changes

- Add server-side Web Search and Web Read capabilities to Research Runs, enabled by default and user-disableable per Run. Search provider fallback is Tavily Keyless → Exa Hosted MCP and is limited to free/keyless providers; no automatic paid calls. Send only bounded query data and disclose the external-query boundary; this is minimization, not an absolute DLP guarantee.
- Treat search results as leads. Only successfully fetched and extracted public HTML can become cited external evidence; persist source identity and necessary cited excerpts, not full-page copies. Audit native Pydantic AI history, tool results, events, logs and diagnostics so a complete web body cannot bypass this retention rule. Source deletion purges content but leaves a non-content marker for unavailable historical citations and report-save validation.
- Let users remove an external source from the Session history; old citation anchors then show an unavailable/deleted state.
- Let a user preview a successful Research report, choose a Folder, and explicitly create a separate Page with the report and its source links. This is a user-authorized Knowledge write through the existing application service, not an Agent write or Proposal and does not start an Editing Run. Bind idempotent request IDs to the complete normalized save parameters and serialize concurrent duplicates with a database uniqueness constraint.
- Retain the current Folio-only internal retrieval, Research loop, citation validation, and report behavior when web access is disabled or unavailable.

## Capabilities

### New Capabilities
- `web-research`: provider-backed public web search, safe HTML reading, external source evidence and user-controlled source removal.

### Modified Capabilities
- `research-agent`: combine internal and external research under the current Run's enabled capabilities; save a report as a new Page only after explicit user confirmation.
- `agent-governance`: distinguish user-authorized report creation from Agent Proposal writes, while keeping Research Runs unable to write directly.

## Impact

- Affects the existing Research strategy/tools, Tool Gateway, Run Source Ledger, Evidence/Citation persistence and Session UI.
- Adds a narrow provider adapter boundary and a safe outbound HTML reader. Candidate providers include Tavily keyless HTTP, Exa hosted MCP, DDGS, and optionally an operator-configured SearXNG instance; no paid provider is automatically invoked.
- Requires a migration for external source metadata/excerpts, content-free deletion markers, Citation associations, and an idempotent report-save result ledger, with SQLite/PostgreSQL parity and offline migration support.
- Reuses the existing Workspace node/Page creation and revision/index-intent services for explicit report saving; the save flow must provide a single safe application-service transaction for Page plus initial content.
- Replaces the current Governance rule that Research report saving must target an existing Page through a separate Editing Run. The revised rule permits only a user-confirmed direct Page creation flow and still forbids Research tools from writing Knowledge or creating Proposals.
