# Enterprise Members, Groups and Directory Synchronization

## Purpose

Define organization membership and group changes in the Legacy Enterprise administration dashboard and through enabled SCIM provisioning. Organization account deletion affects all memberships. [Workspace member management](../workspace-members/spec.md) governs removal from a single workspace.

## Requirements

### Requirement: Enforce seat and identity limits on manual creation

Creating an organization member from the dashboard SHALL require a free licensed seat when seats are limited and an available email under the [account email identity rules](../account-email-identity/spec.md).

#### Scenario: EE - An exhausted seat limit prevents adding a member

- **GIVEN** all seats in a finite license are occupied
- **WHEN** an administrator tries to add a member with a previously unused email
- **THEN** the dashboard reports the seat limit and the directory contains no new member
- **AND** after a seat becomes available the administrator can retry with the same email

#### Scenario: EE - An equivalent email is already taken

- **GIVEN** a member already uses an email and seats are available
- **WHEN** an administrator tries to create another member with an equivalent spelling of that email
- **THEN** the dashboard reports that the member already exists and preserves the original account

### Requirement: Protect workspace owners during account deletion

The dashboard SHALL reject deletion of a member who owns any workspace. With RBAC enabled, deleting an eligible member SHALL remove that member’s role bindings in each joined workspace. A binding cleanup failure SHALL stop account deletion.

#### Scenario: EE - Transfer outstanding ownership before deleting an account

- **GIVEN** a member owns one workspace and belongs to another
- **WHEN** an administrator requests account deletion
- **THEN** the dashboard rejects the request and keeps the account
- **AND** once ownership has been transferred, a successful deletion removes the member from the directory and clears their RBAC bindings in both workspaces when RBAC is enabled

#### Scenario: EE - A failed role cleanup leaves the account in the directory

- **GIVEN** RBAC is enabled and a member with no owned workspaces belongs to several workspaces
- **WHEN** the administrator deletes the member and one workspace cannot remove the role bindings
- **THEN** the operation reports an error and the member account still exists

### Requirement: Keep manual group names unique and remove memberships with the group

When manual group management is available, the dashboard SHALL reject conflicting group names on creation or rename. Deleting a group SHALL remove its membership relationships and leave the member accounts intact.

#### Scenario: EE - A group may keep its own name but cannot take another name in use

- **GIVEN** two groups have different names
- **WHEN** an administrator creates a group with a name in use or renames one group to match the other
- **THEN** both conflicting changes are rejected
- **AND** saving the existing group with its original name does not cause a duplicate error

#### Scenario: EE - Deleting a group clears only its relationships

- **GIVEN** a member belongs to two groups
- **WHEN** an administrator deletes one group
- **THEN** the deleted group disappears from the member’s groups and the member remains in the directory and in the other group

### Requirement: Provision and deactivate members through SCIM

With SCIM enabled, provisioning SHALL distinguish an existing identity from exhaustion of licensed seats. Deactivating a synchronized user SHALL disable that member while retaining the account and its data.

#### Scenario: EE - A repeated provisioning request reports a duplicate even when full

- **GIVEN** SCIM created the member that consumed the final seat
- **WHEN** the directory retries creation for that identity and requests creation for a new user
- **THEN** the existing identity returns a uniqueness conflict and the new user is refused for lack of seats
- **AND** neither request adds a member

#### Scenario: EE - Deactivation preserves the synchronized account

- **GIVEN** an active synchronized member has existing account data
- **WHEN** the directory changes the user to inactive
- **THEN** the member is disabled and the account and its data remain available for administration

### Requirement: Apply SCIM group membership removals at the requested scope

A SCIM removal specifying members SHALL remove only the selected relationships. A removal of the entire members attribute or one with an empty member list SHALL clear the group.

#### Scenario: EE - Remove members by list or identity filter

- **GIVEN** a synchronized group contains several members
- **WHEN** the directory removes a subset by explicit member list or removes one member using a matching identity filter
- **THEN** only the requested members leave the group and all other members remain

#### Scenario: EE - An empty selection on a remove operation clears the group

- **GIVEN** a synchronized group has members
- **WHEN** the directory removes the entire members attribute or supplies an empty list for that removal
- **THEN** the group remains with no members and the corresponding organization accounts remain intact
