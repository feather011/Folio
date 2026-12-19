# Design

## Context

See [proposal.md](proposal.md) for motivation and scope. This design is based on the checked-in Folio code at `02767f6` plus the current uncommitted, unrelated files `AGENTS.md`, `frontend/.local-evidence-proposal-results/`, and `frontend/pnpm-lock.yaml`. This Propose does not edit those files or production code.

### Folio baseline

- `frontend/src/page-editor.tsx` uses `workspaceNoteSchema` and `BlockNoteView` for read and edit. It captures `editor.blocksToMarkdownLossy()` and `editor.getSelectedText()` as transient inputs, writes local drafts to IndexedDB before save, and sends the full BlockNote document with the integer current version. Selection capture is text-only today; there is no stable block/range anchor passed to Editing.
- `backend/folio/knowledge.py` defines the shared `BlockPayload` transport shape (`extra="allow"`). `backend/folio/knowledge_tree.py` stores immutable `PageRevisionRow.blocks`; `save_page` applies version CAS, creates a new immutable revision, maintains internal-link rows, and records a Retrieval page intent in the same transaction.
- `backend/folio/proposal_domain.py` and `proposal_service.py` store a complete candidate document for one existing Page and an exact base Revision. Successful-Turn persistence validates complete formal source dependencies. Acceptance locks the Proposal and target, requires the base Revision still be current, then calls the Knowledge revision append path in the same transaction. Current review in `frontend/src/proposal-review.tsx` shows a structural diff but also renders whole documents as raw JSON in `<pre>`.
- `backend/folio/agent_runtime/tool_adapter.py` can submit an entire `create_page_proposal_candidate` with a target Page, base Revision, full blocks, formal source IDs and rationale. It has no typed local-edit operation contract. `ToolRegistry` currently rejects public web tools outside Research mode. The Editing toolset exposes reading, keyword search, and Proposal capability according to mode policy.
- `backend/folio/agent_runtime/source_ledger.py`, `research_strategy.py`, `research_tools.py`, and `web_research.py` already provide verified source identities, internal and public search/read, evidence eligibility, and bounded iterative Research behavior. The normal Run Manager owns budgets, cancellation, authorization refresh and atomic successful-Turn persistence.
- Run `Evidence` and `Citation` rows are Session/Turn-bound (`backend/folio/evidence_models.py`). They cannot alone preserve citations in an accepted Page after Session deletion. A Page Revision therefore needs document-owned source references plus a stable external-source identity/tombstone independent of the Session, so transcript cleanup and explicit source deletion have different effects.
- `frontend/src/session-panel.tsx` renders assistant-ui messages and real tool activity. It is not currently a BlockNote renderer. `frontend/src/page-link-schema.tsx` adds a Folio Page link inline node; `frontend/src/editor-schema.tsx` adds a callout block.

## Rich-content support matrix

Status means verified from Folio schema, conversion code, or an existing use path, not an assumption that every surface renders identically.

| Content | BlockNote / Revision | Reading and editing | Proposal / chat today | Markdown import/export | Search / Retrieval text |
|---|---|---|---|---|---|
| Paragraphs, headings H1–H6, quote, divider | Native default blocks; JSON Revision | Shared BlockNote renderer | Proposal currently JSON diff/pre; chat is assistant-ui message parts | Import allowlist and exporter support ordinary Markdown forms | Text extracted; headings contribute section context to Retrieval |
| Bold, italic, strike, inline code, links | Native inline content; custom `folioPageLink` adds stable Page ID and title snapshot | BlockNote; internal link resolves to current Page label when available | Proposal JSON exposes details, not rendered semantics; chat links use its message renderer | Basic Markdown styles/links round-trip; non-Markdown styles may warn/degrade | Inline text, internal-link snapshot/current title and table cells are extracted |
| Bulleted, numbered, nested and checklist items | Native default blocks and recursive children | BlockNote | Proposal raw structure; chat Markdown | Import supports list/checklist types; nested/list attributes need explicit round-trip tests | Text is recursively extracted; list semantics are not a separate Retrieval field |
| Basic tables | Native table content with rows/cells | BlockNote | Proposal JSON only today | Import validates rectangular rows; export supports tables; complex attributes and cell features are not guaranteed lossless | Cell text is extracted and chunked row-wise with header context |
| Code block and language | Native `codeBlock` and language property | V1 will configure the locked `@blocknote/code-block` extension and the same language/highlight contract for reading and editing | Proposal uses the shared read-only BlockNote renderer; chat uses its Markdown code renderer with matching language and highlighting | Fenced code import/export; language label can be retained | Code text is extracted as text with source locators |
| Images, audio, video, files | Native media block shapes can be stored in JSON; no Folio attachment storage/upload contract was found | BlockNote can render media references; local ownership/persistence is not guaranteed | Proposal JSON; chat attachments are not shared document nodes | Export warns and emits a description or external link; binary attachments are not packaged | Caption and file name are indexed; binary contents are not |
| LaTeX math, Mermaid | V1 adds BlockNote-compatible inline/block math nodes and a Mermaid block node | Math uses the BlockNote math extension; Mermaid uses a Folio-owned BlockNote spec backed by Mermaid | Proposal preview reuses the same renderer; chat renders supported math/diagram fences as safe read-only content | Markdown conversion preserves supported source with explicit warnings where syntax/features cannot round-trip | Index source and visible labels as text; do not treat rendered SVG as source text |
| Folio callout and Page reference | Custom `folioCallout` block and `folioPageLink` inline node | Rendered by BlockNote extensions | Proposal raw JSON; chat does not share BlockNote schema | Callout downgrades to quote; Page references become relative links or readable unavailable text with warnings | Page reference title is included; callout text is traversed |
| Evidence/Citation anchor | Run Citation exists as structured message data, not a BlockNote citation node | Citation details appear in Agent message UI | Candidate document has no durable citation node/reference contract today | No portable stable citation anchor today | No document-citation extraction today |

V1 adds rendered math, Mermaid diagrams, and highlighted code across reading, editing, Proposal preview, and chat while keeping BlockNote JSON canonical. `@blocknote/math-block@0.57.0` and `@blocknote/code-block@0.57.0` match the repository's BlockNote 0.57 line; package metadata reports MPL-2.0 and the math extension depends on KaTeX. Mermaid 11.12.2 is MIT. The available `blocknote-mermaid@1.0.1` is also MIT but peers against BlockNote 0.44.2 and Mantine, so it is not a compatible drop-in for Folio's 0.57/Shadcn setup; implement a narrow custom BlockNote block spec and renderer instead. Before Apply, verify the exact transitive lockfile, license notices, SSR/build behavior and security configuration. Mermaid rendering must use `securityLevel: 'strict'`, disable auto-run/click interactions and author-controlled config directives, bound diagram source/complexity, and sanitize or isolate rendered SVG before display. Math parsing must not execute arbitrary HTML/TeX commands; render only the supported KaTeX grammar and handle parse errors as visible source with an error state. Markdown conversion remains an interoperability boundary with explicit warnings, not the canonical representation.

## Goals / Non-Goals

**Goals:**

- Turn editor intent into anchored, validated candidate changes without writing Knowledge.
- Reuse the existing Agent Runtime, Research strategy, Tool Gateway, SourceLedger, Evidence/Citation, Proposal and Knowledge transaction boundaries.
- Keep generated text, facts and citations traceable through preview and accepted Revision.
- Give the user a faithful semantic preview across the document and Agent surfaces.

**Non-Goals:**

- A new Agent loop, a Research sub-Agent, a separate Reviewer Agent, auto-merge, multi-Page Proposal, or direct Agent write tool.
- A complete collaborative editing system or live cross-device operational transform.
- A new attachment storage service, arbitrary HTML, external script execution, or lossless Markdown for unsupported content.
- Changes to existing Page Revision history semantics or Retrieval current-version policy.

## Decisions

### 1. One Editing Run, with task-sensitive research

The Editing mode continues through the current Run Manager and Pydantic AI Core loop. A lightweight intent classifier selects one of: local edit, continuation, full-page rewrite, new-document generation. A simple edit may go straight to a candidate. A fact-dependent or complex request uses the shared ResearchState/Research strategy inside that same Run: create a requested-structure checklist, retrieve/read, mark evidence gaps, and search targeted gaps until sufficient or bounded stop. It is not a second agent or persistent research job.

Each external/model/tool step remains inside existing Runtime request, token, duration, cancellation, authorization and source-ledger checks. The semantic quality check is a bounded final self-review in the same Run, not a new reviewer process. Deterministic schema, source, operation and CAS checks remain authoritative.

**Alternative considered:** always use the full Research loop. Rejected because it adds latency and search for simple wording edits. A separate Research Agent was also rejected because it duplicates the current Runtime and makes cancellation/budget/provenance harder to share.

### 2. Anchors are bound to immutable Revision and structure

At admission the Run freezes two distinct grants: a single editable target `{page_id, revision_id}` and a read-only source scope. Search/read scope never grants edit permission. The frontend captures `{page_id, revision_id, block_id, block_path, selection_start_cp, selection_end_cp, selected_text_hash}` for text selection; cursor mode captures a stable insertion point. The UI converts browser UTF-16 offsets to Unicode code-point offsets and carries a path-qualified anchor. A cross-block selection is represented as an ordered set of block/path/range segments with the exact selected rich-text snapshot/hash, not as a flattened text string. The server validates every segment against the frozen target Revision, checks range boundaries and schema marks, and refuses operations that cross the target boundary or touch a source-only Page. Duplicate/ambiguous IDs, stale paths, hashes or invalid Unicode boundaries fail closed. If the target has unsaved IndexedDB changes, the user must save or discard them before launching AI edit/continuation; the local draft is never silently uploaded as a server Revision, overwritten, or cleared by Editing.

The model returns a small, typed operation language, not generic JSON Patch and not a database write. Initial operation kinds are:

- `replace_inline_range`: replace an exact code-point range with validated inline content while preserving unaffected marks.
- `insert_blocks`: insert validated BlockNote blocks at a captured cursor or before/after an exact block anchor.
- `replace_block`: replace one exact anchored block.
- `delete_block`: delete one exact anchored block.
- `replace_document`: full replacement allowed only for full-document rewrite/new-document generation.

Every operation targets the original immutable base and has an expected-text/block precondition. Operations run in order against a deep copy, reject overlapping/conflicting anchors, and produce a complete validated BlockNote body. This candidate is then passed to the existing Proposal path for an existing Page. The operation log is diagnostic/preview input, not a second write protocol; durable state remains the full candidate document and existing Proposal lifecycle.

**Alternative considered:** ask the model to return full Markdown and convert to BlockNote. Rejected for local edits because Markdown loses custom Page links, media props, formatting marks, table attrs and block identity. It remains acceptable as an explicit interoperability conversion with warnings, not as the canonical edit protocol.

### 3. Proposal review remains whole-page and CAS-protected

Proposal creation and acceptance reuse `ProposalPersistenceService` and `ProposalApplicationService`; there is no separate patch-acceptance endpoint. The preview shows base and candidate through the same read-only BlockNote renderer, with a structural summary keyed by stable block paths/IDs. When IDs are ambiguous, the preview shows an explicit full-document before/after comparison. Citation/reference changes are first-class changes. The user accepts/rejects the whole candidate; an accepted current candidate appends exactly one immutable Revision and Retrieval intent. If the target editor has an unsaved IndexedDB draft, the UI asks the user to save or discard it before starting an AI edit or accepting a Proposal; it never silently sends, replaces, or clears that draft. A draft changed in another tab remains protected by existing conflict handling and server Revision CAS.

**Alternative considered:** apply each operation directly in the live editor. Rejected because it mutates the user's working document before review and bypasses the already tested Proposal, Revision, and Retrieval transaction.

### 4. New Page generation uses a user-authorized create flow

The existing Proposal domain intentionally only targets an existing Page. New-document generation therefore produces a Run-bound staged draft with BlockNote body and source manifest, separate from formal Knowledge. A stable `draft_id` lets the authenticated UI re-fetch the preview after refresh. The user previews it, chooses a Folder/root and confirms; the Knowledge application-service action revalidates destination and all source references, then creates Page, initial Revision, citation references and Retrieval intent in one transaction. The create request is bound to `(owner, workspace, session, run, draft_id, request_id)` and a canonical fingerprint of title, destination, content hash and source-reference set. It reuses the idempotency and transactional source-revalidation pattern of `ResearchReportSaveService` (`research_report_saves`), without reusing report-specific persistence semantics. Concurrent or response-lost replay with the same request and fingerprint returns the original Page ID; same request ID with different parameters conflicts. Cancellation atomically closes the staged draft and clears candidate content without creating a Page; terminal cancellation cannot later be replayed into creation. If a source or destination is deleted/revoked before confirmation, create nothing and retain an actionable non-disclosing failure state. Successful creation clears the staged body but retains a non-content idempotency tombstone for safe replay. An unconfirmed draft expires according to a bounded retention policy. This is not an Agent write or Proposal, and explicit user confirmation is required even if the Run succeeded.

**Alternative considered:** expand Proposal to target a not-yet-existing Page. Rejected for V1 because it mixes review of a candidate change to existing Knowledge with creation lifecycle/identity. Reuse the already accepted user-confirmed Research report Page creation pattern instead.

### 5. Materialize document source references separately from Run Evidence

The source authorizations and candidate provenance stay in the successful Turn/Proposal path. On acceptance/create, a narrow immutable Page-Revision-owned reference record stores stable `DocumentCitationId` and source identity/locator (formal Page/Revision and optional Block/span; external stable source identity). Internal references store identity/locator only and never duplicate internal note text. External references retain only the minimum attribution needed for the saved document: canonical URL, display title, capture time and the short excerpt actually cited, never complete HTML or page text. These document references are distinct from Run Evidence and have no Knowledge FK that could block source deletion. A stable ExternalSourceIdentity/tombstone is separate from the Session-bound Web Read Evidence row: Session deletion removes the chat's Run Evidence/transcript but leaves Page-Revision-owned attribution intact. Explicit user deletion updates the stable identity and clears retained URL/title/excerpt content in the same transaction; all referencing documents then show “source unavailable”. The tombstone preserves only the opaque identity needed to render that state, with no deleted source metadata or content. Internal source resolution always re-checks current owner authorization and lifecycle; a trashed/deleted/revoked source is unavailable with no restricted metadata. The Page Revision JSON includes stable citation anchors; the reference relation resolves details. Existing Turn citations remain Turn-bound and are not repurposed as the document identity.

Knowledge's `_append_page_revision`/create transaction is the materialization boundary. Proposal acceptance must write the new Revision, its source references, accepted Proposal state, internal link maintenance, and Retrieval intent atomically. New Page confirmation similarly writes Page, initial Revision, source references and Retrieval intent atomically. Existing historical Revisions are not rewritten. Ordinary edits preserve citation nodes/references not explicitly removed from the candidate. Restoring a historical Revision creates a new Revision that carries that historical Revision's citation anchors and reference identities. Explicit source deletion and reference resolution coordinate through the source row/tombstone transaction so a concurrent save cannot reintroduce a source that has already been deleted. Migration adds the reference schema without rewriting prior Page bodies; SQLite-to-PostgreSQL migration carries the new relation.

### 6. Rich content is BlockNote-first; chat is a structured projection

`workspaceNoteSchema` is the canonical stored authoring format. Reading, editing, and Proposal preview share the same BlockNote schema and math/Mermaid/code renderers. Agent chat keeps assistant-ui but uses a Folio-owned Markdown/citation renderer with the equivalent math, Mermaid and highlighted-code capabilities; it does not embed an editable BlockNote editor in messages. Unknown or executable HTML is rejected by candidate validation.

Format levels for V1:

1. **Native round-trip:** paragraphs, H1–H6, quotes, dividers, bold/italic/strike/code, external links, bullet/ordered lists, checklist, basic tables, code block text/language, Folio Page links and callouts.
2. **Preserve/render where present, but not a portable asset contract:** image/audio/video/file nodes with approved URLs/metadata. Do not claim file bytes or local attachments are packaged. Preserve block props when an edit does not target them.
3. **Rendered in V1:** inline and block LaTeX math, Mermaid diagrams and syntax-highlighted code. Malformed or over-budget input remains visible as source with a clear render error; it is never silently dropped. Mermaid output is inert and sanitized.

Markdown import/export reports known downgrades; import remains user-confirmed. Retrieval extraction includes visible inline text, headings, table cells, code, media captions/file names, Page-reference labels and citation labels. Math source and Mermaid source are indexed as source text plus any explicit plain-text labels; generated SVG is not indexed as semantic text. No attachment bytes are indexed.

**Alternative considered:** introduce an all-purpose HTML document representation. Rejected because it conflicts with BlockNote as canonical storage and increases sanitization/XSS and migration risk. A third-party Mermaid BlockNote extension was evaluated but rejected because its peer dependencies target BlockNote 0.44/Mantine while Folio is on BlockNote 0.57/Shadcn; use a narrow custom block spec instead.

### 7. Editing web search defaults on

Editing web research is enabled by default, with an explicit per-Run switch to disable it. The Run admission policy freezes the choice. When enabled, the model may choose not to search; when disabled, neither web tool is registered or reachable through fallback. Enabled requests retain RSA-02 data minimization: queries are derived from the user's research need and exclude internal Page excerpts, credentials, and sensitive configuration. The disclosure makes clear that this reduces exposure but is not an absolute data-leak prevention guarantee.

### 8. Quality control has deterministic and semantic layers

Before preview, deterministic checks validate:

- BlockNote structure, allowed block/inline types, tree depth/count/body size, safe link protocols and citation anchor membership.
- operation preconditions, unique/path-qualified target, exact source Revision, offset boundaries, text hash, overlap and stable result serialization.
- all required source IDs map to server-verified SourceLedger/Evidence/Citation entries and remain eligible at persistence.
- completion checklist created from user requirements; required heading/section presence and structural constraints are machine-checked where expressible.
- valid internal Page targets and no unsupported executable HTML.
- all operation targets are within the single frozen editable Page; source Pages are read-only, and cross-block selection segments map exactly to the captured base Revision.

For complex factual generation, the Run displays its concise plan and automatically continues without waiting for a separate confirmation step. A bounded same-Run semantic self-check reviews user requirement coverage, factual support per claim, source conflicts, logical flow and rich-format intent. Its findings are labeled as model assessment; unsupported/conflicting claims are surfaced, not silently repaired. Deterministic checks prove structure, size, identity, authorization, citation existence and transaction state only; neither a model self-check nor a valid Citation proves a claim factually correct. When evidence is insufficient, the result must say so, and the user remains the final reviewer. The Run may perform a bounded correction/research iteration if budget permits; otherwise the preview clearly shows gaps. It cannot create/accept a Proposal.

Acceptance measures should include exact edit preservation (untouched blocks stable), selected-range change correctness, operation rejection rate for stale anchors, citation resolution rate, requirement coverage, no unsupported citation claims, formatting round-trip fixtures, stale Proposal rejection, and the invariant that Knowledge changes only after user action.

## Architecture and calls

```mermaid
flowchart LR
  Editor[BlockNote editor] --> Intent[Edit intent + stable anchor]
  UI[Session panel / Agent composer] --> Run[Run Manager + Core loop]
  Intent --> Run
  Run --> Gateway[Tool Gateway + frozen policy]
  Gateway --> Knowledge[Knowledge browse/read]
  Gateway --> Retrieval[Keyword / semantic Retrieval]
  Gateway --> Web[Web Search / Web Read when enabled]
  Retrieval --> Ledger[Run SourceLedger]
  Knowledge --> Ledger
  Web --> Ledger
  Run --> Strategy[Editing intent strategy]
  Strategy --> Op[Typed edit operations]
  Op --> Apply[Deterministic operation applier]
  Apply --> Candidate[Validated complete BlockNote candidate]
  Candidate --> Proposal[Existing Proposal successful-Turn persistence]
  Proposal --> Preview[Shared BlockNote preview + structural diff]
  Preview -->|Accept whole| KnowledgeWrite[Knowledge CAS revision service]
  Preview -->|Reject| Proposal
  KnowledgeWrite --> Revision[Immutable Page Revision + retrieval intent]
  Ledger --> Sources[Verified source refs]
  Sources --> Revision
  Candidate -->|New document| NewDraft[Transient generated draft]
  NewDraft -->|Preview + destination + confirm| KnowledgeWrite
```

### Existing and proposed code boundaries

| Responsibility | Current source | Editing addition (proposal only) |
|---|---|---|
| Editor target/selection | `frontend/src/page-editor.tsx` | Build stable anchor from BlockNote selection/cursor and bind to Page Revision |
| Canonical schema | `frontend/src/editor-schema.tsx`, `page-link-schema.tsx` | Add matching math/code extensions, custom Mermaid block and citation inline node; versioned server validation |
| Run/tool policy | `backend/folio/agent_runtime/tool_registry.py`, `runtime_service.py` | Editing policy switch for optional web tools, task-sensitive strategy and operation candidate tool |
| Trusted sources | `agent_runtime/source_ledger.py`, `research_strategy.py`, `research_tools.py`, `web_research.py` | Feed formal/external source references into Editing candidate manifest |
| Candidate and Review | `proposal_domain.py`, `proposal_service.py`, `frontend/src/proposal-review.tsx`, `proposal-diff.ts` | Candidate builder applies ops; semantic rendered diff; provenance bridge to Page Revision |
| Formal writes | `knowledge_tree.py` | Reuse existing append/create UoW; atomically attach revision citation refs |
| Retrieval | `retrieval_chunker.py`, `page_search.py`, `retrieval_store.py` | Extract visible citation labels and preserve existing structure-aware source mapping |
| Chat | `frontend/src/session-panel.tsx`, `agent-stream.ts`, assistant-ui | Render markdown, structured activity/Citations and Proposal cards without raw JSON or fake status |

## Simple-edit sequence

```mermaid
sequenceDiagram
  actor U as User
  participant E as BlockNote editor
  participant R as Run Manager/Core
  participant T as Tool Gateway
  participant A as Operation applier
  participant P as Proposal service
  participant K as Knowledge service
  U->>E: Select text / place cursor / request edit
  E->>R: Intent + exact Page/Revision + stable anchor
  R->>T: Register only frozen, approved tools
  T-->>R: Read/search results with verified source IDs
  R->>R: Model emits bounded typed operations
  R->>A: Operations + immutable base body
  A->>A: Verify anchor/hash/range; apply to copy; validate full body
  A-->>R: Complete candidate + source manifest
  R->>P: Persist candidate with successful Turn transaction
  P-->>U: Rendered Proposal preview
  U->>P: Accept whole candidate
  P->>K: Verify exact current base and sources; append Revision
  K-->>U: New Revision and refreshed document view
```

## Complex generation sequence

1. Admission freezes Page/base Revision or `new-document` intent, a single editable target (or no target for creation), read-only source scope, web switch, and all Runtime budgets. Dirty local drafts block edit admission until saved or discarded.
2. Editing classifies factual/complex work. For complex work, it produces a concise research outline and coverage checklist, displays it, then automatically continues in the same Run. The user may cancel the Run but there is no indefinite plan-approval wait state.
3. Existing ResearchState strategy searches and reads using the registered tools. Each source is registered through SourceLedger; the model cannot invent source IDs. Missing dimensions lead to targeted searches, bounded by existing budgets.
4. The model generates typed operations for existing local edits, or Markdown plus a Citation manifest for full-document/section generation. A deterministic server converter parses the Markdown AST into BlockNote and replaces only validated Citation markers with server-generated stable Citation IDs. For long documents, bounded Markdown sections are assembled in memory, converted and validated as one complete candidate, then reviewed as a whole. This is ordinary Core tool/model execution under the existing 12/24 request limits and existing token/time/cancel budgets, not a second Agent loop, scheduler, or Reviewer Agent. Partial state is discarded on cancellation/failure; no section is independently accepted or written.
5. Existing Page: persist one complete Proposal with exact base Revision and complete dependencies alongside successful Turn, then show a rendered diff. New Page: return a transient draft; user previews, chooses destination and confirms a Knowledge create action.
6. On user acceptance/confirmation, revalidate target/destination and dependencies; atomically write the immutable Revision/initial Page, document citation references and Retrieval intent. No auto-merge.

## Research and citation data flow

- Internal keyword/semantic searches keep their current independent registration flags and exact current-index contract. Explicit `@` scope is frozen and never widened. Full Page reads use the frozen Revision through Knowledge services.
- Web tools are the existing RSA-02 tools only. If Editing Web is enabled, queries are minimized and do not send internal note text; full HTML bodies remain in memory/Run-scoped source data subject to existing retention rules.
- SourceLedger is authoritative. Model-provided IDs are validated against it. For accepted document content, Citation anchors refer to stable DocumentCitation IDs in the BlockNote body; immutable Page Revision relations carry source identities/locators, not the full internal body and not index IDs. External document references retain only minimal metadata and the short cited excerpt; explicit source deletion tombstones the identity and clears stored URL/title/excerpt, leaving historical anchors visibly unavailable.
- The Resolver checks current owner authorization and source lifecycle. Internal source resolution returns the captured Revision, never latest substitution. Removed public source/expired Run source and revoked Knowledge are shown unavailable without leaking detail.
- A saved document owns its content and document-owned attribution. Deleting its originating Session deletes the transcript and Run Evidence but does not delete the Page or its minimally retained external citation metadata/excerpt. Explicit user deletion of a source is separate and atomically tombstones that source identity, causing historical citations to show unavailable without changing the saved document body. Internal source references never bypass current authorization or lifecycle checks.

## Model generation protocol and canonical document format

BlockNote JSON remains the only persisted document representation. It is produced after model generation by the server; it is not a model-facing contract. Markdown is an input syntax for generated full documents and generated sections only. Existing Pages are never implicitly converted: selection edits, cursor continuation, and bounded local operations continue to apply to a deep copy of the exact frozen Revision, preserving untouched BlockNote nodes and the current anchor/hash/range checks.

The model-facing contract contains a bounded Markdown body and a separate Citation manifest. Each manifest item has a unique short marker, verified Run source IDs, and exact external quotes when applicable. It does not accept model-created Block IDs, `folioCitation` JSON, or persistent DocumentCitation IDs. Conversion walks a Markdown AST (never rendered HTML), builds only the allowlisted Folio BlockNote nodes, generates unique Block IDs, and binds each visible marker to a server-generated stable Citation ID. Every marker must map to exactly one manifest item, every manifest item must be used, all source IDs must exist in SourceLedger and meet the current evidence/retention rules, and every external quote must exactly match the corresponding Web Read excerpt. Unknown, malformed, duplicate, unbound, or forged citation markers reject the entire candidate before it reaches the Run candidate state.

Use a mature parser's AST interface rather than rendering Markdown to HTML or writing a Markdown parser. The converter maps supported headings, paragraphs, emphasis, lists/nested lists, checklists, quotes, links, tables, code fences/language, inline/block LaTeX, Mermaid fences, and Folio Citation markers. Raw HTML is disabled and rejected; unsafe URL schemes, images/attachments, unknown nodes, excessive nesting, oversized input, and unsupported constructs fail closed with bounded structural feedback. Converter output is passed through the existing `validate_generated_document`, SourceLedger checks, candidate assembly, Proposal/new-Page persistence and source revalidation. Markdown Citation markers are a transient generation syntax and never become the stored Citation identity.

The selected parser is `mistune==3.4.0` using its AST renderer and only the table, task-list, math, and strikethrough plugins. The package is BSD-3-Clause, supports Python 3.12, and provides a mature v3 AST API. The implementation uses the AST output only—never Mistune's HTML renderer—so parser-generated HTML cannot enter a candidate. The exact dependency is pinned in `pyproject.toml`/`uv.lock`; its license notice is retained with the backend dependency notices.

Markdown import/export remains a separate user-facing interoperability flow. This generation path does not round-trip or rewrite existing stored documents. Basic tables and supported rich structures retain their semantics; unsupported Markdown attributes and Folio-specific structures are rejected or reported instead of silently flattened. Existing display/markdown conversion fixtures are reused and extended to assert server/frontend format parity.

## Migration and rollout

- Add schema support for immutable Revision-owned citation references and Proposal/source links with a single Alembic head. Do not rewrite prior Page Revision JSON; old documents remain valid without citation nodes.
- Extend both SQLite and PostgreSQL migrations and the offline SQLite-to-PostgreSQL migrator. Preserve existing revisions and existing Session-bound evidence; new page-reference rows are optional.
- Deploy backend validation and resolver before exposing citation nodes in editors/preview. Older clients that do not recognize the inline node must not silently save it; server schema/version validation must reject unsupported re-save or provide a read-only fallback.
- Rollback before any citation-bearing Revision is created can remove the feature code/migration. After such Revisions exist, rollback must retain their JSON node and reference rows; removing the node schema would be a lossy rollback and is not supported.

## Risks / Trade-offs

- [Operation anchors can drift or be ambiguous] → bind to exact Revision and block path/hash; reject rather than guess; test duplicate IDs and Unicode offsets.
- [Existing permissive `BlockPayload` accepts arbitrary shapes] → add canonical, versioned BlockNote validation before Proposal/Knowledge write without rejecting readable historical unknown content on read.
- [Proposal JSON preview hides formatting] → use shared BlockNote read-only renderer and keep structural diff as a companion, not the only visualization.
- [Markdown cannot preserve media/callout/custom citations completely] → specific import/export warnings and round-trip fixtures; canonical storage remains BlockNote JSON.
- [Run-scoped Evidence disappears with Session] → document-owned reference records retain only source identity/link and cited excerpt; explicit source deletion removes the excerpt and leaves a stable unavailable tombstone.
- [Web default can expose user queries to a provider] → show an enabled-by-default per-Run switch, freeze it at admission, minimize queries, and register no provider tool when disabled; this is exposure reduction, not an absolute leak guarantee.
- [Model self-review is not independent fact verification] → label it as model assessment, enforce source identity deterministically, show conflict/gap, and require whole-candidate user review; never claim factual correctness is guaranteed.
- [Citation nodes make old clients risky] → schema version/fallback and API validation; never silently drop unknown nodes.
- [Long-document section output can become inconsistent] → retain one in-memory build state, validate/review only the assembled complete document, and discard all partial work on failure/cancellation.
- [New-document confirmation can be retried after response loss] → request-id plus canonical parameter fingerprint, unique constraint, source/destination revalidation, same-result replay and a content-free tombstone after success/cancel.

## Package and renderer references

- BlockNote math extension documents inline and block LaTeX rendering via KaTeX and schema extension: https://www.blocknotejs.org/docs/features/blocks/math
- BlockNote code-block docs describe opt-in syntax highlighting through `@blocknote/code-block` and Shiki: https://www.blocknotejs.org/docs/features/blocks/code-blocks
- BlockNote custom Block specs are the supported extension point used for the Folio-owned Mermaid node: https://www.blocknotejs.org/docs/features/custom-schemas/custom-blocks
- Mermaid documents `securityLevel: 'strict'` as escaping HTML and disabling click functionality, and documents sandboxing/security guidance: https://mermaid.js.org/config/usage and https://mermaid.js.org/community/security.html
- Package metadata was checked for `@blocknote/math-block@0.57.0`, `@blocknote/code-block@0.57.0`, `mermaid@11.12.2`, and `blocknote-mermaid@1.0.1`. The first two match Folio's locked BlockNote version and report MPL-2.0; Mermaid reports MIT; the third-party BlockNote Mermaid package reports MIT but peers on BlockNote 0.44/Mantine and is rejected for incompatibility.

## Review closure

The four product decisions have been confirmed: Editing web is on by default with a per-Run opt-out; complex plans display and auto-continue; accepted document citations survive Session deletion using minimal attribution but explicit source deletion makes them unavailable; new documents use preview, destination selection and explicit direct-create confirmation without a Proposal. No product decision remains open in this Change. Apply must still verify the exact locked dependency/license tree, renderer security settings, migration behavior, idempotency constraints and the available Knowledge write-service hooks against the then-current repository.
