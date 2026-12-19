# workspace-experience Specification

## Purpose

Define how the Folio workspace presents Knowledge, Agent conversation, and reviewable work products across desktop and narrow viewports while preserving the user's in-progress document and conversation state.


## Requirements

### Requirement: Keep the workspace's three responsibilities distinct

The workspace SHALL present Knowledge navigation, a primary work area, and Agent conversation as distinct regions on desktop. Opening an artifact SHALL use the primary work area and SHALL NOT replace the Agent conversation with a second artifact-specific side panel.

#### Scenario: Open a large artifact from the conversation
- **WHEN** a user opens a full research report, document candidate, Proposal diff, Curator organization plan, or knowledge relationship map
- **THEN** Folio displays it in the shared primary work area and keeps the Agent conversation available in its existing region

#### Scenario: Keep conversational details in the conversation
- **WHEN** a Run produces an ordinary answer, short tool activity, plan summary, or Citation detail
- **THEN** Folio keeps that information in the conversation and does not navigate the primary work area solely to show it


### Requirement: Reuse one artifact presentation contract

Folio SHALL present supported large artifacts through one consistent host with artifact-specific content rendering and actions. Opening or closing an artifact SHALL NOT itself write Knowledge data or change Agent business behavior.

#### Scenario: Render artifacts from different Agent modes
- **WHEN** Research, Editing, or Curator produces a supported large artifact
- **THEN** the artifact uses the same host-level navigation, close behavior, loading, error, and unavailable states

#### Scenario: Artifact viewing is read-only until an existing action is confirmed
- **WHEN** a user opens or closes a document candidate, Proposal diff, report, or Curator plan
- **THEN** persisted Knowledge remains unchanged until the user invokes the existing authorized create, accept, or execute action


### Requirement: Preserve workspace state during artifact navigation

Opening and closing an artifact SHALL preserve the selected Page, its editor and unsaved draft state, the conversation's scroll position, and any active Run. An artifact load failure SHALL leave the underlying workspace state intact.

#### Scenario: Return to an edited Page
- **GIVEN** a Page has unsaved local edits
- **WHEN** the user opens and then closes a large artifact
- **THEN** the same Page remains selected and the edits, editor interaction state, and scroll position remain available without an implicit save or discard

#### Scenario: Keep a Run active while viewing an artifact
- **GIVEN** an Agent Run is active
- **WHEN** the user opens or closes an artifact
- **THEN** the Run continues under its existing lifecycle and its progress remains observable in the conversation

#### Scenario: Artifact retrieval fails
- **WHEN** an artifact cannot be loaded or is no longer available
- **THEN** Folio shows a recoverable or unavailable state in the host and does not clear the selected Page, draft, or conversation state


### Requirement: Reopen persisted artifacts from conversation history

Historical messages SHALL expose an open action for supported artifacts that have a durable identity. Reopening SHALL load the persisted artifact through its existing authorized source and SHALL NOT depend on transient component state or regenerate the artifact.

#### Scenario: Reopen a historical artifact
- **GIVEN** a persisted artifact is referenced by a historical message
- **WHEN** the user opens that reference after reloading the workspace
- **THEN** Folio displays the same persisted artifact in the shared primary work area after applying the existing access checks

#### Scenario: Historical artifact is unavailable
- **WHEN** the persisted artifact was deleted, expired, or is no longer authorized
- **THEN** Folio reports that it is unavailable without exposing restricted content and leaves the conversation usable


### Requirement: Keep chat scrolling stable and user-controlled

The conversation SHALL have one primary scroll region and a fixed composer. Folio SHALL follow new messages only while the user is at the latest position; when the user scrolls into history it SHALL preserve that position until the user returns to the latest messages or explicitly requests it.

#### Scenario: Read older messages during a Run
- **GIVEN** the user has scrolled above the latest message
- **WHEN** new tool activity or text arrives
- **THEN** Folio preserves the user's scroll position and does not force the conversation to the bottom

#### Scenario: Follow the latest response
- **GIVEN** the user is at the latest message or explicitly chooses to return to it
- **WHEN** new Run content arrives
- **THEN** Folio keeps the latest content visible while the composer remains fixed and usable


### Requirement: Use a coherent responsive workspace

Folio SHALL use shared responsive breakpoints. At narrow widths it SHALL replace the side-by-side workspace with a single active content view, provide navigation through a drawer, and let the user switch between Knowledge and Agent without horizontal overflow.

#### Scenario: Switch views on a narrow viewport
- **WHEN** the viewport enters the configured narrow layout
- **THEN** only the selected primary view is shown, navigation is available in a drawer, and the user can switch between document and Agent views

#### Scenario: Resize across a responsive breakpoint
- **WHEN** the viewport crosses a workspace breakpoint in either direction
- **THEN** navigation, artifact, and Agent state remain usable and the layout has no stranded empty column or unintended horizontal scrolling


### Requirement: Diagnose and resolve the workspace React flushSync error

The workspace SHALL not suppress the existing React `flushSync was called from inside a lifecycle method` error. The implementation SHALL identify its originating call path and either correct a Folio-owned cause or record a reproducible upstream cause with a bounded mitigation and explicit residual limitation.

#### Scenario: Exercise workspace interactions while observing the console
- **WHEN** the workspace is exercised through document, Agent, artifact, and responsive transitions
- **THEN** no Folio-owned invalid `flushSync` call remains; any confirmed upstream warning has source/version evidence and is not hidden by a blanket console filter
