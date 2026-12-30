# Plugin parameter options

## Purpose

Describe how Studio obtains selectable values for tool and trigger parameters after [plugin permissions](../plugin-management/spec.md) have been checked.

## Requirements

### Requirement: Resolve the credential for the selected provider

A tool requiring authorization SHALL use the selected or applicable default credential. Trigger options SHALL use the requesting member's active subscription draft when present and otherwise the matching saved subscription. Studio SHALL NOT request options with missing required credentials or a mismatched plugin package.

#### Scenario: Choose between a trigger draft and a saved subscription

- **GIVEN** an editor is configuring a trigger and has a matching active subscription draft
- **WHEN** the editor requests choices for a dynamic parameter
- **THEN** the choices are requested with the draft credentials
- **AND** when the draft is missing or expired the matching saved subscription is used if available

#### Scenario: Reject a missing credential or wrong package

- **GIVEN** a tool requires authorization
- **WHEN** the member requests options without an available credential or for a package inconsistent with the selected plugin
- **THEN** the request fails without sending credentials to an options provider

### Requirement: Distinguish an empty option set from a failed lookup

A successful lookup with no choices SHALL return an empty list. A plugin's business rejection SHALL retain the reported reason. Internal plugin errors SHALL hide private diagnostics.

#### Scenario: Represent a successful empty lookup

- **GIVEN** the plugin accepts the request but has no branches available
- **WHEN** an editor opens the branch selector
- **THEN** the lookup succeeds with an empty list

#### Scenario: Handle a rejected lookup

- **GIVEN** a plugin refuses to list branches for the selected credential
- **WHEN** the member requests branch options
- **THEN** the permission refusal is reported to the member
- **AND** if the plugin instead reports an internal failure, its diagnostic text is withheld
