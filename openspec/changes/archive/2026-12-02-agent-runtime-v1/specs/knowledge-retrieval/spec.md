# Spec Delta

## ADDED Requirements

### Requirement: Execute Agent retrieval modes independently
The Knowledge Retrieval application boundary SHALL provide an explicit server-selected keyword-only or semantic-only path for authorized Agent tools. A mode SHALL execute only its matching ranker and SHALL NOT invoke another mode implicitly; the existing user-facing hybrid endpoint SHALL retain its established hybrid ranking and literal-degraded behavior.

#### Scenario: Keyword-only retrieval is selected
- **WHEN** an authorized Agent invokes keyword search with a server-resolved active Page scope
- **THEN** Folio uses keyword ranking and keyword literal fallback only, and does not generate query embeddings or run vector ranking

#### Scenario: Semantic-only retrieval is selected
- **WHEN** an authorized Agent invokes semantic search with a server-resolved active Page scope
- **THEN** Folio uses vector ranking only and does not run pg_trgm, title/link matching, or literal fallback

#### Scenario: Semantic coverage is incomplete
- **WHEN** the semantic-only request scope contains an active Page without a complete current Generation
- **THEN** Folio returns an explicit incomplete/unavailable status with no candidates rather than using keyword fallback

#### Scenario: Existing hybrid search remains unchanged
- **WHEN** a client invokes the existing user-facing Retrieval endpoint without an Agent method selector
- **THEN** Folio preserves its existing weighted hybrid ranking and whole-request literal fallback semantics

### Requirement: Keep Agent retrieval scope server-authorized
Single-mode Retrieval SHALL accept only the authenticated actor and a server-resolved authorized scope, then apply owner, Workspace, lifecycle and current-Revision filters in the database query. Callers SHALL NOT choose a Dataset, Page outside the frozen scope, Generation, or underlying index identity.

#### Scenario: Reject an out-of-scope Page
- **WHEN** an Agent tool supplies a Page ID outside its frozen authorized scope
- **THEN** the service rejects it without querying or returning that Page's chunks or title

#### Scenario: Return only current authorized revisions
- **WHEN** a candidate's indexed Revision or authorization changes during the Retrieval request
- **THEN** the service follows the existing final consistency revalidation contract and returns no stale or unauthorized candidate
