# Spec Delta

## MODIFIED Requirements

### Requirement: Keep formal knowledge as live references

Formal knowledge SHALL be referenced by the Context, and a Context snapshot SHALL pin the latest saved Revision of each selected active Page when the user creates or explicitly refreshes that snapshot. Runs without a refresh SHALL reuse the same frozen snapshot. A formal read MUST recheck current authorization and Page availability; external materials SHALL remain in the Context, with an explicit user action available to save them separately to the formal knowledge base.

#### Scenario: Reuse the current frozen snapshot

- **WHEN** a user starts another run without refreshing a Context whose selected Page has since changed
- **THEN** the run retains the prior snapshot's Page and Revision IDs, and it does not silently substitute the newer Revision

#### Scenario: Read an authorized frozen Revision

- **WHEN** a run reads a Page captured by its Context snapshot and the Page remains active and authorized
- **THEN** the service returns only the exact frozen Revision, even if a newer Revision exists

#### Scenario: Refuse a Page that is no longer available

- **WHEN** a frozen Page has been trashed, permanently deleted, lost authorization, or its frozen Revision is unavailable
- **THEN** the service withholds its content and does not substitute a newer or otherwise accessible source

#### Scenario: Refresh to a newer formal Page version

- **WHEN** the owner explicitly refreshes a Context after a referenced Page has changed
- **THEN** a new immutable snapshot captures the current saved Revision and later runs use that snapshot

#### Scenario: Use a newer formal note version

- **WHEN** the user saves an update to a referenced note, explicitly refreshes the Context, and later runs the Agent
- **THEN** the Agent can read the updated saved version if the user still has access

#### Scenario: Add external material

- **WHEN** the owner adds an external material to a Context
- **THEN** the material remains scoped to that Context, and a formal knowledge entry is created only if the owner explicitly saves it there

## ADDED Requirements

### Requirement: Persist a reusable Context independently of Sessions

Folio SHALL persist each Context as a configuration owned by exactly one ordinary Workspace. A Context SHALL be reusable by multiple Sessions without storing Session state in the Context configuration.

#### Scenario: Reopen a saved Context

- **WHEN** its owner reopens a saved Context
- **THEN** Folio returns its goal, instructions, Focus configuration, Scope configuration, and search settings from the same Context identity

#### Scenario: Reject a Context outside the authenticated Workspace

- **WHEN** a request selects a Context or source owned by a different Workspace or owner
- **THEN** the service returns the normal unavailable-resource response and exposes no Context or source data

### Requirement: Keep Focus and search Scope independent

Folio SHALL store Focus sources independently from the search Scope. Focus controls what is highlighted or injected; Scope controls what explicit retrieval tools may search. Changing one SHALL NOT implicitly change the other.

#### Scenario: Add a Focus source without changing search Scope

- **WHEN** an owner adds a Page to Focus while Scope is configured as the whole Workspace
- **THEN** the Page is highlighted or injected according to its Focus mode and retrieval Scope remains the whole Workspace

#### Scenario: Restrict Scope without changing Focus

- **WHEN** an owner narrows Scope to selected folders while retaining other Focus sources
- **THEN** those Focus sources remain configured, while proactive search is limited to the narrowed Scope

### Requirement: Select formal Focus and Scope sources by Page or Folder

Folio SHALL accept active Page and Folder references from the Context's owning Workspace as formal Focus sources and Scope selectors. A Folder selector SHALL expand to its active descendant Pages; a Page selector SHALL refer only to that Page. Overlapping selectors SHALL resolve to one Page entry per snapshot.

#### Scenario: Expand a Folder selector

- **WHEN** a user adds a Folder to Focus or a custom Scope
- **THEN** active descendant Pages, including subpages nested below Pages, are resolved in the same Workspace

#### Scenario: Deduplicate overlapping selectors

- **WHEN** a Page is selected directly and is also under one or more selected Folders
- **THEN** its Page and Revision mapping appears once in the resolved snapshot or search allowlist

#### Scenario: Preserve an explicitly empty selection

- **WHEN** a custom Focus or custom Page/Folder Scope resolves to no active Pages
- **THEN** it remains empty and does not broaden to the Workspace or another scope mode

### Requirement: Configure retrieval Scope and search capabilities by Agent mode

Folio SHALL allow a Context to choose whole Workspace, Focus-only, custom Page/Folder Scope, or no proactive search independently for each supported Agent mode. Research and Curator SHALL default to whole Workspace with keyword and semantic search enabled; Editing SHALL default to whole Workspace with keyword enabled and semantic disabled. Keyword and semantic availability SHALL remain independent.

#### Scenario: Apply the Research and Curator defaults

- **WHEN** a new Context has no mode-specific overrides
- **THEN** Research and Curator use whole-Workspace Scope with both keyword and semantic search available

#### Scenario: Apply the Editing default

- **WHEN** a new Context has no Editing override
- **THEN** Editing uses whole-Workspace Scope with keyword search available and semantic search disabled

#### Scenario: Disable proactive search

- **WHEN** a mode's Scope is configured as no proactive search or its corresponding search capability is disabled
- **THEN** that mode has no matching search tool registered, while independent Page-read and tree-browse tools remain unaffected

#### Scenario: Restrict a mode to Focus or a custom Scope

- **WHEN** a mode uses Focus-only or custom Page/Folder Scope
- **THEN** its retrieval allowlist contains only the resolved active Pages from that selection

### Requirement: Freeze source membership and formal Revisions in immutable snapshots

Creating or explicitly refreshing a Context SHALL produce an immutable snapshot that records Context/config identity and one Page ID to immutable Revision ID mapping for every resolved formal Page. Formal Page bodies SHALL remain in the Knowledge Base and SHALL NOT be copied into Context snapshot rows.

#### Scenario: Snapshot an entire Workspace without copying Page bodies

- **WHEN** the configured Scope is the whole Workspace
- **THEN** the snapshot records one unique Page/Revision reference per active Page and stores no duplicate formal body content

#### Scenario: Reuse an identical snapshot manifest

- **WHEN** a refresh resolves to the same Context configuration and Page/Revision membership as an existing snapshot
- **THEN** Folio may reuse the immutable manifest by its stable fingerprint instead of storing duplicate Page/Revision mappings

#### Scenario: Keep an existing run frozen after refresh

- **WHEN** the owner refreshes the Context while a run is using an older snapshot
- **THEN** the existing run continues to reference its original immutable snapshot and only later runs use the new snapshot

### Requirement: Detect source changes and require explicit refresh

Folio SHALL detect changes to selected source membership, Page Revisions, active status, authorization availability, and the resolved Scope, and SHALL expose a stale state without mutating the current snapshot. Only an explicit owner refresh SHALL publish a new snapshot.

#### Scenario: Detect an edited Page or changed Folder membership

- **WHEN** a selected Page is saved or a selected Folder gains or loses descendant Pages
- **THEN** Folio marks the current snapshot stale and preserves it until explicit refresh

#### Scenario: Refresh with a missing formal source

- **WHEN** refresh finds a selected Page or Folder that is deleted, trashed, unavailable, or no longer authorized
- **THEN** refresh does not silently omit or replace that selection; it reports the unavailable source and leaves the prior snapshot unchanged until the owner resolves the selection

#### Scenario: Start a run with an unavailable frozen source

- **WHEN** a run attempts to read a frozen source that is currently unavailable or unauthorized
- **THEN** that source read fails closed and returns no body content, regardless of snapshot freshness

### Requirement: Support run-scoped transient sources without changing shared Context

Folio SHALL accept current editor content, editor selection, and pasted text as transient run inputs identified by stable source IDs and source kinds. A frozen run snapshot SHALL carry the actual transient text; it SHALL NOT copy formal Page bodies into transient-source records or mutate shared Context configuration.

#### Scenario: Include a selected editor excerpt

- **WHEN** a user starts a run with a selected editor excerpt
- **THEN** the run snapshot carries the selected text and identifies it as an editor-selection source

#### Scenario: Discard transient text after the run

- **WHEN** a run terminates or is cancelled
- **THEN** transient text is released with that run snapshot and is not retained as shared Context or Session data by CTX-01

#### Scenario: Do not persist a temporary source into shared Context

- **WHEN** a run includes current editor content, selection, or pasted text
- **THEN** later runs do not inherit it unless the user adds it through a separately defined persistent-source flow

### Requirement: Resolve Session overrides through a non-persistent seam

CTX-01 SHALL define a framework-independent input contract for a later Session to add or exclude formal/transient sources and override Context search configuration for one run. Applying an override SHALL produce an effective snapshot without changing the shared Context or snapshot.

#### Scenario: Apply a temporary source exclusion

- **WHEN** a later Session supplies an exclusion for a source in the shared Context
- **THEN** only that Session's effective snapshot excludes the source and the reusable Context remains unchanged

#### Scenario: Reject conflicting override selections

- **WHEN** an override refers outside the authenticated Workspace or resolves an invalid source
- **THEN** the resolver rejects the override and does not broaden the effective Scope

### Requirement: Handle full Focus injection without silent truncation

Folio SHALL support full-content and on-demand modes for formal Focus. Full-content runs SHALL batch-read exact Revisions under one authorized, consistent boundary, use a trusted server token budget, and either include all complete sources or fail before run. It MUST NOT truncate or summarize. Until Tool Gateway exists, on-demand is configuration-only.

#### Scenario: Include a Focus source in full

- **WHEN** all configured full-content Focus sources fit the available run budget
- **THEN** the Agent receives each complete frozen Revision or transient source text with source identity

#### Scenario: Full-content Focus exceeds the budget

- **WHEN** complete Focus content exceeds the available model input budget
- **THEN** the run is not started with truncated content and Folio identifies the oversized source set for user adjustment or on-demand reading

#### Scenario: Read a Focus source on demand

- **WHEN** a Focus source uses on-demand mode
- **THEN** its body is omitted from initial injection, and the UI identifies that Agent-initiated reads require the later Tool Gateway

#### Scenario: Refuse full injection without a reliable budget

- **WHEN** the selected runtime has no trusted model input limit or compatible token estimator
- **THEN** Folio does not start a full-content run and returns an actionable budget-unavailable error without approximating exact token count from bytes or characters

#### Scenario: Read all full-content sources atomically

- **WHEN** multiple full-content Page sources are assembled and one source is no longer active, authorized, or retained
- **THEN** the batch returns no Page bodies and reports a generic unavailable-source result rather than partially injecting the remaining sources

### Requirement: Preserve the boundary between frozen revisions and current-only Retrieval

Folio SHALL permit an authorized source-read service to return the exact active frozen Revision, but RET-01 Retrieval SHALL remain current-only. A search request whose effective Page allowlist contains a Page whose current Revision differs from the frozen Revision SHALL fail closed without returning candidates; CTX-01 SHALL NOT create historical vector indexes.

#### Scenario: Retrieve from an unchanged frozen scope

- **WHEN** all requested frozen Pages remain active, authorized, and at the captured current Revisions
- **THEN** the future Tool Gateway may invoke RET-01 using only those Page IDs

#### Scenario: Reject Retrieval for a changed frozen Page

- **WHEN** any requested Page's current Revision differs from its frozen Revision
- **THEN** no mixed-revision result is returned and the caller must explicitly refresh and start a later run

#### Scenario: Preserve exact-revision direct reading

- **WHEN** an authorized active Page has a newer current Revision than the run snapshot
- **THEN** a direct source read may return only the frozen Revision, while Retrieval does not return results for that stale Page

### Requirement: Preserve immutable Context snapshot references when Knowledge is deleted

Context snapshot membership SHALL store Page and Revision identities as immutable references that do not constrain Knowledge Base deletion. A missing or unavailable reference SHALL fail closed at read time; deletion SHALL NOT rewrite the snapshot mapping or substitute another Revision.

#### Scenario: Permanently delete a Page referenced by a Context snapshot

- **WHEN** an owner permanently deletes a Page whose ID and Revision ID appear in a Context snapshot
- **THEN** Knowledge deletion completes, the snapshot mapping remains unchanged, and future source reads return no body with a generic unavailable-source result

#### Scenario: Snapshot read after Page deletion

- **WHEN** a run attempts to read a frozen Page/Revision pair that was permanently deleted
- **THEN** Folio returns an unavailable-source outcome and does not disclose a replacement Page, title, or body

### Requirement: Resolve Focus injection modes deterministically

Each active Page in Focus SHALL have at most one effective injection mode. An explicit Page setting overrides inherited Folder settings; conflicting inherited modes from overlapping Folders without a Page override SHALL be rejected rather than resolved by selector order.

#### Scenario: Page setting overrides its selected Folder

- **WHEN** a Page is selected directly with one mode and is also inside a selected Folder with the other mode
- **THEN** the Page's explicit mode is the single effective mode in the snapshot

#### Scenario: Overlapping Folder modes conflict

- **WHEN** a Page inherits different modes from two selected ancestor Folders and has no direct Page setting
- **THEN** save or refresh is rejected with the conflicting Page and Folder selectors, and the current snapshot remains unchanged

#### Scenario: Duplicate explicit Page modes conflict

- **WHEN** the same Page is configured directly with two different Focus modes
- **THEN** Folio rejects the configuration and does not publish a snapshot with duplicate Page entries

### Requirement: Publish snapshots from a consistent Workspace view

Snapshot creation, refresh, and freshness checks SHALL resolve Context configuration and Knowledge membership/revisions from one consistent database view protected by the Workspace concurrency boundary. A Context `config_version` check alone SHALL NOT establish Knowledge consistency.

#### Scenario: Page save races Context refresh

- **WHEN** a Page save races a Context refresh
- **THEN** the committed snapshot contains a coherent before-or-after Revision mapping, never a mixed mapping, and an unstable attempt fails without changing the current snapshot

#### Scenario: Folder move or Page creation/deletion races refresh

- **WHEN** a selected Folder is moved, or a descendant Page is created or permanently deleted while refresh resolves membership
- **THEN** the snapshot contains one coherent authorized selector expansion or refresh fails for retry, with no partial publication

#### Scenario: Freshness detection races a Knowledge mutation

- **WHEN** a Page edit or tree mutation commits while freshness is evaluated
- **THEN** the report describes one consistent view and never marks a mixed Page/Revision set as fresh

### Requirement: Separate durable Context snapshots from run snapshots

A persisted Context snapshot SHALL contain only immutable configuration and formal Page/Revision references. The run snapshot SHALL be an immutable per-run value that carries that manifest plus actual transient text, without creating Session or Run persistence in CTX-01.

#### Scenario: Reuse a shared Context snapshot across runs

- **WHEN** different runs start from the same unchanged Context snapshot
- **THEN** they receive the same manifest identity without duplicating formal Page bodies or revision maps in the database

#### Scenario: Clean a superseded Context snapshot

- **WHEN** refresh publishes a new current manifest after a prior snapshot-read transaction has completed
- **THEN** the prior manifest may be removed as a whole without changing the self-contained in-memory snapshot already held by an active run

### Requirement: Keep persistent external source ingestion outside CTX-01

CTX-01 SHALL persist formal Page/Folder references only. Uploaded files, URLs, external directories, and durable pasted-source records remain outside this change; per-run pasted/editor text SHALL NOT be represented as saved Context material.

#### Scenario: Attempt to add an external upload or URL in CTX-01

- **WHEN** the user selects an uploaded file, URL, or external directory as a persistent Context source
- **THEN** CTX-01 reports that persistent external sources are not supported and stores no such content or source record

#### Scenario: Add pasted text for one run

- **WHEN** the user provides pasted text as an upcoming run input
- **THEN** the run snapshot carries the actual text temporarily and the shared Context's saved material list remains unchanged

### Requirement: Separate refresh preview categories

A Context refresh preview SHALL report configuration changes, Focus membership/Revision changes, and each mode's Search Scope changes as separate categories. Confirming a preview SHALL re-resolve sources; a changed preview SHALL require renewed confirmation.

#### Scenario: Review categorized refresh changes

- **WHEN** goal/instructions, Focus sources, and Search Scope have changed since the current snapshot
- **THEN** the preview presents those categories separately with affected counts and source identities

#### Scenario: Sources change after preview

- **WHEN** a Page changes or selector membership changes after preview but before confirmation
- **THEN** Folio does not publish the stale preview and asks the owner to review the newly resolved preview
