# Curator Agent Specification

## Purpose

Curator helps an owner understand and improve relationships across authorized Folio Pages through user-initiated inspection, evidence-backed recommendations, and explicit review of any Knowledge changes.

## Requirements

### Requirement: Start a scoped knowledge inspection
Curator SHALL inspect the active Workspace by default or a narrower authorized Run scope, and SHALL report scan coverage so partial scans are not presented as complete.

#### Scenario: Inspect the Workspace by default
- **WHEN** a Curator Run starts without `@` selectors
- **THEN** Folio scans Pages in the active Workspace within the configured deterministic scan bound and reports coverage

#### Scenario: Inspect a narrowed scope
- **WHEN** a Curator Run has explicit Folder or Page selectors
- **THEN** Folio inspects only the authorized frozen scope and does not widen it through links, search results, or the active editor Page

#### Scenario: A scan cannot complete
- **WHEN** a scan reaches its page or request bound or an authorized source becomes unavailable
- **THEN** Folio reports partial coverage and the reason instead of labeling the inspection complete

#### Scenario: Scope or permission changes during inspection
- **WHEN** the effective scope or current authorization changes during a scan
- **THEN** Folio stops or excludes affected sources and reports the resulting coverage accurately

### Requirement: Separate deterministic findings from semantic recommendations
Curator SHALL distinguish programmatically verified Knowledge facts from model-inferred relationships and recommendations, and SHALL retain checkable source bases for each result.

#### Scenario: Report a deterministic tree or link issue
- **WHEN** Folio detects a missing tag, orphaned Page, invalid link, repeated title, or supported tree anomaly
- **THEN** it reports the deterministic finding with the affected authorized source identity

#### Scenario: Suggest a semantic relationship
- **WHEN** a model infers a topic or relationship from authorized Page contents
- **THEN** Folio labels it as a suggestion and associates it only with verified sources read during the Run

#### Scenario: Similar pages may not be duplicates
- **WHEN** Pages are semantically similar but their content is not an exact duplicate
- **THEN** Folio presents similarity as a comparison candidate and does not label it a duplicate

#### Scenario: A finding has no valid evidence
- **WHEN** a finding cannot be resolved to an authorized current or frozen source allowed by the operation
- **THEN** Folio omits or marks the finding unavailable without exposing restricted identity or content

### Requirement: Inspect duplicate and coverage candidates without destructive action
Curator SHALL allow bounded comparison of duplicate or related Page candidates without deleting, merging, or modifying their content.

#### Scenario: Compare exact duplicate candidates
- **WHEN** Folio compares Pages whose normalized content fingerprints match
- **THEN** it identifies them as exact-content candidates and provides their authorized source identities for review

#### Scenario: Compare semantically similar candidates
- **WHEN** Folio compares related Pages without an exact content match
- **THEN** it presents the comparison as semantic similarity and preserves uncertainty

#### Scenario: Never delete or merge during curation
- **WHEN** Curator identifies duplicate or redundant Pages
- **THEN** it may recommend review but cannot delete, merge, or automatically replace either Page

### Requirement: Recommend organization using existing Knowledge concepts
Curator SHALL provide checkable recommendations for tags, Folder destinations, links, topics, and content conflicts using existing Knowledge identities and services.

#### Scenario: Recommend an existing or new tag
- **WHEN** Curator recommends a tag for an authorized Page
- **THEN** it identifies whether the tag already exists and leaves tag assignments unchanged until owner confirmation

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
Curator SHALL present current persisted relationships separately from model-inferred relationships.

#### Scenario: Open a relationship view
- **WHEN** the user opens the knowledge relationship view
- **THEN** Folio displays authorized active Pages, current links and shared Tags with source navigation

#### Scenario: A linked Page is unavailable
- **WHEN** a persisted link target is missing, trashed, deleted, or unauthorized
- **THEN** Folio identifies the unavailable relationship without exposing the target's restricted identity or title

### Requirement: Stage a reviewable curation plan
Curator SHALL stage allowlisted organization actions as a reviewable plan without changing Knowledge before confirmation.

#### Scenario: Stage a plan from verified findings
- **WHEN** Curator proposes supported organization actions based on verified findings
- **THEN** Folio stores only eligible source identities and operation metadata in a pending plan associated with the successful Turn

#### Scenario: Reject an out-of-scope target
- **WHEN** a plan names a Page or Folder outside the Run's authorized frozen scope
- **THEN** Folio rejects that action and does not disclose or mutate the target

#### Scenario: Keep a read-only inspection read-only
- **WHEN** the user runs an inspection without requesting a change plan
- **THEN** Folio reports findings and leaves the Knowledge tree, tags, links, and Page bodies unchanged

### Requirement: Require explicit owner confirmation for Knowledge changes
Curator SHALL apply only supported metadata actions after an authorized owner explicitly confirms them, revalidating current permission and target basis at write time.

#### Scenario: Confirm an unchanged organization action
- **WHEN** the owner confirms a pending action whose current target and source basis still match
- **THEN** Folio applies the action through the Knowledge service and records its outcome

#### Scenario: Reject an unconfirmed or forged action
- **WHEN** an action is not confirmed by the authorized owner or its payload was not staged by Folio
- **THEN** Folio performs no Knowledge write

#### Scenario: Target changes after plan review
- **WHEN** a target Page or Folder changes after the plan is staged and before confirmation
- **THEN** Folio rejects the stale action and preserves the current Knowledge state

#### Scenario: Authorization is revoked before confirmation
- **WHEN** the owner loses permission to a source or destination before confirming an action
- **THEN** Folio rejects the action without returning restricted content

#### Scenario: Retry a confirmed action after a lost response
- **WHEN** a client repeats a confirmation request whose action already committed
- **THEN** Folio returns the recorded outcome without applying the write again

### Requirement: Keep Page content changes within existing review contracts
Curator SHALL NOT directly modify Page bodies or internal links and SHALL preserve the existing Proposal review boundary for content changes.

#### Scenario: Curator identifies a content correction
- **WHEN** Curator recommends a body or internal-link correction
- **THEN** it presents the recommendation for a separate authorized review flow and leaves Knowledge unchanged

#### Scenario: Metadata confirmation cannot accept content
- **WHEN** an owner confirms a Curator organization plan
- **THEN** the plan cannot apply a Page body or internal-link change or accept a Proposal

### Requirement: Report partial curation outcomes accurately
Curator SHALL report each confirmed action independently and preserve the plan's resulting status and basis.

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
- **WHEN** an unconfirmed plan exceeds its configured lifetime
- **THEN** Folio refuses execution and reports that the plan must be regenerated
