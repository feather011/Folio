# Proposal

## Why

Real research runs read a Page under one research dimension and later fail when another dimension uses that same verified source. Repeating a read consumes the bounded context and tool budget without improving source identity or authorization.

## What Changes

- Allow a verified, successfully read Run source to be assessed for another dimension without issuing a duplicate read.
- Keep directory metadata, unverified search results and fabricated identities ineligible for cross-dimension reuse.
- Preserve per-dimension relevance assessment, required Citations, frozen revisions, dynamic source authorization, and honest gaps.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `research-agent`: Allow explicitly assessed reuse of a previously read source across research dimensions.

## Impact

ResearchState and its synthesis guidance, deterministic tests and isolated real-provider evaluations. No schema migration, new Agent loop or change to permission rules.
