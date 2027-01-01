# Enterprise Human Input Messaging Administration

## Purpose

Define the Legacy Enterprise administration dashboard for deployments with Human Input messaging enabled. Administrators manage the current instant messaging (IM) channel, manual directory synchronization and organization-wide contact bindings. Workspace-specific overrides remain separate.

## Requirements

### Requirement: Manage one current organization channel

The dashboard SHALL allow an administrator to create a single organization IM channel with complete credentials. Reading settings SHALL expose saved configuration without credentials or side effects. Editing or testing a saved channel, replacing it or deleting it SHALL require its current identity and configuration version.

#### Scenario: EE - Create a channel only when none exists

- **GIVEN** the dashboard shows no configured IM channel
- **WHEN** an administrator submits valid complete settings and then attempts a second creation
- **THEN** the first request creates the current channel and the duplicate fails without replacing it
- **AND** reopening the settings shows no credentials and does not start a directory sync

#### Scenario: EE - Rotate credentials for the same provider organization

- **GIVEN** the current channel has synchronized identities and default bindings
- **WHEN** the administrator saves valid new credentials for the same provider and organization using the current configuration version
- **THEN** the channel keeps its identity, synchronized identities and bindings and receives a new configuration version

#### Scenario: EE - Distinguish a missing channel from a stale version

- **GIVEN** one administrator has saved a newer revision of the current channel
- **WHEN** another administrator attempts to edit, replace, delete or test with the previous version
- **THEN** the dashboard reports a conflict without silently retrying against the new settings
- **AND** a request addressing a channel that no longer exists instead reports it as missing

### Requirement: Require an explicit change of messaging organization

Changing IM provider or provider organization SHALL require explicit channel replacement. If the organization cannot be verified, an ordinary edit SHALL fail without replacing the channel. Successful replacement SHALL establish a new channel identity.

#### Scenario: EE - An ordinary edit cannot switch directories

- **GIVEN** the current channel has synced members
- **WHEN** an administrator edits its credentials to point to another organization or provider
- **THEN** the dashboard requests explicit replacement and retains the original channel
- **AND** if the organization cannot be verified the edit fails and the original channel still remains

#### Scenario: EE - Replacement starts a separate directory

- **GIVEN** the original channel has identities, bindings and prior synchronization results
- **WHEN** an administrator explicitly replaces it with a verified different channel
- **THEN** the dashboard shows a new channel identity and no longer offers the prior identities, default bindings or sync results as current

### Requirement: Start and inspect a manual directory sync

A manual sync SHALL use the current IM channel. Repeated starts during an active run SHALL return the same run and preserve the original initiator. The dashboard SHALL show the latest summary and allow separate pages of added, unmatched, failed, removed and skipped entries.

#### Scenario: EE - An unsynchronized directory has no latest result

- **GIVEN** the deployment has a newly created IM channel
- **WHEN** an administrator searches for identities and requests the latest sync
- **THEN** identity search returns an empty list and no latest run or results are available
- **AND** without any configured channel the directory itself is unavailable

#### Scenario: EE - A repeated start reuses the active sync

- **GIVEN** one administrator has started a sync that is queued or running
- **WHEN** another administrator requests a sync for the same current channel
- **THEN** both see the same run with its original initiator and no finish time until it ends
- **AND** the final summary includes the completion time and counts by outcome

#### Scenario: EE - Results stay within the selected outcome

- **GIVEN** the latest sync has records in several outcome categories
- **WHEN** an administrator selects one outcome and pages through its results
- **THEN** each page contains only that outcome and its corresponding total
- **AND** an unspecified or combined all-results category is rejected and unmatched entries do not create new contacts

#### Scenario: EE - A channel edit during sync prevents stale directory changes

- **GIVEN** a manual sync has started for the current channel version
- **WHEN** the channel changes before the directory updates can be applied
- **THEN** the obsolete run cannot overwrite current identities or bindings and its changes are not reported as a successful update

### Requirement: Bind members to current synchronized identities

The member list SHALL show a stable contact identity and the current organization binding summary, empty when unbound. Administrators SHALL choose a synchronized identity from the current channel. Changing a default binding SHALL preserve workspace overrides and replace both conflicting organization defaults together.

#### Scenario: EE - A contact survives a membership change

- **GIVEN** an organization member has an IM default and memberships in two workspaces
- **WHEN** the member is removed from one workspace and the administrator reopens the member list
- **THEN** the contact identity and organization default summary are unchanged
- **AND** contact details expose the bound identity for inspection

#### Scenario: EE - Only a current synchronized identity can be bound

- **GIVEN** the administrator is choosing an organization default for a contact
- **WHEN** the administrator supplies free-form provider user data or an identity from an earlier channel
- **THEN** the assignment fails and leaves existing bindings intact
- **AND** selecting an eligible identity from current sync results can complete the assignment

#### Scenario: EE - Reassignment preserves overrides and repeating it is safe

- **GIVEN** two contacts have different organization defaults and one has a workspace override
- **WHEN** the administrator assigns the second contact’s identity to the first and repeats the assignment
- **THEN** the first contact receives the selected default, the second has an empty default summary and the override survives
- **AND** the retry preserves the new binding identity

#### Scenario: EE - A failed reassignment loses neither prior default

- **GIVEN** two existing defaults would be replaced by one assignment
- **WHEN** the reassignment fails before completion
- **THEN** both original defaults remain in place and a conflicting edit is not retried automatically

#### Scenario: EE - Removing an organization binding leaves workspace overrides intact

- **GIVEN** a member has an organization default and an independent workspace override
- **WHEN** the administrator removes the default and repeats the removal
- **THEN** the member summary shows no organization binding, the workspace override remains and the repeat reports a missing binding
