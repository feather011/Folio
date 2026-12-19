# Spec Delta

## ADDED Requirements

### Requirement: Gate public research tools for Editing Runs
Editing web research SHALL be enabled by default with a per-Run opt-out frozen at admission. A disabled Run SHALL omit both public tools and any provider fallback. Enabled queries SHALL follow RSA-02 data minimization; this reduces exposure but is not an absolute leak-prevention guarantee. Web operations SHALL retain existing SSRF, SourceLedger, budget, cancellation, and source-revalidation checks.

#### Scenario: Register public tools by default
- **WHEN** an Editing Run is admitted without changing the default web setting
- **THEN** the Gateway may register the existing `web_search` and `web_read` capabilities and record their actual outputs in the Run SourceLedger

#### Scenario: Disable public tools for one Run
- **WHEN** the user disables web research before an Editing Run is admitted
- **THEN** the Gateway omits both public capabilities and the Run cannot contact a provider indirectly

#### Scenario: Do not send internal note content to search providers
- **WHEN** the Run submits a public search query
- **THEN** the query is derived from the user's research need with internal source excerpts, credentials, and sensitive configuration excluded

#### Scenario: Revalidate sources after public research
- **WHEN** an external read completes or an Editing result is prepared for persistence
- **THEN** Folio applies the existing Run fence, budget, cancellation, SourceLedger, and final source-validation rules before another model request or commit
