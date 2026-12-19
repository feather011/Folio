# Tasks

## 0. Apply gate and capability contract

- [x] 0.1 Before changing code, verify the Folio V2 Change has explicit user acceptance and authorized Sync/Archive; record the final active Run input contract and verify `openspec validate --all --strict` passes on that baseline.
- [x] 0.2 Add the frozen per-Run Web-enabled flag and server capability registration; verify with Pytest that it defaults on for Research, can be turned off before admission, is immutable after admission, and Web tools are absent from disabled Runs and non-Research modes.
- [x] 0.3 Add truthful web-enabled/external-query status to the existing Research composer without a provider settings workspace; verify default state, disable state, keyboard operation, and no network call when disabled with Vitest and Playwright.
- [x] 0.4 Before implementing Web Read persistence, trace native Pydantic AI history serialization, business messages, tool results, streamed events, logs, and diagnostics; add a regression fixture containing a unique full-page marker and prove the body cannot persist outside the permitted bounded excerpt store.

## 1. Free Web Search providers

- [x] 1.1 Implement the Tavily keyless HTTP adapter and Exa keyless Streamable HTTP MCP adapter behind one server-owned provider contract; verify provider response parsing, timeouts, malformed responses, and rate-limit handling with deterministic adapter tests and no credential configuration.
- [x] 1.2 Implement free-only ordered fallback, bounded result normalization and URL deduplication; verify provider limits advance only to another configured free provider, never call a paid provider, and return a truthful unavailable result when all free providers fail.
- [x] 1.3 Bind search candidates to the active Run's SourceLedger and keep provider snippets transient; verify a candidate from another Run cannot be read or cited and provider titles/snippets do not become durable evidence.
- [x] 1.4 Add opt-in real Tavily keyless and Exa MCP probes using fixed English and Chinese queries; record timestamp, request latency, response status, top results and current provider limits in the validation report without treating the small sample as a quality benchmark.

## 2. Safe public HTML reader

- [x] 2.1 Implement URL validation, DNS/IP classification and pinned outbound connections; verify IPv4/IPv6 private and reserved addresses, URL credential tricks, alternate encodings, DNS rebinding, mixed public/private DNS answers and unsafe redirect targets are rejected before connection.
- [x] 2.2 Implement bounded redirect handling, HTTP/HTTPS-only HTML content checks, timeout and decoded-byte limits; verify redirect cap, non-HTML responses, compressed oversized bodies, slow responses and network failures do not yield partial verified sources.
- [x] 2.3 Implement bounded HTML title/body extraction with no script execution or subresource loads; verify title, article/body text, boilerplate removal, malformed encoding, prompt-injection text treated as untrusted data, and deterministic extraction fingerprints.
- [x] 2.4 Verify a real public HTML page can be read through the SafeHtmlReader and that a locally hosted SSRF fixture cannot be reached; document any proxy/network path that must fail closed.

## 3. External Evidence, Citation and lifecycle

- [x] 3.1 Add external-source, excerpt and Citation-association ORM/migration structures with owner/Workspace/Session/Turn constraints; verify SQLite schema, real isolated PostgreSQL constraints, one Alembic head and existing database tests.
- [x] 3.2 Extend SourceLedger and successful-Turn persistence to save only cited/retained external identities and bounded excerpts; verify internal and external sources can share a Citation anchor, unused candidates are not persisted, full HTML/text never persists through native history/tool results/events/logs, and failed/cancelled/rolled-back Runs leave no external records.
- [x] 3.3 Extend citation resolution and deletion; verify owner/Session isolation, available source details, unavailable historical anchors after deletion, purge of URL/title/excerpts, a non-content deletion marker and preserved Citation association, Session cascade, and saved Knowledge Pages are not silently rewritten.
- [x] 3.4 Extend SQLite-to-PostgreSQL offline migration and parity checks for the new tables; verify empty legacy databases, complete internal/external Citation and report-save binding fixtures, transaction rollback and repeat-safe migration on isolated databases.

## 4. Research loop and report Page save

- [x] 4.1 Integrate Web Search/Read with the existing ResearchState and Runtime budgets; verify gap-directed search, sufficient-evidence stopping, web-disabled behavior, no search after synthesis, cancellation, tool request limits and citation validation using TestModel plus deterministic provider fixtures.
- [x] 4.2 Add external Citation display and source deletion interaction to the Session UI; verify actual API resolution, URL/excerpt display, deleted-source unavailable state, error/loading states and no provider result shown as read evidence with Vitest and Playwright.
- [x] 4.3 Add read-only report preview, title/Folder selection and explicit Save/Cancel flow; verify no Page write on cancel, unavailable destination or failed source revalidation, and that Save creates a new Page with report and actual source links at the end through the Knowledge write service.
- [x] 4.4 Make report Page creation transactionally include the request-binding ledger, Page, initial immutable Revision, links and Retrieval intent; bind idempotency to owner/Workspace/Session/source Turn/title/destination/report fingerprint/source-dependency fingerprint, and verify parameter mismatch conflicts, concurrent duplicate requests return one Page, failure injection rolls back all records, same-request retry returns the original Page, and replay never recreates a Page permanently deleted after creation.
- [x] 4.5 Verify the report save path does not invoke Editing Run, Proposal APIs or Agent write tools; verify ordinary Editing Proposal flows and Research read-only tool registration still pass regression tests.
- [x] 4.6 Serialize report creation against external-source deletion and destination Folder move/trash/permanent deletion using the existing Workspace-then-Session lock order and one caller-owned transaction; verify both race outcomes on real PostgreSQL and prove a deleted-source marker blocks save while a Page committed before source deletion remains independent.

## 5. Integration, security and acceptance

- [x] 5.1 Add real-API Playwright coverage for Research web toggle, search/read activity, Citation detail and deletion, report preview, folder selection, cancel, confirmed Page creation, refresh persistence and duplicate request retry using isolated test data.
- [x] 5.2 Run SQLite and real isolated PostgreSQL migrations/integration suites, including source authorization races, successful-Turn atomicity, Page save transaction rollback, report-save source/destination races and legacy Knowledge/Session/Retrieval/Proposal regression.
- [x] 5.3 Run Pytest, Vitest, Playwright, TypeScript, Vite production build and `openspec validate --all --strict`; record live-provider tests separately from deterministic tests and list any skips or provider limits.
- [x] 5.4 Complete requirement-to-code-and-test traceability for every scenario in this Change; review SSRF, data retention, permissions, failed-provider fallback, report-write boundaries and V2 prerequisites before user acceptance. See `docs/validation/rsa-02-traceability.md` and `docs/validation/rsa-02-final-report.md`.
- [x] 5.5 Verify outbound search requests contain only bounded normalized query data and protocol metadata, exclude internal excerpts, credentials and sensitive configuration, and never log query/body/secrets; verify UI disclosure and accurately describe minimization as non-absolute DLP.
