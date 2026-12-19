# Design

## Context

StructuredAnswer stores a codepoint offset supplied by the model. Real R08 returned multiple Citations at offset zero while prose displayed unrelated abbreviated source IDs. The user-facing Citation contract already requires stable, accurate message locations.

## Goals / Non-Goals

Deterministically locate Research citations while maintaining source authenticity and authorization. Do not alter historical messages, implement semantic fact-checking, accept unverified sources, or rewrite the Pydantic AI execution loop.

## Decisions

1. Ask the model to place `[[cite:label]]` immediately after the supported claim, with a unique short label matching each `anchor_key`. Labels are temporary and never source identities.
2. Before the model output validator resolves sources, match every visible marker with one Citation manifest; remove markers and compute offsets using Python Unicode codepoints. Repeated labels produce distinct server-generated anchors bound to the same verified sources. Reject malformed, unknown, code-only and missing markers. Never infer source identity from Markdown display numbers or text.
3. Reuse the existing Markdown marker parser for validation, compare all visible occurrences with raw matches, and reject markers in code. Bound total markers to 100. Existing source and excerpt validation remains authoritative, and current authorization is revalidated before commit.
4. Scope normalization to Research output validation. Historic stored messages and other modes keep their existing contracts. Correctable malformed output produces bounded native ModelRetry; no new retry loop or increased budget.

## Risks / Trade-offs

Models may need additional output corrections, and strict markers can reduce completion rate. This is preferable to claiming imprecise offsets are verified. Real-model output quality and citation support still require human evaluation.
