# Curator Agent module map

## CUR-01 flow

```mermaid
flowchart LR
  UI[Agent panel] --> Runtime[Agent Runtime]
  Runtime --> Tool[inspect_knowledge tool]
  Tool --> Gateway[Run Tool Gateway]
  Gateway --> Fence[Run fence and frozen Workspace scope]
  Fence --> Scan[CuratorInspectionService]
  Scan --> DB[(Knowledge metadata and exact Revisions)]
  Scan --> Report[Bounded InspectionReport]
  Report --> Ledger[SourceLedger metadata identities]
  Ledger --> Runtime
  Runtime --> Event[Curator report event]
  Event --> UI
```

`curator_domain.py` defines immutable inspection, coverage, finding, and source-reference contracts. `curator_inspection.py` performs bounded, deterministic checks over the exact Pages and Revisions frozen for the Run. `RunToolGateway` verifies Run ownership, fence, capability, and active Workspace state before entering the scanner. The model receives findings and opaque Folio source IDs; source identities are recorded as metadata-only and cannot be used as body Evidence or Citation. Before a successful Turn is committed, Runtime revalidates those Page/Revision identities so later history remains subject to current access.

The report component in `frontend/src/curator-report.tsx` renders deterministic finding labels, coverage and exact source revisions. Clicking a source navigates through the existing Page navigation path. The scanner does not write Knowledge data or persist a separate scan record.

## CUR-02 flow

```mermaid
flowchart LR
  UI[Curator Session panel] --> Core[Pydantic AI Core Run]
  Core --> Search[Existing keyword / semantic tools]
  Search --> Retrieval[Authorized Retrieval API]
  Core --> Compare[compare_pages]
  Compare --> Gateway[RunToolGateway]
  Gateway --> Exact[Exact frozen Revision read]
  Exact --> Ledger[Run SourceLedger]
  Ledger --> Model[Curator semantic judgment]
  Model --> Recommend[recommend_organization]
  Recommend --> Verify[Revalidate source and Folder identity]
  Verify --> RunLocal[Run-local recommendation]
  RunLocal --> Event[Allowlisted tool-completed event]
  Event --> Cards[Comparison and recommendation cards]
  UI --> Map[Relationship map API]
  Map --> Facts[Current active Page links and shared Tags]
  Facts --> UI
```

`RunToolGateway.compare_pages` accepts only 2–5 unique Page IDs from the Run's frozen source set, reads the exact frozen Revisions under the existing Workspace UoW, verifies that each remains the current Revision, and returns bounded plain-text excerpts with stable source IDs. Retrieval stays on the already registered keyword/semantic paths; CUR-02 adds no alternate search implementation. `recommend_organization` only accepts eligible formal SourceLedger IDs, rechecks source availability and verified Folder targets, and stores the resulting suggestion in run-local dependencies. It has no Knowledge write capability.

`CuratorRelationshipService` serves current metadata only: active Pages and current Revision IDs, live Folder paths, persisted Page links, and shared Tags. It is read-only and capped at 500 Pages, 1,000 links and 5,000 Page-Tag rows. A link to a trashed or missing Page is represented only as an unavailable-target count attached to its active source; its former target identity and title are omitted. Semantic suggestions remain separately labeled, source-backed cards and never appear as persisted links.

The relationship map lives in `frontend/src/curator-relationships.tsx`; exact comparison and suggestion cards are rendered from the allowlisted `tool-completed` payload in `frontend/src/session-panel.tsx`. The API response does not copy Page bodies or persist a graph projection.

## Verification entry points

- Domain and bounded scanner: `backend/tests/test_curator_domain.py`, `backend/tests/test_curator_inspection.py`.
- Tool registration, fencing and final source revalidation: `backend/tests/test_agent_tool_registry.py`, `backend/tests/test_agent_tool_gateway.py`, `backend/tests/test_agent_tool_adapter.py`.
- Report rendering: `frontend/src/curator-report.test.ts`.
- API-backed browser flow: `frontend/tests/curator-agent.spec.ts`.
- Exact comparison, recommendation validation and map service: `backend/tests/test_curator_inspection.py`, `backend/tests/test_curator_relationships.py`.
- Relationship UI and real API-backed Curator run: `frontend/src/curator-relationships.test.ts`, `frontend/tests/curator-relationships.spec.ts`.
