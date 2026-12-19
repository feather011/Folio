# Editing Agent Specification

## Purpose

Defines safe, research-aware document editing and creation in Folio while keeping formal Knowledge writes behind explicit user review or confirmation.

## ADDED Requirements

### Requirement: Edit a frozen document target without mutating Knowledge
An Editing action SHALL bind to one editable Page and immutable base Revision, separate from its read-only source scope. Model output SHALL be typed operations or a whole-document replacement, applied deterministically to a copy. Formal Knowledge remains unchanged until user acceptance.

#### Scenario: Apply a local edit to a selected range
- **WHEN** a user selects text in an active Page and asks Editing to revise it
- **THEN** the Run receives the exact base Page/Revision, a stable block/path anchor, the selected text and its verified locator, and the resulting operation is applied only to an in-memory copy

#### Scenario: Preserve concurrent editor changes
- **WHEN** the editor draft or server Revision changes after the action's base was captured
- **THEN** the generated candidate remains bound to the captured base, does not replace the editor draft, and cannot be accepted against a different current Revision

#### Scenario: Reject an invalid or ambiguous operation
- **WHEN** an operation targets a missing or ambiguous block, its expected text does not match, its range is invalid, or its operation sequence cannot be applied deterministically
- **THEN** Folio rejects that operation set and creates no Proposal

#### Scenario: Keep source access read-only
- **WHEN** a Run can read a referenced Page in its frozen source scope
- **THEN** operations targeting that source Page are rejected unless it is also the single separately authorized edit target

#### Scenario: Validate a cross-block Unicode selection
- **WHEN** a selection spans multiple blocks and includes supplementary Unicode characters or rich-text marks
- **THEN** the client sends ordered path-qualified segments with code-point ranges and exact base text, and the server validates each segment and applies only the captured selection while preserving unaffected content/marks

#### Scenario: Protect a dirty local draft
- **WHEN** an Editing action or Proposal acceptance is requested while the target Page has an unsaved local draft
- **THEN** Folio asks the user to save or discard first and does not send, replace, or clear that IndexedDB draft

#### Scenario: Continue writing at a captured cursor
- **WHEN** a user requests continuation at a cursor in an active Page
- **THEN** Folio captures a stable insertion anchor against the base Revision and inserts generated blocks at that anchor in the candidate copy without changing formal content

#### Scenario: Rewrite the whole document
- **WHEN** a user requests a full-document rewrite
- **THEN** the generated complete BlockNote document is validated against the base Revision and presented as one whole-page candidate

### Requirement: Use the existing whole-page Proposal review for existing Pages
A completed candidate for an existing Page SHALL be persisted only with its successful Run and complete provenance. The user SHALL review and accept or reject the whole candidate. Acceptance SHALL require the exact base Revision still to be current and all recorded source dependencies available and authorized. Acceptance SHALL create a new immutable Revision through the Knowledge write service; rejection SHALL leave Knowledge unchanged. Editing SHALL NOT auto-merge a stale candidate.

#### Scenario: Review a rich document candidate
- **WHEN** an eligible Editing Run completes a candidate for an existing Page
- **THEN** the Proposal review renders the base and candidate with the shared BlockNote renderer and exposes structural changes without hiding rich-content or citation changes

#### Scenario: Accept only the exact base
- **WHEN** the user accepts a pending candidate whose target has changed since generation
- **THEN** Folio refuses application, preserves the current Page, and asks for a new Editing action

#### Scenario: Preserve source dependencies during review
- **WHEN** a candidate depends on internal or external research sources
- **THEN** Folio records the complete verified source/citation dependencies separately from optional visible citations and revalidates them at preview and acceptance

#### Scenario: Reject a candidate
- **WHEN** the user rejects a pending Editing Proposal
- **THEN** the candidate is cleared according to Proposal lifecycle rules and the formal Page Revision remains unchanged

### Requirement: Create a new Page only after explicit user confirmation
New-Page generation SHALL produce a Run-bound draft outside formal Knowledge. The user previews it, chooses an authorized destination, and explicitly confirms direct creation through the Knowledge service; this flow is not a Proposal or another Editing Run. Staging is refreshable, cancellable, and bounded by retention. Creation revalidates destination and sources transactionally and uses parameter-bound idempotency.

#### Scenario: Cancel generated Page creation
- **WHEN** the user closes or cancels the preview before confirming a destination
- **THEN** no Page, Revision, Citation reference, or Retrieval intent is created

#### Scenario: Restore preview after refresh
- **WHEN** the user refreshes or reopens the authorized Session before confirming creation
- **THEN** Folio retrieves the same staged draft by its stable draft identity and renders its preview without creating a Page

#### Scenario: Confirm generated Page creation
- **WHEN** the user previews a complete generated document, chooses an authorized destination, and confirms
- **THEN** Folio revalidates all source dependencies and creates one Page with its initial Revision and eligible source references through one Knowledge write transaction

#### Scenario: Destination or source becomes unavailable
- **WHEN** the chosen Folder becomes unavailable or a required source is deleted, revoked, or removed before confirmation
- **THEN** Folio creates nothing and returns a non-disclosing actionable error

#### Scenario: Replay a confirmed create after response loss
- **WHEN** the same owner retries the same create request and canonical parameters after the response was lost
- **THEN** Folio returns the original created Page and does not create another Page, Revision, citation reference, or Retrieval intent

#### Scenario: Reject idempotency-key parameter substitution
- **WHEN** a request ID is reused with a different title, destination, body hash, or source-reference set
- **THEN** Folio returns a conflict and creates no additional Page

#### Scenario: Do not confirm a cancelled or expired draft
- **WHEN** a user attempts confirmation after cancelling or after the staged draft expires
- **THEN** Folio refuses creation; no Page or Retrieval intent is written

#### Scenario: Do not recreate a later-deleted Page on replay
- **WHEN** a previously successful creation request is retried after its created Page has been permanently deleted
- **THEN** Folio returns the content-free tombstone/unavailable result and never creates a replacement Page

### Requirement: Reuse research capabilities according to the editing task
Editing SHALL reuse the existing Run Manager, Tool Gateway, Retrieval, Research strategy, SourceLedger, Evidence and Citation contracts. Web is on by default with a frozen per-Run opt-out. Fact-dependent work uses the same Run's research capabilities and budgets. Complex plans auto-continue; long documents are assembled and reviewed as one candidate, without a second Agent loop, scheduler, or independently accepted section.

#### Scenario: Make a simple language edit
- **WHEN** a request is a wording-only edit and does not require factual research
- **THEN** Editing may produce a candidate without invoking search tools

#### Scenario: Gather facts for a factual edit
- **WHEN** a request depends on facts not supplied by the user or current target document
- **THEN** the Run uses only currently registered and authorized internal or enabled public research tools and records returned sources in SourceLedger

#### Scenario: Disable web research for one Run
- **WHEN** the user turns off web research before starting an Editing Run
- **THEN** the frozen Run policy omits both Web Search and Web Read, and no fallback contacts a public provider

#### Scenario: Display a complex plan and continue
- **WHEN** Editing classifies a request as complex document generation
- **THEN** it displays the generated outline and automatically proceeds in the same Run without waiting for a plan-confirmation action

#### Scenario: Fill a research gap during document generation
- **WHEN** a planned document section lacks supporting material
- **THEN** the Run may issue targeted additional searches and reads before generating the dependent content, subject to the same frozen scope, source revalidation, request budget, token budget, time limit, and cancellation behavior

#### Scenario: Stop safely when evidence is insufficient
- **WHEN** further authorized research cannot resolve a material gap or sources conflict
- **THEN** the result identifies the gap or presents the supported alternatives and does not invent supporting citations

#### Scenario: Bound invalid research assessments before document generation
- **WHEN** the model submits an invalid assessment status, unsupported source identity, or assessment inconsistent with the frozen plan
- **THEN** the assessment tool returns structured corrective feedback, and after at most two rejected assessments in the Run research stops as partial
- **AND** the reserved section-generation, assembly, and review budget remains available subject to the existing hard request, token, deadline, and cancellation limits

#### Scenario: Assemble a long document as one candidate
- **WHEN** a long document is generated in bounded sections within one Run
- **THEN** Folio reserves Run budget for final assembly/review, validates/reviews the complete document once as a whole candidate, and discards partial build state on failure or cancellation; if final-review budget cannot be reserved, it does not claim completion

#### Scenario: Retain external sources cited by a generated document
- **WHEN** a generated Page draft cites a Web Read source with an exact verified excerpt, while its short chat summary does not repeat that Citation
- **THEN** Folio persists only that cited source and excerpt with the successful draft Turn, keeps the document Citation as the attribution surface, and leaves other exploratory Web Reads Run-local without fabricating a chat Citation

#### Scenario: Omit an uncited chat summary when the document is the cited result
- **WHEN** a successful Editing Run creates a document draft with verified internal or external document Citations, but its brief chat summary has no structured Citation
- **THEN** Folio commits the cited document draft and its source mappings, omits the uncited chat summary from durable history, and does not turn document anchors into chat Citation rows
- **AND** a knowledge-based Run without either chat Citations or a durably cited document draft still fails closed

#### Scenario: Persist a partial search-gap result without inventing a Citation
- **WHEN** a Research Run has searched its authorized scope, finds no supporting source body, and returns a validated partial outcome with explicit gaps
- **THEN** Folio may persist that gap statement as source-bound to every formal Page/Revision identity exposed in the Run, without creating a Citation
- **AND** current source authorization still controls display and replay, while complete or factual knowledge answers still require verified Citation anchors

### Requirement: Preserve source provenance with Editing results
Persisted Editing results SHALL carry verified source references into their immutable Page Revisions, separately from Run Evidence and Retrieval indices. Internal references require live authorization. External references keep minimal attribution; Session deletion preserves them, while explicit source deletion makes them unavailable. Ordinary edits and Revision restores preserve citations in the resulting document.

#### Scenario: Resolve a retained internal source reference
- **WHEN** a user opens an accepted document citation whose exact internal source remains authorized and available
- **THEN** Folio resolves the captured Page/Revision locator and displays the exact historical source, even when the source Page has a newer Revision

#### Scenario: Preserve external attribution after Session deletion
- **WHEN** a Session that produced a saved document is deleted
- **THEN** the document retains minimal external source link/title and its cited excerpt, while the Session transcript and Run Evidence are deleted

#### Scenario: Mark explicitly deleted external source unavailable
- **WHEN** the user explicitly deletes an external source referenced by saved documents
- **THEN** the stable source identity remains as a content-free tombstone and all affected citations render unavailable

#### Scenario: Render a source that is no longer available
- **WHEN** an accepted document citation points to an internal Page that was deleted/trashed or whose authorization was revoked, or to an explicitly deleted external source
- **THEN** the citation remains a stable document reference but is marked unavailable and exposes no restricted title, path, excerpt, or body

#### Scenario: Preserve citations across edit and historical restore
- **WHEN** a user makes an ordinary document edit or restores a historical document Revision containing citation anchors
- **THEN** unchanged anchors keep their source identity, and the new immutable Revision records exactly the citations present in the resulting candidate

#### Scenario: Preserve a document citation after index rebuild
- **WHEN** the source Page's Retrieval Generation is rebuilt or retired
- **THEN** the accepted document citation continues to resolve from its Page/Revision locator and not from an index identity

### Requirement: Keep rich content faithful across Folio surfaces
Reading, editing, Proposal preview, and chat SHALL render LaTeX math, Mermaid diagrams, and highlighted code using a shared V1 content contract. BlockNote JSON remains canonical for documents. Malformed or over-budget content remains visible with an error state; unsafe/executable content is rejected. Markdown interchange may downgrade unsupported details only with an explicit warning.

#### Scenario: Review rich changes without raw JSON-only presentation
- **WHEN** a candidate changes a heading, list, checklist, table, code block, link, quote, image, or citation reference
- **THEN** the review displays the semantic content and identifies the changed element; it does not rely solely on serialized JSON as the user-facing preview

#### Scenario: Round-trip supported Markdown content
- **WHEN** a document uses supported headings, paragraphs, emphasis, links, lists, checklists, quotes, code fences, or basic tables and is exported then imported
- **THEN** the supported structure and text are preserved, and any unsupported attributes are reported explicitly

#### Scenario: Downgrade unsupported media or extensions
- **WHEN** a Markdown transfer cannot represent an attachment or custom Folio block
- **THEN** Folio emits a user-visible warning and a readable placeholder or link; it does not claim a lossless round trip

#### Scenario: Render math consistently
- **WHEN** the same valid inline or block LaTeX expression is viewed in the document, editor, Proposal preview, and Agent chat
- **THEN** each surface renders it with the V1 math renderer, while an invalid expression remains visible with an explicit error and source

#### Scenario: Render Mermaid safely across surfaces
- **WHEN** the same valid Mermaid source is viewed in the document, editor, Proposal preview, and Agent chat
- **THEN** each surface displays the same inert diagram; unsafe directives, links/click behavior, or over-budget input are rejected or shown as escaped source with an error

#### Scenario: Highlight code consistently
- **WHEN** a code block appears in reading, editing, Proposal preview, or chat
- **THEN** the language and highlighted source are preserved consistently, with a readable plain-text fallback for unsupported languages

### Requirement: Convert generated Markdown to canonical BlockNote documents
Full-document and planned-section generation SHALL accept bounded Markdown and deterministically convert it on the server to canonical Folio BlockNote JSON. The model SHALL NOT provide Block IDs or underlying BlockNote JSON. Existing Runtime request and other hard limits remain unchanged.

#### Scenario: Convert a generated Markdown document to canonical blocks
- **WHEN** the model completes a full-document candidate using supported Markdown
- **THEN** the server converts the parsed AST into BlockNote headings, paragraphs, lists, checklists, quotes, links, tables, language-tagged code, inline/block math, and Mermaid nodes
- **AND** the server generates unique Block IDs and validates the complete result before staging it

### Requirement: Bind generated Citation markers through a verified manifest
Generated Citation markers SHALL resolve only through a separate manifest bound to existing SourceLedger entries. Persistent DocumentCitation IDs SHALL be generated by the server. Each marker and manifest entry SHALL map exactly, and external quotes SHALL match the verified Web Read source.

#### Scenario: Resolve Citation markers from a sidecar manifest
- **WHEN** the Markdown body contains Citation markers and a manifest maps each marker to verified Run source identities and required exact external quotes
- **THEN** the server replaces markers only in visible Markdown text with server-generated stable Citation nodes and applies the existing SourceLedger and source-retention validation
- **AND** each manifest entry is used by at least one marker and each marker resolves to exactly one entry

#### Scenario: Reject invalid or forged Citation mappings atomically
- **WHEN** generated Markdown contains an unknown, malformed, duplicate, unbound, or unmapped Citation marker, an unknown source identity, or an external quote that does not match Web Read text
- **THEN** conversion rejects the whole candidate with bounded structural feedback and stores no partial section, Proposal, Page draft, Citation, or Knowledge write

### Requirement: Reject unsafe or unsupported generated Markdown
The server SHALL parse an AST without rendering HTML and SHALL fail closed on raw HTML, unsafe links, unsupported nodes, oversized input, or excessive nesting. A failed conversion SHALL NOT stage partial content.

#### Scenario: Reject executable or unsupported Markdown constructs
- **WHEN** generated content contains raw HTML, an unsafe link scheme, an attachment/image, unsupported AST node, excessive nesting, or exceeds configured body/block limits
- **THEN** conversion fails closed without rendering HTML or silently dropping the unsupported construct

#### Scenario: Preserve exact source syntax for math, Mermaid, and code
- **WHEN** generated Markdown contains supported inline/block LaTeX, a Mermaid fence, or a language-tagged code fence
- **THEN** the converter preserves the exact source text and language/diagram semantics in the corresponding Folio BlockNote node

#### Scenario: Leave existing BlockNote documents and local operations unchanged
- **WHEN** an existing Page is edited by selection, cursor continuation, ordinary editor save, or historical Revision restore
- **THEN** Folio applies the existing operation/Revision path to the exact BlockNote base without converting the whole document through Markdown
- **AND** untouched BlockNote properties and Citation identities are preserved

### Requirement: Validate generated documents and review quality before persistence
Deterministic validation SHALL enforce document structure, operation preconditions, source permissions/identity, Citation existence, and write invariants. These checks do not prove factual correctness. Model semantic review is advisory; insufficient support and conflicts SHALL be disclosed, and user review/confirmation remains required.

#### Scenario: Detect incomplete requested sections
- **WHEN** generated content fails to cover a requested section or required format
- **THEN** the review reports the missing requirement and does not label the result complete

#### Scenario: Separate deterministic and semantic checks
- **WHEN** Folio checks an Editing result
- **THEN** schema, size, operation, source identity, and CAS checks are deterministic while semantic quality findings are clearly attributed to model review
