# Cloud Operations Access

## Purpose

Define access to Cloud support operations, including cases created through MCP, staff role assignments and audit history. These permissions govern the operations console separately from customer workspace roles.

## Requirements

### Requirement: Authorize support case creation through MCP

The Cloud support MCP service SHALL authenticate the operator and require permission to create support cases. Successful creation SHALL identify the operator in the audit history.

#### Scenario: Missing or invalid credentials cannot open a case

- **GIVEN** a client has no operator credential or presents an invalid one
- **WHEN** the client requests access to the support tools
- **THEN** authentication fails and no case is created

#### Scenario: A valid identity alone cannot create cases

- **GIVEN** the operator has a valid credential but lacks case creation permission
- **WHEN** the client attempts to create a case through MCP
- **THEN** access is denied and the case list remains unchanged

#### Scenario: Authorized creation records the operator

- **GIVEN** the authenticated operator has case creation permission
- **WHEN** the client lists the available tools and submits a valid case through the creation tool
- **THEN** the case is available for follow-up and the audit entry attributes the action to that operator

### Requirement: Authorize and audit individual operations

Cloud SHALL check permissions for reading a case, reopening it, handling refunds and exporting coupon usage separately. Audited changes SHALL retain their original success or failure result if writing the audit entry fails.

#### Scenario: Case readers cannot authorize financial actions

- **GIVEN** an operator can read cases but holds no execution, export or reopening permissions
- **WHEN** the operator opens a refund case, reads its credit usage and attempts to preview or execute a refund
- **THEN** case details and usage are readable but access to refund preview and execution is denied

#### Scenario: Export and reopening require independent grants

- **GIVEN** a case reader receives coupon usage export permission but no reopening permission
- **WHEN** the reader exports usage from an eligible coupon case and tries to reopen a closed case
- **THEN** the export succeeds and reopening is denied without changing the closed case

#### Scenario: An audit write failure preserves the action outcome

- **GIVEN** an authorized operation has already succeeded or returned a business error
- **WHEN** recording the audit entry fails
- **THEN** the original result reaches the operator and the audit failure is reported separately

### Requirement: Validate roles against the operations permission catalog

A custom Cloud operations role SHALL have a valid key, a nonempty name and at least one recognized permission. Unknown codes SHALL invalidate the entire change. Built-in system roles SHALL reject edits and deletion.

#### Scenario: A role can grant a known permission once

- **GIVEN** an administrator provides a valid role key and name
- **WHEN** the same known permission is selected twice with incidental whitespace
- **THEN** the saved role contains a single grant of that permission

#### Scenario: Unknown or absent permissions invalidate a role

- **GIVEN** an administrator creates a role or edits an existing role
- **WHEN** the proposed permissions are empty or include an unknown code alongside a valid one
- **THEN** the operation fails without creating a partial role or changing the existing grants

#### Scenario: Built-in roles cannot be customized in place

- **GIVEN** an administrator selects a system role
- **WHEN** the administrator tries to change its permissions or delete it
- **THEN** both requests are rejected and existing assignments retain the original grants

### Requirement: Recompute effective access from current assignments

A Cloud operator's effective permissions SHALL be the union of assigned role grants. Replacing roles SHALL remove omitted assignments. Deleting a custom role SHALL revoke access provided only by that role on subsequent authorization checks.

#### Scenario: Replacing roles replaces effective permissions

- **GIVEN** a case reader is also assigned a refund role
- **WHEN** an administrator replaces the assignments with the reader role and a coupon export role
- **THEN** the next access read includes case reading and export, and the operator can no longer preview refunds

#### Scenario: A replacement containing a missing role fails intact

- **GIVEN** an operator has existing assignments
- **WHEN** an administrator submits a replacement containing one valid and one unknown role
- **THEN** the replacement fails and all original assignments remain effective

#### Scenario: Removing a role revokes only its grants

- **GIVEN** a support operator has separate case reader and export roles and no other grants
- **WHEN** the export role is deleted and the operator next requests case details, billing information for that case and a coupon usage export
- **THEN** case and billing reads remain allowed while export is denied

#### Scenario: An empty assignment revokes role access

- **GIVEN** an operator relies solely on assigned roles
- **WHEN** an administrator replaces the roles with an empty list
- **THEN** the next access read has no role grants and protected support operations are denied
