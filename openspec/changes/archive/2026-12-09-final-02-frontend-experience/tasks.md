# Tasks

## 1. UI-01 — Baseline, state ownership, and flushSync diagnosis

- [x] 1.1 Record the current desktop/narrow viewport screenshots and interaction baseline for document reading/editing, each Agent mode, and a long Curator artifact; verify the artifact is visible in the existing route and record console/network output without filtering errors.
- [x] 1.2 Reproduce the React `flushSync` warning in a browser, capture its call stack/source-mapped origin and triggering interaction, then fix a Folio-owned cause with a focused regression test or record exact upstream package/version evidence and a narrow mitigation/known limitation; verify no blanket console suppression is added.
- [x] 1.3 Map current owner and lifetime for selected Page, editor draft, Session, Run, transcript scroll, and artifact payload; add a short implementation note to the change's validation report and verify proposed view state does not duplicate persisted/domain state.

## 2. UI-02 — Shared ArtifactHost and workspace view state

- [x] 2.1 Add the shell-owned document/artifact view state and shared ArtifactHost; verify opening a supported artifact switches only the center work area and reuses shared loading, error, unavailable, close, and focus behavior.
- [x] 2.2 Connect Research report, Editing candidate/Proposal diff, and Curator plan/relationship map through typed artifact references and existing authorized APIs; verify existing explicit create/accept/execute actions remain the only write paths.
- [x] 2.3 Preserve the mounted document/editor state, unsaved draft, selected Page, active Run, and originating message while opening/closing artifacts; add component/Playwright tests that assert these states survive without save/discard or Run restart.
- [x] 2.4 Add open actions for durable artifacts in historical messages; verify after reload they resolve the same artifact through existing authorization, and deleted/unavailable artifacts show a non-disclosing state.

## 3. UI-03 — Conversation hierarchy and scroll behavior

- [x] 3.1 Keep ordinary answers, compact tool activity, concise plan summaries, and expandable Citation details in the conversation while routing full reports, candidates, Proposal diffs, Curator plans, and maps to ArtifactHost; verify each supported artifact type has a clear launcher in its originating message.
- [x] 3.2 Consolidate the transcript into one primary scroll region with a fixed composer; add browser tests that stream content while reading older messages and verify scroll position is preserved until the user returns to latest.
- [x] 3.3 Verify expand/collapse of tool and Citation details plus artifact open/close does not create nested primary chat scrolling, move the reading anchor, or obscure the composer.

## 4. UI-04 — Responsive layout and visual consistency

- [x] 4.1 Consolidate workspace breakpoints into shared tokens and remove conflicting overrides that leave hidden columns; verify narrow widths use a navigation drawer and single active Knowledge/Agent view without horizontal overflow.
- [x] 4.2 Apply existing visual tokens consistently to navigation, document/ArtifactHost, Agent conversation, focus, disabled, loading, error, and unavailable states; verify BlockNote editor behavior and its document schema remain unchanged.
- [x] 4.3 Test breakpoint transitions in both directions with an open artifact, selected document, draft, and active Run; verify state remains intact and keyboard focus returns to the expected control.

## 5. UI-05 — Cross-agent integration and visual acceptance

- [x] 5.1 Run focused Vitest and Playwright tests for workspace view state, artifact renderers, historical reopening, chat scroll, and narrow view switching; verify existing Knowledge, Session, Citation, Proposal, Editing, Research, and Curator assertions remain intact.
- [x] 5.2 Capture and inspect screenshots at 1920×1080, 1440×900, 1280×720, 900×700, 640×800, and 390×844 for empty workspace, document read/edit, Agent conversation, and representative large artifacts; verify legibility, hierarchy, overflow, and state restoration visually.
- [x] 5.3 Run TypeScript, Vite production build, full Vitest, relevant/full Playwright, and `openspec validate --all --strict`; record actual results, skipped tests, console limitations, and a requirement-to-evidence trace in the final validation report.
- [x] 5.4 Review the implementation against every `workspace-experience` requirement and scenario; verify no Agent business, API, authorization, database, or persistence contract changed.

## Workflow follow-up

- Sync and archive this change only after the user completes visual and functional acceptance.

## 6. FINAL-02.1 — Visual and interaction finish

- [x] 6.1 Consolidate scope, mode, web, tools, run status, and message input into one Agent Composer surface without changing the chat scroll owner.
- [x] 6.2 Improve shared typography, spacing, text contrast, navigation hierarchy, empty states, save feedback, and run status readability.
- [x] 6.3 Flatten duplicate ArtifactHost headings and outer card framing while retaining each artifact's review controls and content hierarchy.
- [x] 6.4 Verify desktop and narrow-screen Composer fit and artifact entry space at 1920×1080, 1440×900, 1280×720, 900×700, 640×800, and 390×844.
- [x] 6.5 Run affected Vitest and Playwright regressions, TypeScript, production build, and OpenSpec strict validation; retain before/after screenshots and update the validation report.
