## ADDED Requirements

### Requirement: Accept a skill ZIP in the workspace import operation

`import.skill` SHALL accept exactly one non-null input source: the existing `files` folder or one `archive` ZIP file. ZIP imports SHALL use workspace skill import permissions and enforce skill package size, entry, path, and content limits. Valid imports SHALL create a draft or overwrite the targeted draft using the existing optional `draft_hash` check. Publishing SHALL require a separate operation.

#### Scenario: Import a ZIP as a draft

- **GIVEN** a caller authorized to import workspace skills and a ZIP containing a valid skill package
- **WHEN** the caller submits the ZIP in the `archive` multipart field without a `skill_id`
- **THEN** the operation returns HTTP 201 and the new draft's ID and hash, without creating a published version

#### Scenario: Overwrite with an outdated draft hash

- **GIVEN** the target skill's draft has changed since the caller read its hash
- **WHEN** the caller submits a ZIP with the target `skill_id` and the outdated `draft_hash`
- **THEN** the operation returns the existing draft conflict error and preserves the current draft

#### Scenario: Reject ambiguous input

- **WHEN** the caller supplies both sources or neither source
- **THEN** request validation fails before changing a skill

#### Scenario: Reject invalid or oversized archives

- **WHEN** the caller supplies an unreadable ZIP, an unsafe member path, or a package exceeding a configured limit
- **THEN** the operation returns the corresponding invalid-package or package-too-large error without changing a skill

#### Scenario: Continue importing a folder

- **WHEN** the caller supplies a valid folder through `files`
- **THEN** the existing multipart and transfer-backed folder requests continue to import drafts
