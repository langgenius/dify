# Workspace resource tags

## Purpose

Define tag membership, authorization, counts and filtering across apps, knowledge bases, Agents and snippets. Each binding action targets one resource and can include multiple tags.

## Requirements

### Requirement: Apply the permission for the resource and tag type

Console app and knowledge base bindings SHALL require an editing role or dataset editor access. Knowledge base clients using dataset access SHALL require edit permission. With RBAC disabled, Agent bindings SHALL require a general editing role. With RBAC enabled, Agent tag management and Agent editing SHALL be distinct permissions, and snippet bindings SHALL additionally require snippet modification access.

#### Scenario: Check app and knowledge base binding permissions

- **GIVEN** a read-only member and a dataset editor attempt Console tag changes on existing apps and knowledge bases
- **WHEN** each submits a binding request
- **THEN** the read-only member is refused and the dataset editor passes the Console binding role check
- **AND** a dataset client without edit permission cannot attach or remove knowledge base tags

#### Scenario: Keep Agent classifications on roster identities

- **GIVEN** RBAC is disabled and an editor has an active roster Agent and a workflow-only Agent
- **WHEN** the editor assigns an Agent tag to each identity
- **THEN** the roster assignment succeeds and the workflow-only target is reported missing
- **AND** a dataset editor without general edit access cannot change the roster binding

#### Scenario: EE - Check Agent access separately for each requested target

- **GIVEN** a member can manage Agent tags and edit Agent A but lacks edit access to Agent B
- **WHEN** the member assigns two tags to A and then requests the same assignment for B
- **THEN** A keeps both bindings and B's request is rejected without any changes to B

#### Scenario: EE - Require snippet modification permission

- **GIVEN** an editor lacks the workspace permission to create and modify snippets
- **WHEN** the editor tries to bind or unbind a snippet tag
- **THEN** the operation is refused and the snippet's tags remain unchanged

### Requirement: Limit bindings to the target workspace and tag type

Each binding action SHALL validate the target before making changes, apply each matching tag once and ignore missing tags or tags from another workspace or type. Removing a binding SHALL leave the shared tag and other targets intact.

#### Scenario: Assign a mixture of usable and unavailable tags

- **GIVEN** an editor selects a valid app tag twice along with a knowledge tag, a missing tag and a foreign tag
- **WHEN** the editor applies the selection to a local app
- **THEN** only one binding to the valid app tag is created
- **AND** a missing or foreign target is rejected without adding any bindings

#### Scenario: Remove one binding from a shared tag

- **GIVEN** two apps share a tag
- **WHEN** an editor removes the tag from the first app
- **THEN** the second app still matches the tag filter and the tag's binding count drops from two to one

### Requirement: Keep names, counts and filter results consistent

Tag names SHALL be unique within the workspace and resource type. A rename SHALL preserve the tag identity and its bindings. Deleting a tag SHALL remove its bindings without deleting the tagged resources. Counts scoped to an allowed set of knowledge bases SHALL include only those targets.

#### Scenario: Rename then delete a tag

- **GIVEN** two apps use the same tag and a knowledge base tag has the same name
- **WHEN** an editor renames the app tag
- **THEN** the app tag list shows the new name with count two and filtering by its identity still finds both apps
- **AND** after deletion neither app carries the tag, both apps remain and the knowledge base tag is unchanged

#### Scenario: Scope counts to visible knowledge bases

- **GIVEN** a tag is bound to one permitted knowledge base and one outside the caller's allowed set
- **WHEN** the caller lists tags within the permitted set
- **THEN** the count is one and a tag used only outside that set is absent
