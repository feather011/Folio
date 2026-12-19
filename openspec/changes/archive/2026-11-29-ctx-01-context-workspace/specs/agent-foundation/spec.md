# Spec Delta

## MODIFIED Requirements

### Requirement: Freeze Context inputs for one run

At run creation, Folio SHALL freeze the current published Context snapshot, including its formal Page-to-Revision mappings and selected transient inputs. A newer saved Page Revision or changed Context selection MUST NOT enter a run until the owner explicitly refreshes the Context and starts a later run. Access to every referenced input MUST still be authorized when it is read.

#### Scenario: Context membership changes during a run

- **WHEN** the user adds or removes a source after an Agent run has started
- **THEN** the existing run retains its frozen source selection and the changed selection is used only by a later run after explicit refresh

#### Scenario: A frozen source loses authorization

- **WHEN** the user loses access to a frozen source before a tool reads it
- **THEN** the application service denies that read and withholds the source content

#### Scenario: A frozen Page is permanently deleted

- **WHEN** a Page captured by a run snapshot is permanently deleted before a direct source read
- **THEN** the read fails with a generic unavailable-source outcome, returns no body, and does not alter the immutable run snapshot or block Knowledge deletion

#### Scenario: A Page is edited after the run snapshot

- **WHEN** a Page's current Revision changes after the Context snapshot was published
- **THEN** a run created before explicit Context refresh may read only the exact frozen Revision while the Page remains active and authorized, while a current-only Retrieval tool refuses the mismatch instead of silently returning the newer Revision

#### Scenario: Start a later run without refreshing stale Context

- **WHEN** a Page changes after the published Context snapshot and the owner starts a run without refreshing
- **THEN** the run reuses the published snapshot and exposes its stale state; it does not capture or substitute the latest Page Revision

#### Scenario: Refresh before a later run

- **WHEN** the owner explicitly refreshes a stale Context and then starts a later run
- **THEN** that run freezes the newly published Context snapshot and its currently authorized saved Revisions
