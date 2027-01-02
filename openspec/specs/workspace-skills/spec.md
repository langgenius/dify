# Workspace Skill editing and versions

## Purpose

Describe importing, editing, publishing, restoring, copying and deleting reusable workspace Skills. [Agent V2 Skills](../agent-v2-skills/spec.md) defines binding selection and runtime behavior.

## Requirements

### Requirement: Import and edit unpublished Skills

A valid Skill archive SHALL create a named, unpublished workspace draft with its bundled files. Import SHALL reject an invalid package, a name already in use or an exhausted workspace limit. The editor SHALL allow unfinished metadata in a draft while requiring a valid `SKILL.md` for publication.

#### Scenario: Import a Skill archive into the editor

- **GIVEN** a valid archive contains SKILL.md and a reference file and the name is available
- **WHEN** a member imports the archive
- **THEN** both files are editable in the new draft and there is no published version

#### Scenario: Leave the workspace unchanged after a rejected import

- **GIVEN** the archive is invalid, its name is already taken or there is no room for another Skill
- **WHEN** a member attempts to import the archive
- **THEN** the import fails without adding a Skill or replacing the contents of an existing one

#### Scenario: Save incomplete metadata without publishing it

- **GIVEN** an editor is changing a valid published Skill
- **WHEN** the editor saves incomplete front matter and attempts to publish
- **THEN** the draft remains editable, publication fails and the last published version remains active

### Requirement: Separate saved drafts from published versions

Publishing SHALL add a version and make it the current source for existing workspace bindings. Restoring a historical version SHALL change only the editable draft. A draft export SHALL contain the current saved files without publishing them.

#### Scenario: Restore and publish an earlier Skill

- **GIVEN** an Agent binds a Skill with published versions 1 and 2 and version 2 is current
- **WHEN** a member restores version 1 to the draft
- **THEN** the editor shows version 1's files while a fresh Agent run still uses version 2
- **AND** publishing the restored draft creates another version and the next resolution uses that content without republishing the Agent

#### Scenario: Export saved edits before publication

- **GIVEN** a Skill has unpublished changes to a reference file
- **WHEN** a member exports the draft
- **THEN** the archive contains the edited file and the version history remains unchanged

### Requirement: Keep copies independent and confirm deletion of referenced Skills

Duplicating a Skill SHALL give the current saved draft a separate name and identity with its tags but without its publication history or Agent references. A member SHALL be able to inspect affected references and must confirm the current display name before deleting a referenced Skill.

#### Scenario: Copy an edited Skill without its consumers

- **GIVEN** a tagged Skill has a published version, newer saved draft files and an Agent binding
- **WHEN** an editor duplicates it
- **THEN** the unpublished copy contains the draft files and tags under a new name, with empty history and no references
- **AND** the existing Agent still references the original

#### Scenario: Confirm a referenced Skill by display name

- **GIVEN** a Skill is referenced by Agent apps or Agent nodes in workflows
- **WHEN** a member inspects references and attempts deletion with an absent or incorrect display name
- **THEN** the references identify affected consumers and deletion is refused without removing their bindings
- **AND** confirming the current display name removes the Skill, its versions and its bindings
