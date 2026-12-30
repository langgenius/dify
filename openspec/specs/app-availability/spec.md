# App Availability

## Purpose

Define how the Console presents workspace Apps locked by subscription limits.

## Requirements

### Requirement: Present quota-locked Apps as unavailable

The Console SHALL use the workspace App's availability to prevent users from opening or operating a quota-locked App in the editor. The locked view SHALL direct workspace owners and admins to the plan upgrade and direct other users to their workspace owner or an admin. The view SHALL show App metadata and export actions only when the Console already has authorized information about the App and the user has the applicable permissions.

#### Scenario: Show a restricted Console page on quota lock

- **WHEN** a user follows a direct link to a quota-locked workspace App or an already open App becomes quota-locked
- **THEN** the Console presents the locked view and provides a way back to the App list
- **AND** the editor and its navigation are unavailable while the App is locked
- **AND** the view shows the App name and icon when the Console receives its authorized display identity

#### Scenario: Open a quota-locked App from global search

- **WHEN** a user opens a quota-locked App from global search
- **THEN** the locked view explains the restriction once without an additional error notification

#### Scenario: Export a quota-locked App from a direct link

- **GIVEN** a user opens a direct link to a quota-locked App before viewing its editor
- **WHEN** the user is authorized to export the App
- **THEN** the locked header shows an Export action that downloads the App configuration without secret values
- **AND** users without export permission see the locked view without the Export action

#### Scenario: Show full-page loading during initial App access check

- **WHEN** a user opens an App and its initial detail query is pending
- **THEN** the Console displays a loading indicator across the content area while the App navigation remains hidden
- **AND** the App navigation appears only if the detail is available

### Requirement: Let workspace owners review and confirm App retention

When the subscription applies a plan change with an open retention window, the Console SHALL offer the workspace owner the same retention selection from Home, Studio, and Agents. It SHALL use the current workspace's service-provided window, shared limit, candidates, and default selection. Users without permission and workspaces with a closed or unavailable window SHALL have no confirmation entry point.

#### Scenario: Resolve App retention before showing the quota notice

- **GIVEN** a Cloud workspace exceeds its shared App and Agent quota
- **WHEN** a member opens Studio or Agents while the Console is determining their eligibility for an open retention window
- **THEN** the Console withholds the quota notice while the check is pending
- **AND** the Console shows the retention prompt directly when the check confirms an eligible open window
- **AND** the quota notice is available once the check completes without an eligible open window

#### Scenario: Review retention from a disabled recent App

- **WHEN** a member opens a disabled App from Home Recents
- **THEN** the quota dialog offers the last selection date and a way to review the selection only to an owner with an eligible open window

#### Scenario: Show the last day to change a downgrade selection

- **WHEN** an owner reviews a seven-day downgrade window
- **THEN** the notice and selection dialog count the downgrade date as day one and display the seventh UTC date
- **AND** a renewal window retains its supplied date and the service controls when submission closes
- **AND** the dialog explains that the current list stays active without confirmation, all other Apps and Agents stay disabled, and confirmation takes effect immediately and cannot be undone

#### Scenario: Confirm a shared retention selection once

- **GIVEN** an open retention window with a service-provided mix of Apps and Roster Agents
- **WHEN** the owner opens the selection and confirms an allowed set
- **THEN** the Console submits the complete set for that window and removes the confirmation entry point after success
- **AND** App and Agent availability and the shared quota are refreshed

#### Scenario: Filter a retention selection without losing choices

- **WHEN** the owner searches, changes supported filters, or sorts candidates while choosing resources to retain
- **THEN** resources already selected remain selected, including those hidden by the current filter
- **AND** the workspace limit applies to the complete selection
- **AND** at the limit the dialog explains how to deselect an App or Agent before choosing another

#### Scenario: Reject a changed retention window without resubmitting an earlier draft

- **WHEN** the current adjustment becomes stale, expires, or is confirmed in another session
- **THEN** the Console refreshes the current adjustment and prevents submitting the earlier selection again
- **AND** returning to the tab pauses confirmation until the current window is checked
- **AND** retryable failures keep the owner's draft available
