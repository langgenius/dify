# Enterprise Plugin Distribution and Instance Settings

## Purpose

Define deployment-wide plugin distribution and per-instance editing in the Legacy Enterprise administration dashboard. [Plugin management](../plugin-management/spec.md) covers workspace operations and installation policy.

## Requirements

### Requirement: Distribute a selected plugin version across workspaces

Enabling installation in every workspace SHALL apply the selected plugin version to current eligible workspaces and to new workspaces. Applying the policy again SHALL skip installations already at the selected version. Disabling it SHALL stop future automatic installs and preserve existing installations.

#### Scenario: EE - Apply the same version to workspaces with different starting states

- **GIVEN** one active workspace lacks the plugin, another runs an earlier version and a third already runs the selected version
- **WHEN** the administrator enables installation in every workspace and distribution succeeds
- **THEN** the first workspace receives the plugin, the second is upgraded and the third keeps its installation without reinstalling

#### Scenario: EE - Retry distribution after a workspace fails

- **GIVEN** one eligible workspace cannot install the selected version while another can
- **WHEN** the administrator applies the policy and it is applied again after the failure clears
- **THEN** the successful workspace retains its installation and the missed workspace receives the selected version on retry

#### Scenario: EE - Turning off automatic installation preserves existing workspaces

- **GIVEN** the policy is active for a selected plugin version
- **WHEN** a workspace is created while the policy is active and another is created after the administrator turns it off
- **THEN** the first receives the version and keeps it after the change
- **AND** the later workspace receives no automatic installation from that policy

### Requirement: Keep unsaved instance settings local to the selected instance

When instance management is available, the dashboard SHALL keep pending replica and resource edits separate from saved values. Refreshing the same instance SHALL preserve unsaved resource values. Switching instances SHALL reset the editor to the new instance’s values.

#### Scenario: EE - Switching instances discards pending replica changes

- **GIVEN** an administrator has edited the replica count without applying it
- **WHEN** the administrator selects another instance with a different replica count
- **THEN** the control displays the newly selected instance’s count and no scale operation is submitted for either instance

#### Scenario: EE - Refreshing the same instance preserves a resource draft

- **GIVEN** an administrator is editing resource limits for one instance
- **WHEN** the instance details refresh with the editor still open
- **THEN** the edited values remain visible
- **AND** selecting another instance replaces them with that instance’s values

#### Scenario: EE - Discarding or completing a resource edit clears pending values

- **GIVEN** an instance has saved resource limits and the administrator enters new values
- **WHEN** the administrator discards the changes
- **THEN** the editor restores the saved values
- **AND** when another edit is confirmed and completes, the editor no longer presents a pending draft
