# Spec Delta

## Purpose

Curator helps an owner understand and improve relationships across authorized Folio Pages through user-initiated inspection, evidence-backed recommendations, and explicit review of any Knowledge changes.

## ADDED Requirements

### Requirement: Start a scoped knowledge inspection
Curator SHALL inspect only the authenticated owner's active Workspace and the Run's frozen effective scope. With no `@` selector the scope is the active Workspace; supplied selectors SHALL narrow it. A scan SHALL report its scope and whether inspection completed, and SHALL NOT silently present a partial scan as complete.

#### Scenario: Inspect the Workspace by default
- **WHEN** the owner starts a Curator inspection without an `@` selector
- **THEN** Curator scans the active Workspace Pages the owner can currently access and reports the inspected scope

#### Scenario: Inspect a narrowed scope
- **WHEN** the owner supplies Page or Folder selectors for a Curator Run
- **THEN** the Run freezes and inspects only the resolved authorized Pages in that scope

#### Scenario: A scan cannot complete
- **WHEN** the bounded scan stops because of a time, size, authorization, or service limit
- **THEN** the result identifies incomplete coverage and does not claim Workspace-wide completeness

#### Scenario: Scope or permission changes during inspection
- **WHEN** a Page leaves the effective scope, is trashed, deleted, or becomes unauthorized before it is read
- **THEN** Curator does not expose its content and marks the affected coverage unavailable or incomplete

### Requirement: Separate deterministic findings from semantic recommendations
Curator SHALL label deterministic Knowledge checks separately from model-generated semantic judgments. Every finding SHALL include authorized Folio source identities and an explanation of its evidence; uncertain similarities or conflicts SHALL remain candidates, not facts.

#### Scenario: Report a deterministic tree or link issue
- **WHEN** Folio detects a broken internal target, an untagged active Page, or another supported structural condition
- **THEN** Curator reports the condition with the affected authorized Page identities and the deterministic check that found it

#### Scenario: Suggest a semantic relationship
- **WHEN** the model identifies a possible topic, similarity, or relationship among authorized Pages
- **THEN** Curator presents it as a recommendation with the supporting Page sources and does not claim a stored link or verified equivalence

#### Scenario: Similar pages may not be duplicates
- **WHEN** Pages have similar content but are not exact duplicates
- **THEN** Curator presents them as items to compare and does not recommend deletion or merging as an automatic consequence

#### Scenario: A finding has no valid evidence
- **WHEN** source resolution or authorization cannot validate a finding's required Page references
- **THEN** Folio omits or marks the finding unavailable without disclosing restricted titles, paths, or content

### Requirement: Inspect duplicate and coverage candidates without destructive action
Curator SHALL support comparing duplicate candidates and identifying supported coverage gaps while preserving all source Pages. Exact duplicate findings SHALL use a deterministic content identity; semantic similarity SHALL be labeled as model judgment.

#### Scenario: Compare exact duplicate candidates
- **WHEN** the deterministic scanner finds active Pages with identical normalized revision content
- **THEN** Curator presents their current authorized titles, paths, Revision identities, and comparison access without changing either Page

#### Scenario: Compare semantically similar candidates
- **WHEN** Retrieval and model analysis identify similar but non-identical Pages
- **THEN** Curator labels the pair as similar candidates and provides a comparison view without collapsing their identities

#### Scenario: Never delete or merge during curation
- **WHEN** a curation finding identifies duplicate or obsolete content
- **THEN** no Page is deleted, merged, or overwritten by Curator, and the source Pages remain unchanged

### Requirement: Recommend organization using existing Knowledge concepts
Curator SHALL make tag, Folder, title, and internal-link recommendations using existing Workspace Tags, tree nodes, and Page links. Recommendations SHALL reference stable node IDs and current display data, not rely on titles as identity.

#### Scenario: Recommend an existing or new tag
- **WHEN** Curator identifies an authorized group of related Pages
- **THEN** it may recommend an existing Workspace Tag or a proposed tag name and show which Pages support the recommendation

#### Scenario: Recommend a Folder or link change
- **WHEN** Curator identifies a possible destination or relationship
- **THEN** it presents the current and proposed tree/link relationship with stable Page or Folder identities and leaves Knowledge unchanged

#### Scenario: Discover an empty destination Folder
- **WHEN** a Curator Run browses its authorized frozen Workspace or selected Folder scope
- **THEN** it can discover active Folders in that scope even when they contain no Pages, while Folders added after admission and Folders outside the selected scope remain unavailable

#### Scenario: Resolve an unambiguous destination name
- **WHEN** a model proposes a destination by name instead of identity
- **THEN** Folio resolves it only if exactly one active frozen-scope Folder matches and stores its stable identity; ambiguous or unavailable names receive recoverable feedback

#### Scenario: A target is renamed or moved
- **WHEN** a recommendation is reviewed after its referenced node has been renamed or moved
- **THEN** Folio displays the latest authorized title and path while retaining the same stable identity

### Requirement: Present a browsable knowledge relationship map
Curator SHALL present an authorized relationship view derived from current Page links, tags, and explicitly labeled semantic recommendations. Persisted Page links SHALL be distinguishable from unaccepted suggestions, and graph presentation SHALL not create or change relationships.

#### Scenario: Open a relationship view
- **WHEN** the owner opens a Curator relationship map for an authorized scope
- **THEN** it shows only currently accessible Pages and their stored links/tags, with semantic suggestions marked as unconfirmed

#### Scenario: A linked Page is unavailable
- **WHEN** a stored relationship points to a trashed, deleted, or unauthorized Page
- **THEN** the map omits restricted details and indicates an unavailable relationship without leaking its former title or path

### Requirement: Stage a reviewable curation plan
Curator SHALL stage a bounded plan from verified findings and approved operation types. A plan SHALL bind its owner, Workspace, source Run, authorized scope, and expected target state; model output alone SHALL NOT execute a plan.

#### Scenario: Stage a plan from verified findings
- **WHEN** a Curator Run proposes organization changes
- **THEN** Folio validates operation schemas, target identities, source references, and frozen-scope membership before making a reviewable plan available

#### Scenario: Reject an out-of-scope target
- **WHEN** a staged action targets a Page or Folder outside the Run's frozen scope or Workspace
- **THEN** Folio rejects that action and persists no executable action for it

#### Scenario: Keep a read-only inspection read-only
- **WHEN** a Curator Run only reports findings and recommendations
- **THEN** no curation plan with executable actions is created and Knowledge remains unchanged

### Requirement: Require explicit owner confirmation for Knowledge changes
Only the authenticated owner may confirm staged actions. Confirmation SHALL revalidate current authorization, target lifecycle, and expected target state, then apply each selected logical action through Knowledge application services with idempotent, atomic action semantics. A conflict or unavailable target SHALL not be silently rebased.

#### Scenario: Confirm an unchanged organization action
- **WHEN** the owner confirms a staged action whose targets and authorization remain current
- **THEN** Folio applies that action through the appropriate Knowledge service and records its outcome

#### Scenario: Reject an unconfirmed or forged action
- **WHEN** a client attempts to apply an action without an owner-confirmed staged plan or alters its stored operation payload
- **THEN** Folio rejects the request and leaves Knowledge unchanged

#### Scenario: Target changes after plan review
- **WHEN** a target Page, Folder, Tag, or link state differs from the action's captured basis before confirmation
- **THEN** Folio rejects that action as stale and requires refreshed findings and renewed review

#### Scenario: Authorization is revoked before confirmation
- **WHEN** the owner loses access or a source/target becomes unavailable after staging
- **THEN** Folio applies no affected action and does not disclose restricted information

#### Scenario: Retry a confirmed action after a lost response
- **WHEN** the owner repeats the same authorized confirmation for an action already applied
- **THEN** Folio returns the original action result without applying the mutation again

### Requirement: Keep Page content changes within existing review contracts
Curator SHALL NOT write Page body content directly. If a future curation workflow proposes body changes, it SHALL use the existing single-Page Proposal contract and its independent whole-proposal review; metadata-plan confirmation SHALL NOT implicitly accept a Proposal.

#### Scenario: Curator identifies a content correction
- **WHEN** a finding suggests changing Page prose or BlockNote content
- **THEN** Curator leaves the Page body unchanged and routes any supported candidate through the existing single-Page Proposal review

#### Scenario: Metadata confirmation cannot accept content
- **WHEN** the owner confirms a tag, tree, or link action while a Page Proposal is pending
- **THEN** the Proposal remains pending and its content is not applied

### Requirement: Report partial curation outcomes accurately
Folio SHALL report action outcomes independently so a conflict in one selected item cannot hide successes or suggest that failed actions were applied. Completed actions SHALL remain idempotent and visible after refresh.

#### Scenario: One of several actions becomes stale
- **WHEN** a selected multi-action plan contains both current and stale actions
- **THEN** each action is reported as applied or rejected independently and the plan shows a truthful partial outcome

#### Scenario: Earlier confirmed action changes a later action's basis
- **WHEN** a confirmed action changes a Page or Folder used by another pending action in the same plan
- **THEN** Folio may advance the pending basis only if it was valid immediately before the confirmed write under the same Workspace lock; pre-existing user changes still make the affected action stale

#### Scenario: Refresh the plan view
- **WHEN** the owner refreshes or reopens a pending plan before expiry
- **THEN** Folio returns the same plan and action identities with current authorized display details and recorded action statuses

#### Scenario: Expire an unconfirmed plan
- **WHEN** an unconfirmed plan reaches its documented retention deadline
- **THEN** Folio expires executable content safely and retains no action that can later be replayed
