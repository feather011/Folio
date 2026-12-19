# Proposal

## Why

Real Research reports have valid Citation source identities but all message offsets at zero, with opaque source-ID fragments in the prose. This prevents readers from reliably associating citations with the claims they support.

## What Changes

- Use short inline markers and a matching structured Citation manifest for Research outputs.
- Compute Unicode codepoint offsets on the server after removing markers; reject malformed, missing, duplicated or unknown mappings before commit.
- Preserve existing source eligibility, exact Revision, current authorization, excerpt and transactional checks.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `research-agent`: Require verifiable inline citation anchors in generated reports.

## Impact

Research output normalization and tests; no stored schema, Agent loop or external dependency changes. Historical messages remain readable.
