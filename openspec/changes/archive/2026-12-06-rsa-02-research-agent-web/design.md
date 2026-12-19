# Design

## Context

See `proposal.md` for the product motivation and confirmed behavior. The current Research path already has a validated in-memory `ResearchState`, per-Run tool composition, a server-owned `ToolRegistry`, `RunToolGateway`, and `SourceLedger`. Its durable Evidence model only addresses Folio Page/Revision identities. The current report-save handoff in `backend/folio/research_service.py` admits an Editing Run against an existing Page, while `WorkspaceTreeService.create_node` creates a blank Page and its first Revision. RSA-02 must therefore add external-source identity and an atomic report-Page creation path without giving the Research Agent direct write authority.

The Folio V2 Change is at 13/13 tasks and has backend/frontend regression evidence in `docs/validation/folio-v2-workspace-simplification-traceability.md`, but `docs/product/agent-progress.md` still marks it **pending human acceptance** and the Change remains active under `openspec/changes/folio-v2-workspace-simplification/`. RSA-02 Apply is blocked until the user accepts V2 and its already-authorized Sync/Archive is completed. RSA-01 is already accepted and archived. The V2 cutover must remain the source of truth; RSA-02 Run binding is to the frozen context-independent Run input, not a removed Context product surface.

## Goals / Non-Goals

**Goals:**

- Add one Research-only, default-on but Run-disableable Web Search capability and a Folio-controlled public HTML reader.
- Make external evidence traceable and deletable while retaining only bounded evidence excerpts, never a full fetched page.
- Save a reviewed Research result as a new Page only through a deliberate user action and the Knowledge application write boundary.
- Preserve internal Retrieval, Research planning/loop/stops, successful-Turn atomicity, and existing formal Evidence/Citation semantics.

**Non-Goals:**

- General-purpose browser automation, JavaScript execution, PDF/document reading, login-wall access, scraping authenticated pages, internet crawling, or user-configurable provider administration UI.
- New Agent loop, Research worker, paid search fallback, long-lived full-page cache, external-source import as ordinary Knowledge, or report creation by Agent tools.

## Decisions

### 1. Add narrow provider adapters behind the existing Research tool boundary

**Choice:** Add server-approved `web_search` and `web_read` capabilities to the existing tool registry and Research toolset. A Web Search provider returns server-created candidate IDs plus transient title, URL and short provider snippet. The provider adapter never creates Citation/Evidence directly. The Web Read service accepts a candidate or URL, applies Folio's URL and network policy, and registers an external source in the active Run Source Ledger only after a successful HTML read.

**Provider probe (2026-12-05):**

| Candidate | Actual anonymous probe | Observed quality / latency | Limits and decision |
|---|---|---|---|
| Tavily keyless | Direct HTTPS `POST /search` with the documented keyless access header returned HTTP 200 for an English OWASP SSRF query (4 results, about 1.72 s) and a Chinese PostgreSQL 18 release query (about 2.25 s). Keyless `POST /extract` returned HTTP 200 and extracted the official OWASP HTML page (about 1.10 s). No API key or account was supplied. | English query included the exact OWASP Cheat Sheet among the first two results; Chinese query returned a Chinese PostgreSQL release page first, while a later result was unofficial. | Official SDK documents keyless Search/Extract only and a fair-use rate limit, without a stable numeric public quota. **Recommended primary**: simple HTTPS API and successful bilingual probes. Do not persist provider snippets as evidence. |
| Exa hosted MCP | Real Streamable HTTP MCP initialize/list/tools-call against `https://mcp.exa.ai/mcp` returned HTTP 200; exposed `web_search_exa` and `web_fetch_exa`. English OWASP query returned the exact official Cheat Sheet first; `web_fetch_exa` returned extracted page text. No key or account was supplied. | Search call about 0.42 s after MCP initialization in one probe; fetch also succeeded. This is a single live sample, not a latency benchmark. | Keyless search/fetch has daily free limits; 429/403 is an expected failure mode. MCP adds protocol handling and must be treated as a provider adapter, not as Folio's safe reader. **Recommended backup**. |
| DDGS library | The installed probe environment's `ddgs` package returned results without a credential. On the English SSRF query it ranked the exact OWASP Cheat Sheet first (~2.44 s); on the Chinese PostgreSQL release query it returned PostgreSQL official Release Notes first (~4.93 s). | Useful result diversity, but latency and formatting varied by upstream. A separate query took ~6.35 s. | This environment-level package is not a declared Folio dependency. It aggregates/scrapes changing upstream engines and has no stable provider quota/availability contract. Do not add as a default V1 provider; keep as a future optional adapter after dependency and operational review. |
| SearXNG | `searx.be` answered HTTP 200 but returned HTML instead of JSON. `search.sapti.me` failed TLS. Of five directory-discovered public instances tested, several returned 429 and another returned an anti-bot challenge. | Public instances were not reliably consumable as an API in this probe. | SearXNG's official docs state JSON must be enabled by each instance and many public instances disable formats. Do not depend on a random public-instance pool. A user/operator-hosted instance remains a possible optional provider, with its availability and upstream limits owned by that operator. |

The same English query tested ranking for Tavily, Exa and DDGS; the top results were relevant, and all surfaced the OWASP primary source. The Chinese query showed useful but different source preferences. This tiny sample does not establish comparative search quality or stable performance. The probes were real, credential-free calls; no dependency, project setting, or provider account was changed.

Use the configured V1 order **Tavily keyless → Exa keyless MCP**. A provider error or rate limit may advance only to the next explicitly configured free provider. There is no paid-provider auto-fallback. If both fail, return a truthful unavailable state and continue with Folio-only research when that remains useful. Keep provider order server-owned; no client can select a provider endpoint, MCP tool, or credential.

References: [Tavily official SDK keyless behavior](https://github.com/tavily-ai/tavily-python), [Exa hosted MCP](https://exa.ai/mcp), [SearXNG Search API format behavior](https://github.com/searxng/searxng/blob/master/docs/dev/search_api.rst), and [DDGS project](https://github.com/deedy5/ddgs).

**Alternatives:** Use only one provider (simpler, but no free-provider fallback); make DDGS a primary (avoided because it scrapes changing upstreams); use arbitrary public SearXNG instances (avoided because probes showed 429/anti-bot/format inconsistency); use paid provider APIs (excluded by the user's no-automatic-paid-call decision).

### 2. The Folio reader owns URL safety and extraction

**Choice:** Do not use Tavily Extract or Exa `web_fetch_exa` as the security boundary. They are useful tested capabilities but Folio cannot enforce its network destination policy inside a remote reader. Implement a narrow `SafeHtmlReader` using the already-pinned `httpx==0.28.1` transport and a bounded HTML text extractor. Disable automatic redirects. Permit only `http`/`https` on ports 80/443. Resolve all A/AAAA results and reject if any target is loopback, private, link-local, multicast, unspecified, reserved, or otherwise non-global (including IPv4-mapped IPv6). Connect only to a validated/pinned address while preserving HTTP Host and TLS SNI; repeat the validation for every redirect. Reject URL credentials, unsupported schemes, and control-character/ambiguous URL forms.

Bound the request with explicit connect/read/total timeouts, at most five redirects, and a maximum of 2 MiB decoded response bytes. Accept only `text/html` and `application/xhtml+xml`; never execute scripts or load subresources. Apply charset decoding with replacement only for displayable text and report extraction failure when meaningful content cannot be recovered. Extract title and readable text while removing script/style/template/navigation boilerplate. Do not send Folio cookies, Session tokens, provider credentials, or Page body text to the destination. The user's research query is sent to the selected search provider; show the web-enabled state and this external-query behavior in the existing composer.

Fetched HTML and complete extracted text stay only in Run memory. Bound each tool result and wrap page text as untrusted source material. This is containment, not reliable prompt-injection detection; all actions and citations remain independently authorization-checked by Folio.

**Alternatives:** Follow redirects automatically (rejected because each hop must be revalidated); allow provider-side extraction as the only reader (rejected because SSRF and byte/time limits are not Folio-enforced); render JavaScript (rejected as unnecessary and substantially expands the attack surface); store complete extracted pages (rejected by the snippet-only retention decision).

### 3. External source identity extends the existing ledger and Citation graph

**Choice:** Keep formal Page Evidence unchanged. Add an external-source variant with a Folio-generated immutable source ID scoped to owner/Workspace/Session/Turn. The in-memory SourceLedger records provider candidate, requested/final URL, normalized identity, fetch time, content hash, extractor version, and eligible excerpt locators. Server-assigned IDs—not provider IDs, model-authored URLs, or citation numbering—are the identity. Canonical URL normalization removes fragments and known tracking parameters for deduplication but retains the actual final URL for opening the source.

Persist only external sources actually retained or cited in a successful Turn. Proposed storage adds `external_sources`, `external_source_excerpts`, and a Citation-to-external-source association, with composite owner/Workspace/Session/Turn foreign keys matching existing Session ownership patterns. Excerpts are bounded strings plus codepoint half-open offsets, excerpt hash, and extraction-content fingerprint; no full HTML or full extracted text is stored. One Citation may link multiple internal and external source identities. The existing Citation anchor remains stable. A user deletion purges the source URL, title, excerpts, and other content-bearing metadata but retains a minimal scoped source-ID deletion marker and stable Citation associations. The marker supports unavailable historical anchors and report-save rejection but contains no former URL, title, domain, excerpt, body, or content fingerprint. Session deletion cascades its external evidence and markers. Removal from a saved report Page is separate because the Page is a user-owned copy.

The external-source tables must commit in the same successful-Turn transaction as the message, eligible Evidence/Citation and Run result. Failed/cancelled Runs leave no durable external-source rows. Retrieval Generation/Chunk IDs are never external source identities. Provider result snippets are transient discovery hints and are not stored or cited.

**Alternatives:** Put external URLs into the existing Page/Revision Evidence columns (rejected because these require formal Knowledge identities); persist whole HTML/page text (rejected by data minimization); make Citation identity a URL (rejected because URLs can change and are not Folio-owned stable IDs).

### 4. User-confirmed report creation is a separate Knowledge application operation

**Choice:** Replace the current `admit_report_save` → separate Editing Run → existing-Page Proposal path only for the explicit “save report as a new note” action. Keep Research Run and its tools read-only. The UI opens a compact preview sheet with editable title, report preview, source links at the end, and a Folder/root picker. Final confirmation calls a user-authenticated Knowledge application operation. That operation rechecks Workspace ownership, Folder state, all formal source dependencies and retained external source identities, and creates the Page, first immutable Revision and Retrieval intent atomically. It does not create or accept a Proposal and does not start an Editing Run. Cancelling leaves the Session result unchanged.

Refactor the existing `WorkspaceTreeService.create_node` path to share its validation and transaction code with a “create Page with initial BlockNote content” operation. Do not create a blank Page in one transaction and patch it in another. Validate/normalize the report using the same BlockNote document constraints; represent external citations as actual links in a final Sources section. If any formal source is now unavailable/unauthorized or retained external source is deleted before confirmation, fail closed and create no Page. The save operation is a user action, not permission for Research tools to write Knowledge.

The direct save operation uses a client request ID and a unique save-result ledger scoped to the authenticated owner/Workspace/Session. Bind the ID to the source Turn, normalized title, destination, report fingerprint, and full source-dependency fingerprint. Persist only this binding and the resulting Page ID, not another copy of the report body. Same ID and same binding returns the original Page; same ID with changed parameters conflicts. A uniqueness constraint serializes concurrent duplicates and the losing transaction returns the winner only after full binding comparison. A distinct request ID represents a separate user-confirmed Page creation. Do not reuse Run `submission_id` because report saving is no longer a Run.

Source removal, destination invalidation, and report creation share one caller-owned Unit of Work with the existing Workspace-then-Session lock order. Revalidate formal source permissions, retained external source identities or deletion markers, and destination Folder status while holding the Workspace write lock. If source deletion wins, the tombstone prevents saving; if save wins, its Page is an independent user-owned copy and remains unchanged by later Session deletion. If destination move/trash/permanent deletion wins, create nothing; if the save wins, create Page, initial Revision, and Retrieval intent atomically in the still-valid destination.

This replaces the existing Editing Run/Proposal handoff only for the explicit save-as-new-report-Page action. Ordinary Editing proposals and the rule that Research tools cannot write Knowledge remain intact. The corresponding old requirements are removed by exact title and replaced with new requirements describing user-authorized report creation.

**Alternatives:** Keep current Editing Run/Proposal path (rejected because it requires selecting an existing target Page, whereas the user explicitly chose a separate report Page in a selected Folder); let Research call `create_page` (rejected because it conflates Agent and user authority); use current blank-Page endpoint then a second save (rejected because partial failure leaves an empty Page).

### 5. Minimize outbound query data and audit every persistence path

**Choice:** A provider request contains only a normalized, bounded public-search query and necessary protocol metadata. Do not attach conversation history, internal Page text or excerpts, Citation excerpts, Context Goal/Instructions, Session/auth identifiers, credentials, provider secrets, or runtime configuration. Research forms the query from the user's request and public-web research objective, not by copying internal-source text. Keep the user-visible web toggle and disclose that the query leaves Folio. This is data minimization, not an absolute DLP guarantee: model-generated wording can encode meaning inferred from internal materials, and the provider observes normal network metadata.

Audit native Pydantic AI messages, business messages, tool-call/return payloads, streamed events, application logs, diagnostics, and exception reporting. The current serializer persists the complete native message JSON when approved, so a Web Read tool result containing a full extracted page must make that package ineligible. Prefer omitting the entire native-history package when full page text entered it, unless a protocol-valid transformation removes the full body and preserves a complete tool-call/result group. Keep only the eligible bounded excerpt in external evidence storage. Progress events and logs contain operation IDs, provider/status, safe host metadata, and timing—not page text, query text, credentials, or provider response bodies. Business transcript persistence remains independent of native-history availability.

**Alternatives:** Treat native history as safe by default (rejected because it serializes full message/tool payloads); remove individual tool messages (rejected because it can break Pydantic AI protocol completeness); promise complete leak prevention (rejected because model-derived search terms cannot be perfectly classified).

### 6. Preserve Research strategy and capability controls

**Choice:** Extend the existing `research_toolset(policy)` and server-owned `ToolRegistry` with Web Search/Read only when the frozen Run's Research web flag is true. The new tools use the same `ResearchState` stage/budget checks as internal searches. Web Search must not be available in Editing or Curator modes. Search provider failure does not change internal Retrieval policy; if web is disabled/unavailable, continue internal-only research where the requested question allows it. Search/read events use truthful Run events; no fake percentages. A successfully read webpage enters SourceLedger before any answer may cite it. Final Citation validation and the existing atomic successful-Turn commit remain authoritative.

Do not mix internal Folio search/semantic retrieval with Web Search ranking into one synthetic ranking without preserving source type. Research may compare both source sets in its state, but each candidate retains its source identity and origin.

**Alternatives:** Create a second Agent or loop (rejected because the existing Pydantic AI Core loop and ResearchState already orchestrate the work); register web tools in all modes (rejected because mode capabilities are server-approved and least-privilege); make web search a fallback for disabled internal search (rejected because disabled means disabled, and the sources are semantically distinct).

## Architecture and Call Flow

```mermaid
flowchart LR
  UI[Research composer: Web on/off] --> API[Runtime admission freezes Run input]
  API --> REG[Server ToolRegistry]
  REG --> CORE[Pydantic AI Core + existing ResearchState]
  CORE --> INT[Internal search/read via RunToolGateway]
  CORE --> WS[Web Search adapter chain]
  WS --> TV[Tavily keyless]
  WS --> EX[Exa keyless MCP]
  WS --> CAND[Transient server candidate IDs]
  CAND --> READER[SafeHtmlReader: SSRF checks + bounded fetch]
  READER --> LEDGER[Run SourceLedger: external source + excerpt locators]
  INT --> LEDGER
  LEDGER --> ANSWER[Existing citation validation + Research synthesis]
  ANSWER --> COMMIT[Successful Turn UoW: message + Evidence/Citation + external excerpts]
  COMMIT --> SESSION[Session report with stable citations]
  SESSION --> PREVIEW[User previews report, selects Folder, confirms]
  PREVIEW --> KNOWLEDGE[Knowledge service: Page + initial Revision + index intent]
```

Primary call chain:

1. `frontend/src/session-panel.tsx` freezes the Web toggle into the existing Run submission payload; the existing API/runtime admits a Run with its immutable basis.
2. `AgentRuntimeService` resolves only server-approved tools. The Research strategy receives web tools only when enabled for this Run.
3. `web_search` calls Tavily then Exa (free-only fallback), normalizes/deduplicates results and registers candidate identities in the run ledger. `web_read` receives a candidate ID or explicitly requested URL, passes through SafeHtmlReader, then adds verified external source/evidence to the same ledger.
4. Existing ResearchState evaluates search/read results and gaps. Final structured citations resolve only through the ledger; existing Runtime success commits the Turn and external source excerpts atomically.
5. User action opens report preview. The Knowledge write operation validates owner, folder and report source dependencies again, then atomically creates a Page, first immutable Revision and Retrieval intent.

## Data and Transaction Boundaries

```mermaid
erDiagram
  SESSION {
    uuid id PK
    uuid workspace_id
  }
  SESSION ||--o{ SESSION_TURN : owns
  SESSION_TURN ||--o{ EXTERNAL_SOURCE : commits
  EXTERNAL_SOURCE ||--o{ EXTERNAL_EXCERPT : retains
  SESSION ||--o{ REPORT_PAGE_SAVE_REQUEST : owns
  SESSION_TURN ||--o{ REPORT_PAGE_SAVE_REQUEST : source_turn
  REPORT_PAGE_SAVE_REQUEST }o--|| WORKSPACE_NODE : creates_page_id
  SESSION_TURN ||--o{ CITATION : contains
  CITATION ||--o{ CITATION_EVIDENCE : links_internal
  CITATION ||--o{ CITATION_EXTERNAL_SOURCE : links_web
  EXTERNAL_SOURCE ||--o{ CITATION_EXTERNAL_SOURCE : cited_by
  WORKSPACE ||--o{ WORKSPACE_NODE : contains
  WORKSPACE_NODE ||--o{ PAGE_REVISION : versions
  WORKSPACE_NODE ||--o{ RETRIEVAL_INDEX_INTENT : indexes
```

`EXTERNAL_SOURCE` has an available/deleted state. In the deleted state, content-bearing columns are null/purged and only its stable ID, authorization scope, Turn identity, and deletion time remain. `REPORT_PAGE_SAVE_REQUEST` stores request ID, scoped owner/session/Turn identity, canonical parameter digest, and the created Page ID as a non-cascading/nullable identity.

Use composite constraints to prevent linking a Citation, source and Turn across Session/Workspace boundaries. External rows intentionally have no Page/Revision FK. Store source URLs as bounded validated strings, never credential-bearing URLs. `REPORT_PAGE_SAVE_REQUEST` is unique on the authenticated scope plus request ID and stores the parameter fingerprint and resulting Page identity, not another report-body copy. Keep the result Page identity non-cascading/nullable on permanent Page deletion so idempotent replay never recreates a Page the user later deleted. Do not introduce a global provider credential table or an external-source manager.

Provider calls and page fetches run outside database transactions. During successful Run commit, revalidate source ownership and persist eligible citations/excerpts in the existing Session Unit of Work. Deleting a source purges content-bearing rows and fields in a short authorized transaction while preserving its scoped non-content deletion marker and Citation association. Report Page creation and source removal follow Workspace-then-Session lock order, revalidate destination and source state under the Workspace write lock, and use one caller-owned transaction for the save-request binding, Page, first Revision, and Retrieval intent.

## Frontend Interaction

- Keep the existing Agent composer and Session layout. Add one compact Web toggle/status in Research mode; default on. Show that search query text is sent to the selected free provider. No separate settings or source-management workspace.
- Show real search activity and read success/failure in the message timeline. Search leads are visually distinct from read/citable sources.
- External Citation opens a small detail view with title, domain/link, fetched time and retained excerpt. A source row offers Delete; deleting makes every matching historical Citation display “来源已删除” without its excerpt or URL.
- A completed report has one “保存为笔记” action. Preview allows title and Folder selection, shows the report body read-only with final Sources links, and has explicit Cancel/Create actions. This does not present a Proposal review flow.

## Migration Plan

1. Require V2 manual acceptance and archive before Apply; verify the active context-independent Run input contract is the deployed baseline.
2. Add external-source, excerpt and Citation association schema in one Alembic revision; keep one migration head and preserve SQLite schema creation.
3. Extend the SQLite-to-PostgreSQL offline migrator for the new tables. Existing data has no RSA-02 external source rows, so old-record migration is a no-op but structural parity must be tested.
4. Deploy code that reads absent web flags as the safe compatibility default appropriate to the frozen Run contract; existing Runs cannot gain web capability after admission. Backfill no historical web records.
5. On rollback, disable web tool registration and report save UI first. Keep the new tables until any RSA-02 Run/source references are removed or intentionally retained; do not drop rows as part of application rollback.

## Risks / Trade-offs

- [Free anonymous quotas or terms can change] → Keep providers replaceable, catch rate limits, expose clear unavailable state, and never auto-call paid APIs.
- [Public web search discloses query text to a provider] → Show web status before Run; send only the bounded search query, never credentials or full Folio Page bodies; keep the toggle user-disableable.
- [SSRF can arise through redirects, DNS rebinding, IPv6, proxies or unusual URL syntax] → Pin validated public IPs per hop, deny non-global addresses and unsupported ports, test DNS rebinding/redirect chains, and fail closed if the active proxy/network path cannot preserve these checks.
- [HTML may contain prompt injection or misleading claims] → Treat extracted text as untrusted, never grant content authority, and validate all tools/citations against server-owned state. This does not guarantee factual correctness.
- [Snippet storage can retain copyrighted or later-deleted content] → Store only bounded cited excerpts, provide source deletion with a content-free tombstone, never store full pages, and preserve saved Pages only as explicit user-owned copies.
- [Direct report Page creation changes current Governance semantics] → The full Research and Governance requirement deltas are included; the user must review this change before Apply.
- [Existing report save logic currently requires an Editing Run] → Replace only the save-as-new-note route, retain ordinary Editing proposals unchanged, and add transaction/CAS tests for Page creation.
- [V2 manual acceptance is not evidenced yet] → Block RSA-02 Apply until V2 is explicitly accepted and its authorized archive is complete.

## Open Questions

None. The report preview is read-only; title and destination can be changed before confirmation. This matches the requested preview-and-create flow and avoids introducing an editor or a second draft/save lifecycle.
