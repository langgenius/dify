# Console Client Authorization

## Purpose

Specify which access a member can give a client, how a device obtains consent and how to end a connection. [OpenAPI authentication](../openapi-auth/spec.md) defines admission once a caller presents a credential.

## Requirements

### Requirement: Choose personal access independently for workspaces and resources

Members SHALL be able to choose all, selected or no access separately for workspaces and individual resources. A selection SHALL require at least one eligible entry. A saved scope SHALL remain subject to current permissions.

#### Scenario: Choose resources across workspaces

- **GIVEN** a member can select apps and knowledge bases in two workspaces
- **WHEN** the member grants selected resources with no workspace access
- **THEN** the owning workspaces can be discovered without granting workspace-wide operations or access to sibling resources

#### Scenario: A token with no business access

- **GIVEN** both scope categories are set to none
- **WHEN** a client lists workspaces with the new personal token
- **THEN** discovery is empty and business operations have no grant

#### Scenario: Reject a stale selection atomically

- **GIVEN** a member edits a token name and adds a resource that has become unavailable
- **WHEN** the member saves the edit
- **THEN** the operation fails and the prior name and grants remain intact

#### Scenario: Narrow an existing grant

- **GIVEN** a client can use two selected apps with a personal token
- **WHEN** the owner removes one app and switches the console to a different workspace
- **THEN** the same token loses access to the removed app and retains the other grant while the member remains eligible

#### Scenario: Revoke a personal token

- **GIVEN** a client holds a working personal token
- **WHEN** the owner revokes it and the client repeats an authorized request
- **THEN** authentication with the old token fails

### Requirement: Manage individual resource bindings

Resource tokens SHALL start with at least one app or knowledge base in the active workspace. Renaming SHALL preserve bindings. Each request SHALL use the remaining bindings of the relevant resource type.

#### Scenario: Choose one of several apps

- **GIVEN** a resource token is bound to two apps and a knowledge base
- **WHEN** the client calls the app service without specifying an app
- **THEN** the service asks for an app identifier and accepts an explicitly selected bound app

#### Scenario: Remove one binding

- **GIVEN** a client has access to two knowledge bases through the same token
- **WHEN** an administrator renames the token and then removes one binding
- **THEN** the rename preserves both grants and the removal takes away only the selected grant on the next request

### Requirement: Allow one decision for a pending device

Device sign-in SHALL display the pending client to a signed-in member and associate approval with the confirming account. A pending request SHALL issue no usable credential before approval. A device SHALL be able to collect the approved credential only once.

#### Scenario: Wait for a decision

- **GIVEN** the browser has not confirmed the displayed device code
- **WHEN** the device polls at the allowed interval and then too soon
- **THEN** the first poll reports pending and the second asks the device to slow down

#### Scenario: Approve with the intended account

- **GIVEN** a browser displays a pending request for a device
- **WHEN** the user selects the intended signed-in account and approves
- **THEN** the device receives that account's credential on the first successful poll and cannot collect it again

#### Scenario: Deny a device request

- **GIVEN** a pending device is awaiting confirmation
- **WHEN** the member denies access and the device polls
- **THEN** the device receives a denial without a credential and the same code cannot then be approved

#### Scenario: The device code expires

- **GIVEN** a pending request reaches its expiry before confirmation
- **WHEN** the device polls and the member attempts to approve
- **THEN** the device sees expiry instead of pending and the member must start a fresh request

### Requirement: Separate provider consent from connected agent grants

Third-party OAuth consent SHALL identify the registered client and bind code exchange to its credentials and redirect address. Members SHALL be able to inspect and disconnect individual MCP agent grants.

#### Scenario: Review and authorize a client

- **GIVEN** a registered client presents an allowed redirect address
- **WHEN** the member reviews the client and authorizes it
- **THEN** the client receives an authorization code that can be exchanged with the matching secret and redirect address for access and refresh credentials

#### Scenario: Refuse mismatched exchange details

- **GIVEN** a member has issued an authorization code
- **WHEN** the client uses a different redirect address or an incorrect client secret
- **THEN** the exchange fails without issuing credentials

#### Scenario: Disconnect one agent

- **GIVEN** a member has two active MCP connections
- **WHEN** the member inspects the granted scopes and disconnects one connection
- **THEN** the disconnected agent immediately loses access and the other grant remains usable
