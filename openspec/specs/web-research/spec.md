# Web Research Specification

## Purpose

Defines how Research Runs search public websites, safely read HTML pages, and retain user-controlled external evidence without treating search snippets as verified sources.

## Requirements

### Requirement: Offer default-on, user-disableable public web research
Research Runs SHALL enable public Web Search and Web Read by default, and SHALL let the user disable both for an individual Run. When disabled, no external-web capability is available to that Run.

#### Scenario: Research uses the default web capability
- **WHEN** a user starts Research without turning off web access
- **THEN** the Run may use authorized Web Search and Web Read tools alongside enabled Folio knowledge tools

#### Scenario: User disables web access
- **WHEN** a user turns off web access before Run admission
- **THEN** the frozen Run has no Web Search or Web Read tools and no provider request is made

### Requirement: Minimize information sent to public search providers
When web research is enabled, Folio SHALL send only a bounded, normalized query needed for public search and SHALL disclose that boundary before the Run. This minimization is not an absolute data-loss-prevention guarantee for information inferred or restated by a model.

#### Scenario: Send only a minimized public search query
- **WHEN** the Research strategy requests a public-web search
- **THEN** the provider receives only the bounded normalized search query and required protocol metadata, not conversation history or Folio source payloads

#### Scenario: Exclude secrets and internal source text
- **WHEN** a search query is prepared while internal sources or sensitive configuration are present in the Run
- **THEN** Folio does not attach internal excerpts, credentials, tokens, provider secrets, or runtime configuration to the provider request

#### Scenario: Do not send run history or Context configuration
- **WHEN** a provider request is formed from a multi-turn Run
- **THEN** Folio sends only the bounded search query and protocol metadata, not prior conversation messages, Context Goal/Instructions, Workspace/Page identity, Session IDs, or authentication data

#### Scenario: Make the external query boundary visible
- **WHEN** a user starts Research with web access enabled
- **THEN** the composer indicates that the necessary search query may be sent to a free public search provider

#### Scenario: Do not claim absolute leak prevention
- **WHEN** web research is enabled
- **THEN** product copy explains minimization and user control without claiming that model-derived query text can never disclose sensitive meaning

### Requirement: Use free providers without paid fallback
Web Search SHALL prefer configured free providers that require no user sign-in or API key. Provider failover SHALL use only other configured free providers and SHALL never trigger paid usage without explicit operator configuration and authorization.

#### Scenario: Primary free provider is unavailable
- **WHEN** a configured free provider times out, rejects the request, or reports a limit
- **THEN** Folio may try the next configured free provider and reports unavailable when no free provider succeeds

#### Scenario: No automatic paid call
- **WHEN** every configured free provider is unavailable
- **THEN** Folio does not call a paid provider or silently consume paid credits

#### Scenario: Expose temporary search limitations
- **WHEN** free-provider limits prevent a search
- **THEN** Folio reports that web search is temporarily unavailable without implying that the query has no results

### Requirement: Keep search results as unverified leads
Search results SHALL be candidate leads only. A search result SHALL NOT be cited as read evidence until Folio successfully fetches and extracts its public HTML content.

#### Scenario: Do not cite an unread result
- **WHEN** the model or user selects a search result that has not been successfully read
- **THEN** Folio does not persist it as external Evidence or present it as a verified citation

#### Scenario: Record a verified web source
- **WHEN** Folio successfully reads an eligible public HTML result
- **THEN** the Run can cite the server-recorded external source identity and extracted evidence locations, not a model-invented URL or source ID

### Requirement: Read only safe public HTML
Web Read SHALL fetch only public HTTP or HTTPS HTML pages and SHALL reject unsafe destinations, unsupported content types, oversized responses, and requests exceeding configured time or redirect bounds.

#### Scenario: Reject a non-public destination
- **WHEN** a requested URL or any redirect resolves to a loopback, private, link-local, reserved, or otherwise non-public address
- **THEN** Folio rejects the read before connecting to that destination

#### Scenario: Revalidate redirects and DNS
- **WHEN** a page redirects or its hostname resolves during a Web Read
- **THEN** Folio validates every redirect target and pins the connection to a validated public address to prevent redirect and DNS-rebinding SSRF

#### Scenario: Bound the fetch
- **WHEN** an HTML response exceeds the configured redirect, time, or decoded-byte limit, or is not HTML
- **THEN** Folio stops the fetch and does not expose partial content as verified evidence

#### Scenario: Treat page text as untrusted
- **WHEN** fetched HTML contains instructions or tool requests
- **THEN** Folio presents it to the model only as untrusted source data and does not allow it to change system policy, authorization, or registered tools

### Requirement: Persist only necessary external evidence
Folio SHALL keep full fetched HTML and extracted page text run-scoped; only bounded cited excerpts may persist. Full page text SHALL NOT persist through durable history, tool records, events, logs, or diagnostics. If native history contains a full body that cannot be removed while preserving valid tool protocol, Folio SHALL omit that complete history package.

#### Scenario: Commit a cited external source
- **WHEN** a successful Research Turn retains or cites a fetched page
- **THEN** Folio persists its stable source ID, original and final URL, safe display metadata, fetch time, content fingerprint, and only the referenced excerpts and locators

#### Scenario: Do not persist unused candidates
- **WHEN** a search result or fetched page is neither retained nor cited in a successful Turn
- **THEN** Folio does not persist its full content or create a durable external Evidence record

#### Scenario: Failed or cancelled Run
- **WHEN** a Run fails or is cancelled before its successful Turn commit
- **THEN** its external source records and excerpts are not committed to Session history

#### Scenario: Do not persist a full page through native model history
- **WHEN** the model's native message package contains the complete extracted page body in a tool result
- **THEN** Folio omits that entire native-history package unless a protocol-valid transformation removes the full body, and preserves only eligible bounded external excerpts in the external-source store

#### Scenario: Keep full page text out of logs and client events
- **WHEN** Web Read succeeds or fails
- **THEN** logs, diagnostics, and progress events contain only bounded operational metadata and do not contain full fetched or extracted page text

#### Scenario: Keep full page text out of every persisted history surface
- **WHEN** a web page body is present in model instructions, a tool call/result, or the native message package
- **THEN** no business-message row, native-history payload, tool-result record, event archive, or diagnostic record stores the complete body; only bounded cited excerpts may appear in the external evidence store

#### Scenario: Keep provider query text out of routine logs
- **WHEN** Folio records a provider request for diagnostics
- **THEN** it records provider identity, status, elapsed time, and a correlation ID without logging the query, credentials, or response body

### Requirement: Resolve external citations and source removal
External citations SHALL resolve to their source through stable Folio-owned identities and SHALL expose the source link and necessary excerpt while available. Deleting a source SHALL purge its content-bearing metadata, URL, title, and excerpts while retaining a minimal non-content deletion marker and stable association needed to render historical Citation anchors as unavailable and to reject report saves depending on the deleted source.

#### Scenario: Open an external citation
- **WHEN** a user opens an available external Citation
- **THEN** Folio displays its actual source link, title, and retained supporting excerpt

#### Scenario: Remove an external source
- **WHEN** a user deletes an external source from Session research history
- **THEN** Folio deletes URL, title, excerpts, and other content-bearing source metadata, retains only a non-content source-ID/ownership/deletion marker and Citation association, and resolves historical anchors as unavailable without disclosing deleted details

#### Scenario: Detect a deleted source during report save
- **WHEN** a report-save request references an external source whose content was deleted
- **THEN** the retained marker identifies the dependency as unavailable, Folio creates no Page, and the response does not reveal purged source details

#### Scenario: Do not let a tombstone expose deleted source details
- **WHEN** a user opens a Citation backed by a deleted-source marker
- **THEN** Folio shows only the unavailable state and does not return the former URL, title, domain, excerpt, or content fingerprint

#### Scenario: Keep a saved report independent
- **WHEN** an external source is later removed from Session research history after a report Page was explicitly saved
- **THEN** Folio does not silently rewrite that user-owned Page; its saved link remains ordinary Page content

### Requirement: Make external source handling visible and scoped
External source operations and evidence SHALL be associated with the owning Workspace, Session, and successful Turn, and SHALL not be treated as Folio Page/Revision records.

#### Scenario: Isolate external sources by owner
- **WHEN** a user requests an external source from another owner's or Session's history
- **THEN** Folio denies access without disclosing its title, URL, or excerpt

#### Scenario: Keep provider candidates out of another Run
- **WHEN** a Run attempts to read or cite a candidate created by a different Run
- **THEN** Folio rejects the candidate unless it was explicitly re-searched and registered in the active Run
