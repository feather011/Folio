# Spec Delta

## MODIFIED Requirements

### Requirement: Research only the authorized Folio Knowledge Base
Research Runs SHALL use only the current Run's frozen input basis and server-authorized Folio tools for internal materials. When web access is enabled for the Run, Research MAY additionally use Web Search and Web Read for public HTML sources through the server-owned Web Research capability. Research SHALL NOT use model output to establish source identity or authorization.

#### Scenario: Research stays inside the frozen Folio scope
- **WHEN** Research searches or reads Folio sources for a Run
- **THEN** each operation uses only the Run's frozen, currently authorized source basis and Folio Knowledge services

#### Scenario: Internet research is available only when enabled
- **WHEN** a Research Run has web access enabled
- **THEN** it may search the public web and read only eligible public HTML through the Web Research capability

#### Scenario: Internet research is unavailable
- **WHEN** a Research Run has web access disabled
- **THEN** it performs no network search or web read and reports the limitation when the request requires public information

## REMOVED Requirements

### Requirement: Save research results only through a separate Editing Run

Reason: RSA-02 replaces the existing-Page Editing Run handoff with a user-confirmed creation of a separate report Page; the old title and workflow no longer describe the product behavior.

Migration: Use the added requirement `Save Research reports as new Pages after user confirmation`. Ordinary Editing proposals remain unchanged; Research tools stay read-only.

## ADDED Requirements

### Requirement: Save Research reports as new Pages after user confirmation
Research results SHALL remain in the Session by default. Saving a successful report requires user preview, an authorized destination, and final confirmation. The Knowledge service atomically creates an independent Page, initial immutable Revision, and Retrieval intent. This is not an Agent write, Editing Run, or Proposal.

#### Scenario: Keep an unrequested brief in the Session
- **WHEN** a Research Run succeeds and the user has not requested saving the result
- **THEN** the result is stored only through the existing compliant Session Turn path

#### Scenario: Preview a report Page before creation
- **WHEN** a user chooses to save a successful Research report
- **THEN** Folio previews the report, lets the user choose a valid Folder or Workspace root, and shows the source links that will be included at the end

#### Scenario: Save a report without an Editing Run or Proposal
- **WHEN** a user confirms a report save to a valid Folder
- **THEN** Folio creates a report Page directly through the Knowledge application service without starting an Editing Run or creating a Proposal

#### Scenario: Create a report Page after confirmation
- **WHEN** the user confirms the preview and the selected Folder is still authorized and active
- **THEN** Folio creates one Page containing the report and its source links through the Knowledge application service, without starting an Editing Run or creating a Proposal

#### Scenario: Retry a report Page creation after a lost response
- **WHEN** Folio receives the same confirmed report-save request again after the original response was lost
- **THEN** it returns the original Page result and does not create a duplicate Page

#### Scenario: Bind an idempotent save request to its parameters
- **WHEN** a report-save request ID is reused
- **THEN** Folio returns the original Page only when owner, Workspace, Session, source Turn, normalized title, destination, report fingerprint, and source-dependency fingerprint match; otherwise it returns a conflict without creating a Page

#### Scenario: Serialize concurrent duplicate report saves
- **WHEN** two requests concurrently submit the same request ID and the same bound parameters
- **THEN** the uniqueness constraint and transaction return the same created Page to both requests and create only one Page, Revision, and Retrieval intent

#### Scenario: Reject a concurrent request-ID parameter change
- **WHEN** concurrent requests use the same report-save request ID with different bound parameters
- **THEN** exactly one binding may commit and the other request receives a conflict without creating a second Page

#### Scenario: Do not recreate a Page deleted after a successful save
- **WHEN** the same idempotent save request is replayed after its originally created Page was permanently deleted
- **THEN** Folio reports that the original result is no longer available and does not recreate the Page

#### Scenario: Reject an invalid or changed destination
- **WHEN** the selected Folder is deleted, moved outside the Workspace, or becomes unavailable before confirmation
- **THEN** Folio creates no Page and asks the user to select an available destination

#### Scenario: Preserve user control of the Knowledge write
- **WHEN** Research generates a report or calls its available tools
- **THEN** it cannot create Pages, write Knowledge, or create or accept Proposals without the separate user save action

#### Scenario: Preserve source links in the saved report
- **WHEN** Folio creates the confirmed report Page
- **THEN** it appends only actual retained report-source URLs as links after the report body and does not invent or silently omit a source

#### Scenario: Keep saved Pages independent from Session source removal
- **WHEN** a user later removes an external source from the Session after saving the report Page
- **THEN** Folio leaves the user-owned Page unchanged and treats its saved link as ordinary Page content

#### Scenario: Do not save a report without a successful Turn and confirmation
- **WHEN** a save request lacks a successful Research report Turn and user confirmation
- **THEN** Folio creates no Page or Proposal and leaves the Session unchanged

#### Scenario: Research mode cannot create a Proposal
- **WHEN** a Research Run attempts to call or invoke a Proposal capability
- **THEN** no Proposal tool is registered and no Proposal is persisted

#### Scenario: Refuse a report whose provenance cannot be reconstructed safely
- **WHEN** Folio cannot verify every required formal or retained external source dependency during report save
- **THEN** no Page is created and the report remains in Session

#### Scenario: Serialize source deletion with report save
- **WHEN** an external source deletion and report save race for the same Session
- **THEN** both operations use the established Workspace-then-Session consistency lock order; if deletion commits first, its retained non-content marker makes the save fail, while if save commits first, the new Page remains an independent copy after source deletion

#### Scenario: Serialize destination invalidation with report save
- **WHEN** the destination Folder is moved, trashed, or permanently deleted while report save is in progress
- **THEN** the save revalidates it under the Workspace write lock and either creates the Page in the still-valid Folder atomically or creates nothing

#### Scenario: Citation list does not establish full report provenance
- **WHEN** Folio prepares a report Page from a successful Turn
- **THEN** it validates all Turn-recorded source dependencies, not only visible Citation anchors

#### Scenario: No destination is selected
- **WHEN** the user cancels or has not selected and confirmed a destination Folder or Workspace root
- **THEN** Folio keeps the result in Session and creates no Page

#### Scenario: Do not persist a Page without confirmation
- **WHEN** the user cancels the preview or the request fails before confirmation
- **THEN** Folio does not create a Page and the report remains in Session
