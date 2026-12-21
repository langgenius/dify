## ADDED Requirements

### Requirement: Resolve Upstream Inputs When Debugging One Agent V2 Node

Single-node debugging SHALL resolve each distinct selector referenced by the task, enabled output routes, or manual knowledge filters. The editor SHALL reuse available draft values and collect missing task and route inputs in fields matching their source types. Standard selector keys SHALL take precedence over earlier keys, including for explicit empty and null values. Execution SHALL reject unresolved dependencies before starting the Agent run.

#### Scenario: Run without attaching optional files

- **GIVEN** the task references a required paragraph and an optional file list whose values are absent from the current editor's draft
- **WHEN** the editor enters the paragraph and runs the node without uploading files
- **THEN** the Agent receives the paragraph and an empty file list

#### Scenario: A loaded draft object is missing the referenced field

- **WHEN** the task references a nested field absent from the current editor's fully loaded draft object
- **THEN** debugging asks the editor for that field

#### Scenario: A draft summary or truncated preview is available

- **GIVEN** the editor has a draft summary or truncated preview and the stored draft contains the referenced field
- **WHEN** the editor debugs a node that needs the nested field
- **THEN** the node runs with the stored value without asking the editor to re-enter it

#### Scenario: An explicit standard input overrides an earlier spelling

- **WHEN** a caller supplies both the standard and an earlier input key for the same selector, and the standard value is empty
- **THEN** the Agent receives the empty value

#### Scenario: A required dependency remains unresolved

- **WHEN** neither the debug inputs nor the current editor's draft supply a required dependency
- **THEN** debugging rejects the request before starting the Agent run
