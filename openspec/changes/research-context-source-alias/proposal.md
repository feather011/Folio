## Why
Research can stop exploration before its existing context management is attempted. Run-local UUID identities also impose avoidable model mapping burden.

## What Changes
- Before Research soft stopping, compact only safely bounded old discovery metadata while preserving evidence, identities, and actual authorization checks.
- Allow run-local source aliases resolved deterministically to SourceLedger identities without changing evidence eligibility.
- Keep all hard budgets, request limits, model evidence selection and transaction boundaries.

## Capabilities
### New Capabilities
- `research-context-source-alias`: Research context and model-facing source identity behavior.
### Modified Capabilities

## Impact
Research Runtime, SourceLedger, tools, output normalization, tests and isolated evaluations; no database migration.
