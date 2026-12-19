# Spec Delta

## ADDED Requirements

### Requirement: Attach verified source references to immutable Page Revisions
Accepting an Editing Proposal or creating its new Page SHALL materialize verified source references on the resulting immutable Page Revision. These references are separate from Run-bound Evidence, have no Knowledge foreign key that blocks source deletion, and do not depend on Retrieval Chunk/Generation IDs.

#### Scenario: Materialize references on Proposal acceptance
- **WHEN** a user accepts an eligible source-backed Editing Proposal
- **THEN** Knowledge Revision creation and its verified document source references are committed atomically with the accepted Proposal state

#### Scenario: Materialize references on confirmed new Page creation
- **WHEN** a user confirms a source-backed Editing document draft
- **THEN** the new Page's initial Revision and its verified source references are committed atomically with the Page and Retrieval intent

#### Scenario: Reject an unverified reference
- **WHEN** a document citation names a source identity or locator absent from the successful Run's verified SourceLedger/Citation data
- **THEN** Folio rejects persistence of the dependent Proposal or Page creation

#### Scenario: Delete a source without blocking Knowledge deletion
- **WHEN** the referenced source Page or Revision is permanently deleted
- **THEN** Knowledge deletion succeeds and the Page Revision reference remains as an unavailable identity without exposing source content

#### Scenario: Keep minimal external attribution after Session deletion
- **WHEN** a Session containing the originating Web Read Evidence is deleted after a document was saved
- **THEN** the document retains its canonical source link/title and cited excerpt, independent of Run Evidence, without retaining the complete web page

#### Scenario: Explicitly delete an external source
- **WHEN** the user deletes an external source referenced by one or more saved Page Revisions
- **THEN** the external URL/title/excerpt content is cleared once, a tombstone containing only the stable opaque identity remains, and all affected citations resolve as unavailable

### Requirement: Resolve document source references with current authorization
Resolving a Page Revision citation SHALL check current permission and source lifecycle. Folio SHALL retain the captured immutable Revision rather than silently substituting the latest. Trashed/deleted/revoked internal sources and explicitly deleted external sources SHALL resolve as unavailable without restricted metadata. Session deletion alone SHALL NOT erase external document attribution.

#### Scenario: Resolve an authorized historical source
- **WHEN** the source Page is active and the caller may read it
- **THEN** Folio resolves the exact captured Page/Revision/Block locator even if the source Page has a newer current Revision

#### Scenario: Do not reveal a revoked source
- **WHEN** the caller no longer has permission to read a cited source
- **THEN** the citation shows only an unavailable state and no restricted title, path, excerpt, or body

#### Scenario: Keep external citation after Session deletion
- **WHEN** the Session that produced an accepted Editing document is deleted
- **THEN** the Page Revision remains unchanged and its minimal external attribution/cited excerpt remains resolvable independently of the deleted transcript; internal sources continue to require live authorization

#### Scenario: Show unavailable after explicit source deletion
- **WHEN** an external source is explicitly deleted
- **THEN** existing document references keep only a non-content tombstone and render unavailable without the prior excerpt
