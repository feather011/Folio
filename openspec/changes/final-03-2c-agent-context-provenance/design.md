# Design

## Context

FINAL-03.2B observed accumulated tool results consuming 16k–17k estimated input tokens. E01's Proposal listed one source while its Ledger contained 60 formal Page/Revision identities, including directory metadata; the transaction safely rejected it.

## Goals / Non-Goals

**Goals:** Reduce reusable tool-output pressure, preserve model protocol and trusted provenance, automatically bind every model-visible authorized formal source, and retain hard request limits.

**Non-Goals:** New Agent loop, database schema, Retrieval ranking, model budget increase, silent truncation of evidence, or weaker authorization.

## Decisions

1. Transform a request-local copy only. Preserve user instructions, messages and each tool call/result pair; replace eligible older tool-result payloads with explicit omission markers. Never alter Session history, SourceLedger, Evidence, Citation or source authorization. Keep the most recent needed results and allow rereading authorized sources. Recount the complete request with the existing trusted counter; safely fail if it still exceeds budget. Never present an omission as evidence.
2. Bound or summarize only deterministic structure, not model-authored factual summaries. Any current oversized result that cannot safely be returned within the complete-request envelope fails safely; no partial raw source may be misrepresented as complete.
3. Treat every actually model-visible formal Page/Revision as a retention dependency, whether metadata or content; metadata never becomes Citation merely through automatic binding. Candidate creation binds the deduplicated ledger identities server-side after authorization and checks all source eligibility. No candidate body is saved for transient, sensitive or unclassified inputs.
4. Commit revalidates current authorization and requires the candidate dependencies to cover the then-current Ledger. Any new source after candidate creation causes safe transaction rejection; no silent dependency weakening. Existing revision, deletion, source clearing, and permissions apply to every bound identity.
5. Diagnostic counts and synthetic provenance evidence remain in isolated evaluation output. Reuse existing session, proposal and retrieval infrastructure; no migrations.

## Risks / Trade-offs

- Omitting an older tool payload can reduce model awareness; explicit markers and authorized rereads keep this observable. Retaining SourceLedger conservatively protects even previously visible data.
- Binding metadata may make candidate access depend on many Pages and increase source checks; this preserves the current strict lifecycle semantics pending a separately reviewed metadata storage design.
- Full request accounting is authoritative; independent component estimates are nonadditive.
