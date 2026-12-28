# Spec Delta

## Purpose

Define how an editor inspects and adjusts the draft variables of a workflow draft while debugging it. A draft variable is a value kept for one member and one owner: a node output from that member's last debug run, a system variable, or a conversation variable. An owner is a chatflow or workflow app, a snippet, or a knowledge pipeline. Names and identifiers in examples are synthetic.

## ADDED Requirements

### Requirement: Admit draft-variable operations for editors

Every draft-variable operation SHALL require a signed-in, initialized account with an active workspace. Without Enterprise RBAC, the account SHALL hold the owner, admin, or editor role. Access SHALL be decided before the owner is looked up.

#### Scenario: Editor is admitted

- **GIVEN** a signed-in member holding the editor role
- **WHEN** the member lists the draft variables of a pipeline in their workspace
- **THEN** the request is admitted

#### Scenario: Non-editor is rejected

- **GIVEN** a signed-in member holding the normal or dataset operator role
- **WHEN** the member calls any draft-variable operation
- **THEN** the request is rejected as forbidden and nothing is read or written

#### Scenario: Access failure takes precedence over a missing pipeline

- **GIVEN** a signed-in member holding the normal role
- **WHEN** the member lists the draft variables of a pipeline that does not exist
- **THEN** the request is rejected as forbidden, not as a missing pipeline

#### Scenario: EE - Owner permission is required

- **GIVEN** Enterprise RBAC is enabled
- **WHEN** a member calls an app operation without the permission to view the app's layout, or a pipeline operation without edit permission on the pipeline's knowledge base
- **THEN** the request is rejected as forbidden

#### Scenario: EE - Missing pipeline

- **GIVEN** Enterprise RBAC is enabled
- **WHEN** an editor calls an operation for a pipeline that does not exist
- **THEN** the pipeline's knowledge base is reported as not found

### Requirement: Scope draft variables to the owner and the member

Draft variables SHALL be visible only to the member who produced them and only through the owner they belong to. The owner SHALL belong to the active workspace. App operations SHALL serve only chatflow and workflow apps.

#### Scenario: Another member's variable is not found

- **GIVEN** a draft variable produced by member A
- **WHEN** member B reads, edits, resets, or deletes it by its identifier
- **THEN** the variable is reported as not found

#### Scenario: A variable of another owner is not found

- **GIVEN** a draft variable that belongs to pipeline P1
- **WHEN** its owner reads it through pipeline P2
- **THEN** the variable is reported as not found

#### Scenario: Owner outside the workspace

- **WHEN** a member calls an operation for an app, snippet, or pipeline of another workspace
- **THEN** the owner is reported as not found

### Requirement: List draft variables

The system SHALL list the member's draft variables of an owner without values, in pages of 1 to 100 items (20 by default). The total count SHALL be returned with the first page only. It SHALL also list, with values, the variables of one node, the system variables, and the conversation variables. Listing all variables SHALL require that the owner has a draft workflow.

#### Scenario: Paged list

- **GIVEN** 25 draft variables for the member
- **WHEN** the member lists page 1 with the default page size
- **THEN** 20 variables are returned without values and the total is 25

#### Scenario: Later pages carry no total

- **GIVEN** 25 draft variables for the member
- **WHEN** the member lists page 2 with the default page size
- **THEN** 5 variables are returned without values and the total is empty

#### Scenario: No draft workflow

- **WHEN** the member lists all variables of an owner that has no draft workflow
- **THEN** the request is rejected because the draft workflow does not exist

#### Scenario: Reserved node identifiers

- **WHEN** the member lists or deletes node variables using the reserved system or conversation node identifier
- **THEN** the request is rejected as invalid and names the dedicated operations

#### Scenario: App conversation variables are created from defaults

- **GIVEN** an app draft that defines conversation variables the member has no draft values for
- **WHEN** the member lists the conversation variables
- **THEN** draft values are created from the defined defaults and returned

### Requirement: Limit snippet draft variables to node outputs

For snippets, system and conversation variables SHALL never be exposed.

#### Scenario: Snippet lists exclude system and conversation variables

- **WHEN** the member lists the draft variables, the system variables, or the conversation variables of a snippet
- **THEN** no system or conversation variable is returned

#### Scenario: Direct access is not found

- **WHEN** the member reads, edits, resets, or deletes a system or conversation variable through a snippet
- **THEN** the variable is reported as not found

### Requirement: List environment variables of the draft

The system SHALL list the environment variables defined on the owner's draft workflow in the same item shape as draft variables, marked as not edited, visible, and editable.

#### Scenario: Environment variables are listed

- **GIVEN** a draft workflow that defines two environment variables
- **WHEN** the member lists the environment variables
- **THEN** both are returned with their values

#### Scenario: Numeric environment variables of a knowledge pipeline keep their stored type

- **GIVEN** a draft workflow that defines an integer and a float environment variable
- **WHEN** the member lists the environment variables of a knowledge pipeline
- **THEN** their value types are `integer` and `float`
- **AND** the same variables of an app or a snippet are both reported as `number`

#### Scenario: No draft workflow

- **WHEN** the member lists the environment variables of an owner that has no draft workflow
- **THEN** the request is rejected because the draft workflow does not exist

### Requirement: Read one draft variable

The system SHALL return one draft variable with its value. When the full value is stored as a file, it SHALL return the truncated value together with the size, type, length, and a signed download link of the full content.

#### Scenario: Offloaded value

- **GIVEN** a draft variable whose full value is stored as a file
- **WHEN** the member reads it
- **THEN** the response is marked truncated and carries the full-content details

#### Scenario: Offloaded value whose file record is gone

- **GIVEN** a draft variable marked truncated whose stored-file record no longer exists
- **WHEN** the member reads it
- **THEN** the request is rejected as invalid, stating that the stored value cannot be read

### Requirement: Edit a draft variable

The system SHALL let the member change the name, the value, or both of an editable draft variable. The value SHALL be validated against the variable's type. A file value SHALL reference files the workspace may use.

#### Scenario: Value is changed

- **GIVEN** an editable text variable
- **WHEN** the member sets a new text value
- **THEN** the variable is returned with the new value and is marked edited

#### Scenario: Nothing to change

- **WHEN** the member sends an edit with neither a name nor a value
- **THEN** the variable is returned unchanged

#### Scenario: Value does not fit the type

- **WHEN** the member sets a value that does not fit the variable's type, or a file value that is not a file description
- **THEN** the request is rejected as invalid and nothing is changed

#### Scenario: Read-only variable

- **WHEN** the member edits a variable that is not editable
- **THEN** the request is rejected as invalid and nothing is changed

#### Scenario: Type changed during the edit

- **GIVEN** a rerun changes the variable's type while the submitted value is being applied
- **WHEN** the member saves a value
- **THEN** the request is rejected as a conflict asking the member to refresh

#### Scenario: Variable removed during the edit

- **GIVEN** the variable is deleted while the edit is being saved
- **THEN** the variable is reported as not found

#### Scenario: Uploaded file as a pipeline or snippet value

- **GIVEN** a file variable of a pipeline or snippet draft
- **WHEN** the member sets a file uploaded in the same workspace as the value
- **THEN** the edit succeeds

### Requirement: Reset a draft variable

The system SHALL restore a draft variable to its source: a conversation variable to the default defined on the draft, a node or system variable to the output of the run that produced it. When there is no source, the draft variable SHALL be removed and the response SHALL have no content.

#### Scenario: Node variable is restored

- **GIVEN** an edited node variable whose producing run still has that output
- **WHEN** the member resets it
- **THEN** the variable is returned with the output value and is no longer marked edited

#### Scenario: No source

- **GIVEN** a node variable whose producing run or output no longer exists, or a conversation variable no longer defined on the draft
- **WHEN** the member resets it
- **THEN** the variable is removed and the response has no content

#### Scenario: Read-only system variable

- **WHEN** the member resets a system variable that is not editable
- **THEN** the request is rejected as invalid

#### Scenario: Node no longer in the draft

- **GIVEN** a node variable whose node was removed from the draft workflow
- **WHEN** the member resets it
- **THEN** the request is rejected as invalid and the variable is kept

#### Scenario: Secret output

- **WHEN** the member resets a variable whose source output is secret
- **THEN** the request is rejected as a conflict stating that secret variables cannot be reset

#### Scenario: No draft workflow

- **WHEN** the member resets a variable of an owner that has no draft workflow
- **THEN** the draft workflow is reported as not found

### Requirement: Delete draft variables

The system SHALL let the member delete one draft variable, all variables of one node, or all of their draft variables of an owner. When one variable is deleted or reset, a value stored as a file SHALL be removed after the change is saved, and a failure to remove it SHALL NOT fail the request.

#### Scenario: Delete one variable

- **WHEN** the member deletes a draft variable
- **THEN** the response has no content and the variable is no longer listed

#### Scenario: Delete all variables

- **WHEN** the member deletes all draft variables of an owner
- **THEN** only that member's variables of that owner are removed

#### Scenario: Stored file cannot be removed

- **GIVEN** a variable whose value is stored as a file and the file storage is failing
- **WHEN** the member deletes the variable
- **THEN** the variable is removed, the request succeeds, and the failure is logged

### Requirement: Edit the variable definitions of an app draft

The system SHALL let an editor replace the conversation variables defined on a chatflow draft, and replace or patch by identifier the environment variables defined on a chatflow or workflow draft. With Enterprise RBAC, the editor SHALL hold edit permission on the app.

#### Scenario: Conversation variables are replaced

- **GIVEN** a chatflow app with a draft workflow
- **WHEN** the editor sends a new list of conversation variables
- **THEN** the draft defines exactly those variables

#### Scenario: Conversation variables on a workflow app

- **WHEN** the editor sends conversation variables for a workflow app
- **THEN** the app is reported as not found

#### Scenario: Environment patch

- **GIVEN** a draft that defines environment variables A, B, and C
- **WHEN** the editor patches with a new value for B, a new variable D, and the identifier of C to delete
- **THEN** the draft defines A, B with the new value, and D, in that order

#### Scenario: Rejected definitions

- **WHEN** a definition is malformed, a patch would leave two variables with the same name, or the app has no draft workflow
- **THEN** the request is rejected as invalid and the draft is unchanged
