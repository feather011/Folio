# Spec Delta

## Purpose

Defines durable, source-aware evidence and citations for successful Folio Session Turns, so users can verify cited knowledge without duplicating source bodies or bypassing current authorization.

## ADDED Requirements

### Requirement: Persist only eligible formal Evidence
Folio SHALL persist an Evidence record only when its formal source is explicitly retained or is actually referenced by a persisted Citation. A persisted Evidence record SHALL identify one exact Page and immutable Revision and SHALL NOT duplicate the source body.

#### Scenario: Persist explicitly retained evidence
- **WHEN** a successful Turn explicitly retains a valid formal Evidence candidate that is not cited inline
- **THEN** Folio stores its stable source identity and locator without copying the source body

#### Scenario: Do not persist an unused candidate
- **WHEN** a successful Turn produces an Evidence candidate that is neither explicitly retained nor referenced by a Citation
- **THEN** Folio does not create a durable Evidence record

#### Scenario: Reject an ineligible source
- **WHEN** an Evidence candidate has no valid formal Page/Revision provenance or is derived from transient input
- **THEN** Folio rejects that candidate for persistence and exposes no durable Evidence identity

### Requirement: Preserve precise source identity and location
Formal Evidence SHALL identify its Workspace, Page ID, and immutable Revision ID. Page-level Evidence SHALL locate the Page; Block-level Evidence SHALL locate one or more BlockNote blocks; fragment-level Evidence SHALL use verified half-open text ranges within the exact Revision.

#### Scenario: Resolve a fragment using RET-01 coordinates
- **WHEN** fragment-level Evidence is resolved
- **THEN** Folio validates its Block ID together with Block path, text path, codepoint range, and fragment hash against the captured Revision

#### Scenario: Keep repeated Block IDs distinguishable
- **WHEN** a Revision contains repeated or non-global Block IDs
- **THEN** the locator distinguishes occurrences by Revision-local structural path and never relies on Block ID alone

#### Scenario: Convert ranges for the editor
- **WHEN** a client requests a fragment range for BlockNote display
- **THEN** Folio treats half-open Unicode codepoint offsets as canonical and returns correctly derived UTF-16 offsets for the same verified text

#### Scenario: Represent one Evidence across multiple Blocks
- **WHEN** one fragment-level Evidence spans multiple BlockNote blocks in the same Page Revision
- **THEN** Folio stores an ordered set of verified spans under one Evidence identity

### Requirement: Keep evidence identity independent from Retrieval indexes
Persisted Evidence SHALL remain resolvable from its Page/Revision locator without relying on a Chunk, Generation, index profile, or Retrieval result identity.

#### Scenario: Rebuild or retire an index
- **WHEN** a Retrieval Chunk or Generation is rebuilt, retired, or removed
- **THEN** an Evidence record keeps its Page/Revision identity and source locator unchanged

#### Scenario: Create Evidence from a retrieval result
- **WHEN** an Agent turns a Retrieval candidate into Evidence
- **THEN** Folio copies the validated Page/Revision and source-span locator contract rather than retaining the candidate's Chunk identity as the durable source

### Requirement: Link stable Citations to messages and Evidence
A persisted Citation SHALL have a stable application-generated ID and a unique structured anchor within one message. Citation, message, Evidence, Session, and Turn ownership SHALL be constrained to the same Session and Turn. One message MAY contain multiple Citations; one Citation MAY reference multiple Evidence records; and one Evidence record MAY be referenced by multiple Citations in its owning Turn. Display numbering SHALL be derived per message and SHALL NOT be used as identity.

#### Scenario: Render stable citation anchors
- **WHEN** an authorized user reads a message containing Citations
- **THEN** Folio renders each anchor from its stable Citation ID and computes any visible number from that message's citation order

#### Scenario: Cite several sources for one conclusion
- **WHEN** one conclusion is supported by multiple retained Evidence records
- **THEN** one Citation can resolve to all linked Evidence records without merging their source identities

#### Scenario: Reuse one Evidence at several positions
- **WHEN** the same Evidence is cited at more than one message position in one Turn
- **THEN** each position has a distinct stable Citation ID while all references point to the same Turn-scoped Evidence ID

#### Scenario: Scope Evidence deduplication to one Turn
- **WHEN** two candidates in one Turn have the same normalized Page, Revision, and complete locator, or the same source is used by a later Turn
- **THEN** the first Turn reuses one Evidence ID, while the later Turn stores an independent Evidence record

#### Scenario: Reject an invalid citation link
- **WHEN** a Citation references an Evidence outside the authenticated owner's Workspace or Session, or outside the allowed Turn provenance
- **THEN** Folio rejects the Citation and persists no cross-scope link

### Requirement: Resolve exact source under current authorization
Evidence resolution SHALL authorize the current owner and Workspace, require the source Page to be active, and read only the recorded Revision and verified locator within one consistent authorization/read boundary. It SHALL NOT substitute the latest Revision.

#### Scenario: Read an older captured Revision
- **WHEN** the Page has a newer current Revision but the captured Revision remains available and the owner remains authorized
- **THEN** Folio returns the captured Revision's exact Page, Block, or fragment source

#### Scenario: Preserve identity after rename or move
- **WHEN** the source Page is renamed or moved while its Revision remains available
- **THEN** the Citation still resolves by stable Page/Revision identity and displays only currently authorized title and path metadata

#### Scenario: Withhold unavailable or revoked sources
- **WHEN** the Page is in the Recycle Bin, permanently deleted, outside current authorization, or its captured Revision/locator no longer verifies
- **THEN** Folio returns a non-disclosing unavailable state and withholds title, path, and body details

#### Scenario: Avoid an authorization/read race
- **WHEN** access is revoked or the Page is trashed/deleted concurrently with an Evidence read
- **THEN** the response is authorized and resolved from one shared Knowledge consistency boundary, or fails closed without returning partial source data

### Requirement: Commit Evidence and Citations atomically with successful Turns
Eligible durable Evidence and Citation records SHALL commit in the same database transaction as their successful Session Turn and business messages. Before commit, Folio SHALL revalidate every formal Page/Revision in the frozen Run source map under the Workspace write boundary; if any source is no longer available, the complete Turn commit SHALL fail. Failed or cancelled Runs SHALL NOT create formal Evidence or Citations.

#### Scenario: Commit a cited successful Turn
- **WHEN** a successful Turn includes eligible Evidence and Citation candidates validated against its frozen source map
- **THEN** the Turn, business messages, Evidence, source spans, Citations, and links become visible together

#### Scenario: Refuse a successful Turn after a frozen source becomes unavailable
- **WHEN** a frozen Run source is trashed, permanently deleted, or otherwise unavailable before the successful-Turn transaction acquires its Workspace write boundary
- **THEN** Folio revalidates the exact Page/Revision and aborts the complete Turn commit without persisting a message, Evidence, Citation, or Proposal from that Run

#### Scenario: Roll back failed evidence persistence
- **WHEN** any Evidence, Citation, or Turn write fails
- **THEN** no part of that Turn's formal Evidence/Citation commit becomes visible

#### Scenario: Discard evidence from a failed or cancelled Run
- **WHEN** a Run fails or is cancelled before successful Turn commit
- **THEN** its Evidence candidates and Citation candidates remain non-durable and are discarded with the Run

### Requirement: Do not persist transient material as Evidence
Run-level editor text, selections, pasted text, or uncertain derivatives SHALL NOT be converted into durable Evidence or Citation sources. A Citation SHALL link only to eligible formal Evidence with reliable provenance.

#### Scenario: Reject transient source evidence
- **WHEN** an Evidence candidate points to editor text, an editor selection, pasted material, or content with uncertain derivation
- **THEN** Folio omits it from durable Evidence and does not create a Citation link to it

### Requirement: Keep Evidence subordinate to Session lifecycle
Evidence and Citation records SHALL be owned by one Session and SHALL NOT prevent Knowledge Page or Revision deletion. Deleting the Session SHALL delete its Evidence and Citation data without changing Knowledge, Context, or other Sessions.

#### Scenario: Permanently delete the source Page
- **WHEN** Knowledge permanently deletes a Page referenced by historical Evidence
- **THEN** Page deletion succeeds and Evidence remains as a non-blocking opaque reference that resolves as unavailable

#### Scenario: Delete the owning Session
- **WHEN** an owner confirms Session deletion
- **THEN** its Evidence, spans, Citations, and Citation links are removed with that Session while Knowledge and Context remain unchanged
