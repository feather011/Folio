# KB-04 · Markdown import and export

## ADDED Requirements

### Requirement: Export an active Page as portable Markdown

Folio SHALL let the Workspace owner download the current saved body of an active Page as UTF-8 Markdown, with its title and tag names in portable front matter. Representable body structure SHALL be retained. Folio SHALL report content degradations and preserve readable text for unavailable links.

#### Scenario: Export a Page with a draft

- **WHEN** the user exports a Page while its editor contains unsaved changes
- **THEN** the file contains the latest saved body, current title and current tags, and the draft and version history stay unchanged

#### Scenario: Degrade references outside the single Page export

- **WHEN** the saved body links to another Page that is outside the single-file download
- **THEN** the file preserves the target title as readable text with an explicit out-of-scope marker, and the interface reports the degradation

### Requirement: Export a Workspace as a Markdown ZIP

Folio SHALL allow an owner to download the complete active tree within the supported transfer limits. Folders SHALL map to directories and Pages to Markdown files. The manifest SHALL carry every node's type, path and parent path, preserving child Pages and empty Folders. The ZIP SHALL omit other Workspaces, trash, drafts and history.

#### Scenario: Export a tree with duplicate titles and child Pages

- **WHEN** the Workspace contains identical sibling titles, an empty Folder and a Page with child Pages
- **THEN** the ZIP has unique portable paths, working relative references within the archive, and sufficient manifest metadata to reconstruct the hierarchy on import

#### Scenario: Follow a relative reference across directories

- **WHEN** an exported Page links to another Page in a different folder of the same package
- **THEN** the Markdown uses a path relative to the source file and reimport resolves that path to the corresponding newly assigned Page ID

### Requirement: Preview Markdown files and directory imports

Folio SHALL let an owner select one or more Markdown files or a ZIP for an authorized destination. Before writing, Folio SHALL show planned Folder, Page and Tag counts, conflicts, skipped items and content warnings. The user SHALL be able to cancel or choose between skipping and renaming existing-name conflicts.

#### Scenario: Preview a generic ZIP

- **WHEN** the owner selects a valid ZIP with nested directories and Markdown files
- **THEN** the preview shows its Folder and Page hierarchy, uses the metadata title or filename for each Page, and writes no knowledge data

#### Scenario: Review a destination collision or repeated source

- **WHEN** the destination contains a same-kind naming conflict or the same source was already imported at that destination
- **THEN** Folio distinguishes same-destination repetitions by normalized source path and content, previews skipped or renamed items, and keeps existing Pages and versions intact

#### Scenario: Inspect the selected files and a Page body before importing

- **WHEN** the owner selects or drops a valid transfer batch
- **THEN** Folio prepares its import plan automatically, shows compact counts alongside the file entries, and waits for explicit confirmation before writing
- **AND** opening a Page entry with a pointer or keyboard shows a read-only preview of that source Page, with embedded content inactive
- **AND** closing the Page preview returns to the same reviewed plan and writes no knowledge data

#### Scenario: Change the destination or collision policy

- **WHEN** the owner changes the destination or collision policy for the selected transfer batch
- **THEN** Folio regenerates the plan and makes confirmation available after the updated preview is ready

### Requirement: Import portable metadata and rebuild Page links

Folio SHALL create new Page IDs for newly imported files, map tags through existing Workspace tag semantics, and resolve relative links using portable paths. Unresolved references SHALL keep readable text and an original destination, without becoming an active Folio link. Folio SHALL ignore imported Page IDs as identities.

#### Scenario: Round-trip a linked archive

- **WHEN** the owner imports a Workspace ZIP into an empty Workspace
- **THEN** supported body content, tags and typed hierarchy are recreated under new Page IDs, and resolved links and backlinks point to the corresponding new Pages

#### Scenario: Handle a missing or previously imported target

- **WHEN** a relative link cannot be resolved in the import, or its manifest target is an exact previously imported active Page at the same destination
- **THEN** Folio reports and keeps the unresolved reference as text, or links to the authorized previously imported Page respectively

### Requirement: Apply a confirmed Markdown import atomically

Folio SHALL recheck the authorized destination and the reviewed preview before making changes. It SHALL atomically create the planned nodes, first body revisions, tag assignments and link index. It SHALL prevent retries of the same source and destination from creating duplicates.

#### Scenario: A reviewed destination changes before apply

- **WHEN** a concurrent change would alter the reviewed import plan
- **THEN** Folio writes nothing and asks the owner to refresh and confirm the updated preview

#### Scenario: Write fails during an import

- **WHEN** validation, node creation or index writing fails before the import commits
- **THEN** Folio rolls back the batch, preserves existing knowledge and shows an actionable error

### Requirement: Bound Markdown transfers to authorized files and Workspaces

Folio SHALL validate identity and Workspace on export, preview and apply. It SHALL bound archive entries, paths, upload size and expanded bytes, reject unsafe member paths and unsupported archives, and keep filesystem access limited to the selected transfer files. Import SHALL not retrieve or execute embedded content.

#### Scenario: Reject unsafe archives without effects

- **WHEN** a ZIP exceeds the entry or actual decompressed byte limit, contains unsafe paths, duplicate paths, a non-regular member or uses an unsupported encrypted format
- **THEN** Folio reports the restriction, creates no knowledge data and writes no archive member to a filesystem path

#### Scenario: Refuse a foreign Workspace or preview

- **WHEN** another identity or Workspace is supplied for an export, destination or preview
- **THEN** Folio applies the existing `401` or `404` rules and discloses no source content or destination records
