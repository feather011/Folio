# Spec Delta

## MODIFIED Requirements

### Requirement: Register only mode- and policy-approved Tool Gateway tools
The Gateway SHALL construct each Run's toolset from server-side mode policy and its frozen independent keyword/semantic search switches. Page reading and tree browsing SHALL remain independent baseline tools; disabled search tools SHALL NOT be registered. Every invocation SHALL use Folio application services that revalidate actor, Workspace, frozen scope, lifecycle and current authorization.

#### Scenario: Apply mode search defaults
- **WHEN** a Run uses Research, Editing, or Curator without an overriding search switch
- **THEN** Research and Curator register keyword and semantic search, while Editing registers keyword search only

#### Scenario: Disable one search capability
- **WHEN** a frozen Run policy disables keyword or semantic search
- **THEN** the corresponding tool is absent from the model's registered toolset while authorized page reading and tree browsing remain available

#### Scenario: Deny an out-of-scope read
- **WHEN** a model tool call requests a Page not in the Run's effective frozen scope
- **THEN** the Gateway returns a safe denial and no source body reaches the model

#### Scenario: Propose rather than directly mutate
- **WHEN** the model produces a knowledge change
- **THEN** the Gateway may stage only a validated Evidence candidate, one-Page Proposal candidate, or Curator plan candidate and cannot directly save, rename, move, delete, accept, or reject Knowledge

#### Scenario: Stage a Curator plan without applying it
- **WHEN** a Curator model proposes Knowledge organization operations
- **THEN** the Gateway may stage only validated curation-plan candidates bound to the Run's authorized frozen scope, and the model receives no direct Knowledge mutation tool

#### Scenario: Apply a staged Curator action only after confirmation
- **WHEN** a Curator plan action is confirmed by its authorized owner
- **THEN** Folio invokes the corresponding Knowledge application service outside the model toolset after revalidating permission and expected target state

#### Scenario: Reject direct or unapproved mutation
- **WHEN** a model attempts to save, rename, move, tag, link, delete, accept, or reject Knowledge outside a confirmed curation-plan action or existing Proposal contract
- **THEN** no write capability is registered and Knowledge remains unchanged

#### Scenario: A disabled search mode has no indirect path
- **WHEN** only keyword or only semantic search is enabled for a Run
- **THEN** its registered tool invokes only that retrieval mode and neither the disabled mode nor a mixed/fallback path runs implicitly
