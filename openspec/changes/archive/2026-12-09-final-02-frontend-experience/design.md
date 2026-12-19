# Design

## Context

`frontend/src/knowledge-workspace.tsx` currently owns the desktop shell, selected Page, tree/sidebar, Agent visibility and width, plus the document view. `WorkspaceAgentPanel` in `frontend/src/session-panel.tsx` owns Session selection, the assistant-ui runtime, streaming transcript, tool activity, Research review, Proposal, Editing draft, and Curator components. Tool activity is rendered in the assistant-ui message stream; some Curator views and the `AgentPagePeek` are separate render paths. The stylesheet `frontend/src/workspace-redesign.css` has accumulated breakpoint overrides, including both 900px and 640px rules.

The existing design baseline is `docs/architecture/final-02-frontend-experience-design.md`. This change turns that baseline into testable behavior and adds the approved shared-host, historical reopening, state preservation, user-controlled scrolling, and flushSync constraints. No backend or durable data contract is needed.

## Goals / Non-Goals

**Goals:**

- Keep a stable three-region desktop shell and assign large reviewable artifacts to the center work area.
- Reuse one artifact navigation/loading/error host while keeping artifact content and existing authorized actions with their current domain components.
- Preserve editor, chat, and Run state during view changes.
- Make conversation scrolling predictable and make the workspace usable as a single-view layout on narrow screens.
- Diagnose the existing React warning with source-level evidence instead of hiding it.

**Non-Goals:**

- No new Agent, Knowledge, Retrieval, Proposal, or Curator capability; no business rule, API, permission, database, or durable persistence changes.
- No new UI framework, no stable BlockNote editor rewrite, no new artifact persistence service, and no mobile-specific product feature beyond responsive access to the existing views.
- No unrelated cleanup of all frontend styles or redesign of non-workspace routes.

## Decisions

### 1. Keep one shell and place ArtifactHost inside the primary work area

The workspace shell remains the owner of navigation, primary work area, and Agent conversation. The center area chooses between the current document view and a shared artifact host. Existing artifact renderers remain domain-owned children: the host handles title/back/close, loading, unavailable/error states, and focus restoration; the selected renderer handles report, candidate, Proposal, Curator, or map content and existing actions.

Conversation renderers emit a typed artifact reference through a parent callback. The reference is limited to a supported artifact kind, its stable persisted identifier when one exists, and its originating message/turn identity. It is not a caller-controlled permission claim. The renderer loads through existing query/API services and existing server authorization. No content is copied into a new client registry to make historical artifacts appear persistent.

Alternatives considered: leaving every long artifact inline continues to consume chat space; separate side panels per Agent create competing navigation and scroll models; building a new general artifact backend changes persistence and authorization without need. The single host is a frontend composition boundary only.

### 2. Make workspace view state ephemeral and preserve the underlying editor subtree

The shell owns a small discriminated view state, conceptually `document` or `artifact` with an `ArtifactRef`. Page selection, PageEditor identity, local draft state, Session selection, Run runtime, and transcript remain owned by their existing owners. Opening an artifact changes only the active center view. Prefer keeping the underlying document/editor subtree mounted and inert/visually suspended while the host is active; if a specific editor lifecycle prevents that, capture and restore its in-memory state without triggering save, discard, or navigation. Closing restores the previous center view and focus target.

This state is intentionally not a new database record. Reload returns to the normal workspace view; persisted artifacts remain reopenable from their historical message references. Existing data APIs and permission checks remain authoritative.

### 3. Separate compact conversation summaries from full work products

Ordinary assistant text, short tool activity, a concise plan/progress summary, and expandable Citation details remain in the conversation. Full research reports, document candidates, Proposal diffs, Curator organization plans, and knowledge relationship maps open in ArtifactHost. The chat card remains a small launcher/status summary and reflects the real originating Run state. The host does not create a parallel Run state or infer success from whether it is open.

### 4. Use one chat scroll owner and explicit follow-latest behavior

The transcript owns one primary vertical scroll container; the composer remains outside that scrolling region and fixed to the bottom of the Agent panel. While the user remains at the latest position, new events may keep the latest content in view. Once the user scrolls upward, streaming events, inline expansion, and artifact open/close must not move the reader; a visible return-to-latest affordance resumes following. Anchor preservation is based on scroll geometry/message identity, not unconditional `scrollTop = scrollHeight` on every render.

### 5. Consolidate responsive behavior into shared layout tiers

Use a single source of truth for workspace breakpoints and shared CSS custom properties. Wide desktop retains three columns. Compact desktop keeps the same roles while allowing the Agent panel to collapse. At the narrow-layout threshold (initial target: 900px), switch to one active primary view, a navigation drawer, and explicit Knowledge/Agent switching; do not leave a reserved sidebar or hidden panel column. Smaller screens (initial target: 640px) refine spacing and controls, not the column model. Verify both crossing directions and artifact-open state at all required viewport sizes.

The exact CSS token names may follow existing conventions. No UI dependency is introduced. Existing color, type, spacing, radius, focus, and motion tokens are consolidated only as needed by this workspace work.

### 6. Treat flushSync as an evidence-led defect investigation

FINAL-01.1 recorded the warning in Vite/Playwright logs but did not identify a stack or owner. UI-01 must reproduce it in a browser, capture console stack/source maps, and correlate the event with a specific render or interaction. If the call path is Folio-owned, move the update to a valid event/effect/scheduling boundary and add a regression check. If it is emitted by a locked third-party package, record the exact package/version and reproducible path, evaluate a narrow compatible workaround or upstream report, and retain the warning as an explicit limitation if no safe fix exists. Do not blanket-filter console errors or upgrade dependencies solely to silence it.

### 7. Keep the existing UI and business contracts

Use React, current CSS, assistant-ui, BlockNote, and existing query/API integrations. Work products that require data continue to use their existing services. Opening/closing a view does not save a Page, accept a Proposal, execute a Curator plan, or alter a Run. No schema or Alembic change is planned.

## Component and state model

```text
KnowledgeWorkspace (desktop shell, selected Page, nav state, center view)
├── KnowledgeNavigation (tree/search/recent/trash; drawer on narrow screens)
├── PrimaryWorkspace
│   ├── DocumentView (existing PageEditor/read view; remains mounted while suspended)
│   └── ArtifactHost (one shared shell)
│       ├── artifact reference resolver / existing authorized query
│       ├── report renderer
│       ├── Editing candidate / Proposal renderer
│       └── Curator plan / relationship map renderer
└── WorkspaceAgentPanel (existing Session/Run owner)
    ├── ConversationViewport (single primary scroll container)
    ├── inline answers, activity summaries, plan summaries, Citation details
    └── fixed composer
```

```mermaid
flowchart LR
  Msg[Historical or live message] --> Ref[Typed ArtifactRef]
  Ref --> Shell[KnowledgeWorkspace view state]
  Shell --> Host[Shared ArtifactHost in center]
  Host --> Auth[Existing query and API authorization]
  Auth --> Renderer[Domain artifact renderer]
  Renderer --> Action[Existing explicit create / accept / execute action]
  Shell -->|close or back| Doc[Restored document/editor]
  Agent[WorkspaceAgentPanel] -->|Run and transcript state unchanged| Shell
```

The view state contains only active surface and the active artifact reference plus a return target/focus identity as needed. It does not duplicate Page bodies, draft contents, Session history, Run status, or authorization grants. Existing query cache may provide already fetched content, but is never the authority for access.

## Tasks and verification strategy

The five groups in `tasks.md` form independent implementation slices with tests in the same group. UI-01 establishes a current screenshot/console baseline and resolves the source attribution for `flushSync`. UI-02 introduces the view-state/host contract and tests preservation/reopen behavior. UI-03 consolidates conversation layout and user-controlled scrolling. UI-04 unifies responsive tiers and existing visual tokens. UI-05 performs cross-agent integration and screenshot review at the agreed viewport matrix. Playwright should use existing real API test environments and persisted artifact fixtures; deterministic frontend fixtures are suitable only for rendering contracts, not substitutes for domain authorization or Agent execution tests.

Required browser viewports: 1920×1080, 1440×900, 1280×720, 900×700, 640×800, and 390×844. Preserve the existing workspace, Session, Proposal, Citation, Editing, and Curator assertions. Visual screenshots require manual inspection for hierarchy, legibility, scroll behavior, and state restoration.

## Risks / Trade-offs

- [Keeping the editor mounted while a different center view is visible may affect focus and accessibility] → Use `inert`/hidden semantics correctly, restore focus on close, and test keyboard navigation and draft persistence.
- [Historical artifact references may outlive an artifact or its authorization] → Resolve through existing APIs and render an unavailable state without exposing cached restricted content.
- [A single scroll region may conflict with current portal-based assistant-ui transcript mounting] → Retain assistant-ui runtime ownership, move only the viewport composition, and test message order, streaming, cancellation, and scroll anchors.
- [A responsive layout may accidentally preserve hidden grid tracks or create nested scrolling] → Test all specified widths and assert computed columns, overflow, focusability, and one chat scroll owner.
- [The flushSync source may be in an upstream dependency] → Do not silently suppress it; document exact evidence and the narrowest safe mitigation or open limitation.

## Migration Plan

No database/API migration. Implement behind existing workspace composition and preserve route/API contracts. Each UI slice retains the existing flows. Rollback consists of reverting the relevant frontend slice; no persisted user data is transformed.

## Open Questions

None. Breakpoint thresholds are implementation defaults recorded above and can be adjusted from the required browser matrix without changing product behavior.
