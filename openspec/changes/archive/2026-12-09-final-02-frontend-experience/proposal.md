# Proposal

## Why

Folio's three-column workspace already supports Knowledge and three Agent modes, but long reports, proposals, maps, and other products do not yet share a clear presentation boundary. This change gives the main work area and conversation distinct responsibilities, protects in-progress user state, and makes the same workflows usable on narrow screens.

FINAL-01.1 has restored and recorded the engineering regression baseline. FINAL-02 can now be specified against that baseline without folding in unrelated business or backend work.

## What Changes

- Keep the left Knowledge navigation, center primary work area, and right Agent conversation as the desktop information architecture.
- Add a shared workspace view state and ArtifactHost for complete research reports, document candidates, Proposal diffs, Curator plans, and knowledge maps.
- Keep ordinary chat, short tool activity, plan summaries, and expandable Citation details in the conversation; open large artifacts in the center work area.
- Preserve the selected document, editor draft, chat scroll position, and active Run while an artifact is opened or closed.
- Allow persisted artifacts to be reopened from historical messages.
- Keep one primary chat scroll region with a fixed composer and pause automatic following when the user reads older messages.
- Consolidate responsive breakpoints; use navigation drawers and single-view switching on narrow screens.
- Diagnose the existing React `flushSync` browser error and fix its source where Folio owns the cause, or document a bounded upstream limitation and mitigation when it does not.
- Unify existing visual tokens and interaction states without introducing a UI framework, rewriting the stable BlockNote editor, or changing Agent business, API, authorization, or persistence contracts.

## Capabilities

### New Capabilities

- `workspace-experience`: Workspace layout, ArtifactHost presentation, preservation of in-progress UI state, chat scrolling, historical artifact reopening, and responsive view switching.

### Modified Capabilities

None. The change specifies frontend presentation and local view-state behavior; it does not alter Knowledge, Agent Runtime, Proposal, Research, or Curator business contracts.

## Impact

- Frontend composition and styles in `frontend/src/knowledge-workspace.tsx`, `frontend/src/session-panel.tsx`, `frontend/src/workspace-redesign.css`, and associated components and tests.
- Existing persisted artifact and history APIs are consumed as-is; no API, database, permission, or durable data migration is planned.
- Affected verification includes Vitest, existing Playwright flows, and a viewport matrix with screenshots. The React warning investigation must retain console evidence and must not hide the warning with blanket filtering.
