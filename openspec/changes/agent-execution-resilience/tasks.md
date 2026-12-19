# Tasks

## 1. Baseline and limits

- [x] 1.1 Verify prior uncommitted large-page and budget fixes against current frozen source and authorization contracts.
- [x] 1.2 Define configurable provider-compatible resource limits, cumulative accounting and database deadline with SQLite/PostgreSQL and offline migration compatibility.

## 2. Recovery and evidence

- [x] 2.1 Implement classified bounded provider and tool recovery without replaying unknown outcomes or nesting SDK retries.
- [x] 2.2 Implement bounded same-Run recovery for confirmed pre-dispatch provider connection failures; retain all durable budget charges and fail closed for unknown request outcomes. Arbitrary checkpoint/Run replay is not supported.
- [x] 2.3 Deliver bounded page continuation with exact Unicode source locators and eligibility checks.
- [x] 2.4 Implement independent validation and atomic partial candidate persistence with explicit non-success state.

## 3. Execution and subscription

- [x] 3.1 Separate process-owned execution from subscriptions and implement authenticated reconnect, status and explicit cancellation.
- [x] 3.2 Add redacted execution/recovery diagnostics and user-visible bounded recovery/terminal states.
- [x] 3.3 Add an explicit partial-candidate UI state that displays only independently validated durable candidates as non-success outcomes.

## 4. Verification

- [x] 4.1 Execute deterministic fault injection for provider, tools, output, budget, cancellation, lease, authorization and commit races.
- [x] 4.2 Exercise Research, Editing and Curator through real APIs and current-schema SQLite/PostgreSQL.
- [x] 4.3 Run full backend, frontend, browser, build and OpenSpec checks; record evidence and limitations.
- [x] 4.4 Run isolated deployment smoke checks with the configured local model service available; record evidence and limitations.
- [x] 4.5 Audit low configured request caps and preserve the final Research synthesis reserve.
