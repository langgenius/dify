# Snippet versions

## Purpose

Define publication, restoration and removal of reusable workflow snippet versions. The [canvas validation rules](../workflow-canvas-validation/spec.md) cover checks inside the editor.

## Requirements

### Requirement: Publish a saved snippet draft

Publishing SHALL require an existing draft and produce a separate published snapshot. The new version SHALL become the snippet's current version. Changes to the draft SHALL leave that snapshot intact.

#### Scenario: Publish a revised snippet

- **GIVEN** a snippet has a published version and a saved draft with different nodes
- **WHEN** a member publishes the draft
- **THEN** the new current version contains the draft graph and the previous version remains available in history

#### Scenario: Refuse publication without a draft

- **GIVEN** a snippet has no saved draft
- **WHEN** a member requests publication
- **THEN** the request fails without creating a version

### Requirement: Restore versions to the draft and protect active versions

Restoring a version SHALL copy its graph into the editable draft without switching the current publication. An unavailable required file SHALL prevent replacement. Version deletion SHALL be limited to historical published versions.

#### Scenario: Restore an earlier graph

- **GIVEN** version 2 is current and version 1 remains in history
- **WHEN** a member restores version 1
- **THEN** the draft contains version 1's graph while version 2 remains current
- **AND** if the snippet lacked a draft, the restored graph becomes its new draft

#### Scenario: Keep edits when a referenced file is missing

- **GIVEN** a saved draft differs from a historical version that introduces a file no longer available
- **WHEN** a member restores the historical version
- **THEN** the missing file is reported and the previous draft remains unchanged

#### Scenario: Remove only a historical version

- **GIVEN** a snippet has a draft, a current publication and an older published version
- **WHEN** a member attempts to remove each through version history
- **THEN** only the older published version can be deleted, and the draft and current publication remain intact
