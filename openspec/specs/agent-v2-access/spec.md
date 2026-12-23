# Agent V2 Access

## Purpose

Define how authorized users discover and manage published Agent V2 access via Web App, Workflow references, and the Service API.

## Requirements

### Requirement: Control Published Access Surfaces

The system SHALL present the access options available for a published Agent and SHALL restrict access management to users with the corresponding permission. Access settings SHALL be distinct from Agent orchestration configuration.

#### Scenario: View Service API access without management permission

- **WHEN** a user who can view a published Agent's Access Point lacks access management permission
- **THEN** the user cannot create or delete Service API keys or change whether Service API access is enabled

#### Scenario: Access an Agent outside the caller's workspace

- **WHEN** a caller uses Console Service API access management to read or change access for an Agent outside their current workspace
- **THEN** the system reports the Agent as not found and does not change its access settings

### Requirement: Include visible direct Agent App callers in usage

Dify and External Agent usage SHALL include visible Agent Apps that directly select the target in the shared draft or current published configuration. A caller SHALL count once across eligible paths and versions. Personal builds, older releases, self references, indirect callers and inaccessible Agent Apps SHALL contribute neither names nor counts. Workflow and Chatflow node usage and published Workflow impact SHALL keep their existing scopes.

#### Scenario: Count direct Agent App callers once

- **GIVEN** a visible Parent selects a child in its shared draft and current release and a Workflow selects only the Parent
- **WHEN** a user inspects the child's usage
- **THEN** the card and usage details count the Parent once, the list links to that Parent, and the indirect Workflow is absent
- **AND** deletion or disabling warnings account for direct Agent App use

### Requirement: Present quota-locked Roster Agents as unavailable

A quota-locked native Roster Agent SHALL open a restricted detail view with a way back to the Roster. The view SHALL provide plan upgrade guidance appropriate to the user's workspace role and SHALL protect Agent editing and access settings.

#### Scenario: Show a restricted Roster Agent detail

- **WHEN** a user follows a direct link to a quota-locked native Roster Agent
- **THEN** the Console presents the restricted detail view and provides a way back to the Roster
- **AND** the native Agent's controls are unavailable
- **AND** the view shows the Agent name and icon when the Console receives its authorized display identity

## Verification References

- [Console Agent API tests](../../../api/tests/unit_tests/controllers/console/agent/test_api_access.py) cover read-only access, unpublished Agents, and workspace isolation for the Service API toggle. [Conversation Runtime](../agent-v2-conversation-runtime/spec.md) defines snapshot selection once a request is admitted.
