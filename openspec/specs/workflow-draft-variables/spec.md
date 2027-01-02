# Draft variables across workflow editors

## Purpose

A draft variable belongs to one member and one Workflow app, Chatflow app, snippet or knowledge pipeline. This specification covers the inspector for those owners and operations that change shared app definitions. [Workflow debugging and inspection](../workflow-debugging-and-inspection/spec.md) covers how debug runs capture and consume values and the usual reset rules. [Workflow authoring](../workflow-authoring/spec.md) covers definition types and canvas references.

## Requirements

### Requirement: Admit the editor before exposing the draft owner

Draft variable operations SHALL require a signed-in, initialized account in an active workspace. With built-in roles, only owners, admins and editors may use them. An unauthorized role SHALL receive the same refusal for an existing or missing owner. App operations SHALL accept only Workflow and Chatflow apps.

#### Scenario: Refuse a non-editor before revealing pipeline existence

- **GIVEN** a workspace uses built-in roles and a normal member or dataset operator knows two pipeline identifiers, one of which no longer exists
- **WHEN** the member tries to list or clear draft variables on each pipeline
- **THEN** both attempts are forbidden and the existing variables stay unchanged

#### Scenario: Resolve only a supported owner in the active workspace

- **GIVEN** an editor can inspect a local Workflow draft and knows identifiers for a classic Chatbot app and a snippet in another workspace
- **WHEN** the editor requests draft variable lists for all three owners
- **THEN** the Workflow list is available and the other two owners are reported as missing

#### Scenario: EE - Separate pipeline and app permissions

- **GIVEN** Enterprise access control is active and a member can view an app layout but cannot edit the app or the knowledge base of a pipeline
- **WHEN** the member changes an editable personal app variable, attempts to replace shared app definitions and lists pipeline variables
- **THEN** the personal edit is allowed and both the definition change and pipeline inspection are forbidden
- **AND** granting edit access to the knowledge base permits the pipeline inspection

#### Scenario: EE - Resolve the knowledge base of a missing pipeline

- **GIVEN** Enterprise access control is active and the requested pipeline no longer identifies a knowledge base
- **WHEN** an editor requests its draft variables
- **THEN** the knowledge base for the pipeline is reported as missing

### Requirement: Keep personal values inside their member and owner scope

The inspector SHALL return values only for the current member and selected owner. A variable outside either scope SHALL be reported as missing even when addressed by its exact identifier. Snippets SHALL expose only node outputs as personal draft variables.

#### Scenario: Reject a known variable through the wrong pipeline or member

- **GIVEN** one editor has a node output for the first of two pipeline drafts and a second editor can use both pipelines
- **WHEN** the first editor addresses it through the second pipeline or the second editor addresses it through the first
- **THEN** reading, changing, resetting and deleting the variable each report it as missing
- **AND** the original editor still sees the unchanged value on the first pipeline

#### Scenario: Hide reserved groups throughout a snippet

- **GIVEN** a snippet draft has a saved node output as well as older system and conversation values
- **WHEN** the editor lists all personal variables and opens each reserved group
- **THEN** only the node output appears in the list and both group listings are empty
- **AND** reading, editing, resetting or deleting a hidden value by identifier reports it as missing

### Requirement: List summaries separately from values

A summary page SHALL list the member’s variables newest first without values. Page sizes range from 1 to 100 and default to 20. Only the first page SHALL report the total. Node and dedicated group listings SHALL return values. Canvas node operations SHALL reject identifiers reserved for system and conversation variables.

#### Scenario: Page through twenty-five variables

- **GIVEN** a draft has 25 visible variables for the editor with distinct creation times
- **WHEN** the editor requests the first and second pages at the default size
- **THEN** the first page contains the 20 newest summaries and a total of 25
- **AND** the second page contains five summaries with no total and neither page contains values
- **AND** sizes of 1 and 100 are accepted and sizes of 0 and 101 are rejected

#### Scenario: Refuse a reserved group as a canvas node

- **GIVEN** a pipeline has a saved node output and a system variable
- **WHEN** the editor attempts to list or clear node outputs using the reserved system or conversation identifier
- **THEN** each node operation is rejected as invalid and the values stay intact
- **AND** the actual node list and the dedicated system listing each return their own values

#### Scenario: Keep summaries readable when full content is missing

- **GIVEN** an oversized node output has a truncated preview but the record for its full value has been removed
- **WHEN** the editor opens the variable and lists its node’s outputs
- **THEN** both value reads report that the full content cannot be read
- **AND** the summary page can still list the variable without its value

#### Scenario: Inspect a saved node value without a draft workflow

- **GIVEN** a local owner still has a personal node output but no draft workflow
- **WHEN** the editor requests that output directly and then requests the summary page, environment variables and a reset
- **THEN** the direct read returns the saved value
- **AND** the summary page, environment listing and reset each report the missing draft and leave the value in place
- **AND** listing an app’s defined conversation variables also requires the draft

### Requirement: Distinguish personal conversation values from draft environment definitions

Listing a Chatflow’s conversation variables SHALL initialize missing personal values from draft defaults without overwriting existing edits. Environment listings SHALL reflect the owner’s draft definitions and mask secret values. Knowledge pipelines SHALL preserve the integer and float distinction while app and snippet listings use the common number type.

#### Scenario: Initialize only the missing Chatflow value

- **GIVEN** a Chatflow defines a counter with default 1 and a label with default `new`, and the editor has already set the personal counter to 4
- **WHEN** the editor lists conversation variables twice before the next debug run
- **THEN** each listing returns the counter at 4 and one label with the value `new`
- **AND** a second editor without personal values receives the counter at 1 and the label at `new`

#### Scenario: Compare numeric and secret values across editors

- **GIVEN** an app, a snippet and a knowledge pipeline each define an integer, a float and a secret in their drafts
- **WHEN** the editor lists each owner’s environment variables
- **THEN** the pipeline lists `integer` and `float` and the other two owners list both as `number`
- **AND** all three preserve numeric values, mask the secret and mark the definitions visible, editable and unedited

### Requirement: Change personal node outputs without losing valid values

An edit SHALL support a name, a value or both and preserve omitted fields. Explicit zero, false and empty text SHALL count as supplied values for compatible types. An empty edit SHALL leave the edited flag unchanged. File values SHALL refer to uploads usable in the current workspace.

#### Scenario: Rename a numeric output and save zero

- **GIVEN** an editable node output named `count` holds 5 and has never been edited
- **WHEN** the editor first submits an empty change, then renames it to `total` and finally sets its value to 0
- **THEN** the empty change leaves it unedited and the rename updates its selector while retaining 5
- **AND** the last edit returns `total` with value 0 and marks it edited
- **AND** submitting incompatible text subsequently fails without replacing the zero

#### Scenario: Clear an editable text or boolean output

- **GIVEN** a snippet has a nonempty text output and a boolean output set to true
- **WHEN** the editor supplies empty text and false respectively
- **THEN** both values persist and both variables are marked edited

#### Scenario: Use an upload in a snippet or knowledge pipeline

- **GIVEN** a snippet and a knowledge pipeline each expose an editable file output
- **WHEN** the editor sets an upload from the active workspace and then tries an upload from another workspace
- **THEN** each owner accepts the local upload and rejects the foreign one without changing the selected local file
- **AND** a malformed file description is also refused

#### Scenario: Delete the output while another edit is pending

- **GIVEN** two views are open on the same member’s node output
- **WHEN** one view removes the output before the other finishes saving a value
- **THEN** the pending edit reports a missing variable and cannot recreate the output

### Requirement: Handle exceptional resets and scoped deletion

Reset SHALL leave read-only node outputs and outputs of a Variable Assigner unchanged. A missing producing run and a removed node have different outcomes when resetting an editable output. Deletion SHALL support one variable, one canvas node or the member’s whole collection for one owner. Failure to clean up a removed value’s file SHALL preserve a successful deletion.

#### Scenario: Reset outputs that cannot be replayed

- **GIVEN** a draft contains a read-only node output and an output of a Variable Assigner with a recorded execution
- **WHEN** the editor requests a reset of each output
- **THEN** each reset returns its existing value unchanged
- **AND** a direct attempt to edit the read-only output is refused

#### Scenario: Distinguish a removed node from lost execution output

- **GIVEN** one editable variable has a producing execution but its node was removed, and another belongs to a remaining node whose execution has been lost
- **WHEN** the editor resets each variable
- **THEN** reset of the removed node is rejected and its variable remains visible
- **AND** the remaining node’s variable is removed and its reset returns no value

#### Scenario: Clear one node and then one owner

- **GIVEN** a member has two outputs on one node, another node’s output and a separate snippet, and a colleague has outputs on the same draft
- **WHEN** the member deletes one variable, clears its node and then clears the draft’s remaining variables
- **THEN** the first deletion keeps the other output and clearing the node keeps the other node’s output
- **AND** clearing the draft leaves the colleague’s outputs and the member’s separate snippet unchanged

#### Scenario: Delete a large value during a file cleanup failure

- **GIVEN** the editor has a variable with separately stored full content and that content cannot be removed
- **WHEN** the editor deletes the variable
- **THEN** the deletion succeeds and the variable no longer appears in the inspector
- **AND** the file cleanup failure is logged

### Requirement: Replace or patch shared app definitions

An authorized editor SHALL be able to replace a Chatflow’s conversation definitions or a Workflow or Chatflow’s environment definitions. An environment patch SHALL update or remove entries by identifier, retain unaffected entries and append additions. Invalid batches SHALL leave all definitions unchanged.

#### Scenario: Replace definitions with a shorter list

- **GIVEN** a Chatflow has three conversation definitions and a Workflow has three environment definitions
- **WHEN** the editor replaces each collection with a single valid definition
- **THEN** each draft retains exactly its submitted definition and the two omitted entries disappear

#### Scenario: Patch an environment list by identifier

- **GIVEN** the app draft defines `A`, `B` and `C` in that order
- **WHEN** the editor updates `B`, adds `D` with a new identifier and deletes `C` in one patch
- **THEN** the draft lists unchanged `A`, updated `B` and new `D` in that order

#### Scenario: Reject inconsistent environment changes together

- **GIVEN** an app draft contains two valid environment definitions
- **WHEN** the editor submits a patch with a missing or repeated identifier, an identifier marked for both change and deletion, or a resulting duplicate name
- **THEN** the whole patch is rejected as invalid and the original ordered definitions remain intact
