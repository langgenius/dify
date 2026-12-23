# Agent V2 Composer

## Purpose

Define product-side draft editing and binding changes for Agent V2. Workflow and snippet Composer operations target their respective drafts. Agent publication and runtime version selection are covered by [Lifecycle](../agent-v2-lifecycle/spec.md) and [Workflow Execution](../agent-v2-workflow-execution/spec.md).

## Requirements

### Requirement: Authorize Composer Mutations in the Target Workspace

The system SHALL scope Composer operations to the caller's current workspace and the requested draft. Node Composer mutations SHALL require permission to edit the target. The dedicated Save to Roster action SHALL also require permission to create an Agent in that workspace.

#### Scenario: A Workflow editor cannot create a Roster Agent

- **WHEN** a caller who may edit the Workflow but may not create Agents requests Save to Roster
- **THEN** the system denies the action without creating an Agent or changing the node binding

### Requirement: Separate Draft Editing From Publish Validation

Composer SHALL distinguish saving a draft from checking whether it is publishable. An explicit validation request SHALL check publish rules without changing saved state. Missing configured assets SHALL prevent publication, even when the draft can retain their references for repair.

#### Scenario: Validate a draft with an unavailable config asset

- **WHEN** a caller checks publication readiness for a configuration that still references a missing asset
- **THEN** validation rejects it without changing the saved draft or publishing a new snapshot

### Requirement: Preserve Quota-disabled Workflow Tool References

The Agent editor SHALL retain an existing Workflow tool reference when its Workflow becomes unavailable because of plan limits. It SHALL show the reference as unavailable, explain how access can be restored according to the editor's Workspace role, and preserve the ability to remove the reference. A Workflow disabled because of plan limits SHALL remain visible in the tool picker and SHALL be unavailable for selection.

#### Scenario: Review a Workflow tool disabled by plan limits

- **GIVEN** an Agent is configured with a Workflow tool that has been disabled because of Workspace plan limits
- **WHEN** an editor views its tools
- **THEN** the tool is still present with a plan limit explanation and the editor can remove it

### Requirement: Keep Roster Configuration Separate From the Node Job

Saving only the node job on a Roster-bound node, without requesting a binding conversion, SHALL update the draft node job without editing the shared Roster Agent configuration or replacing its binding.

#### Scenario: Change a node's task while retaining its Roster Agent

- **WHEN** a caller saves a different node task for a node that remains bound to its Roster Agent
- **THEN** the draft node uses the new task and the referenced Agent's configuration is unchanged

### Requirement: Copy a Callable Roster Snapshot Into an Owned Inline Agent

Copy from Roster SHALL require that the draft node currently references the source Roster Agent and that the source has an active Workflow-callable snapshot. The system SHALL create a distinct inline Agent from that snapshot, preserve the node job, and rebind the draft node without changing the source Agent.

#### Scenario: Copy while the source has newer unpublished edits

- **WHEN** a caller copies a Roster Agent with a callable active snapshot and different unpublished draft edits
- **THEN** the inline Agent starts from the callable snapshot, not the unpublished edits, and the node job is retained

#### Scenario: The expected source snapshot is stale

- **WHEN** a copy request specifies an expected snapshot that is no longer the source Agent's active callable snapshot
- **THEN** the system reports a version conflict without replacing the draft node binding

### Requirement: Create a Distinct Roster Agent When Saving to Roster

A successful Save to Roster from an inline Agent SHALL create a separate Roster Agent with an active published configuration and rebind the draft node to it. If creation fails because the requested name conflicts, the system SHALL report the conflict instead of rebinding the node to the existing Agent.

#### Scenario: Promote an inline Agent to the Roster

- **WHEN** an authorized editor successfully saves an inline Agent to the Roster
- **THEN** the draft node references the new Roster Agent, rather than making the original inline identity a Roster Agent

## Verification References

- [Console Composer tests](../../../api/tests/unit_tests/controllers/console/agent/test_api_access.py) cover edit and Agent creation permissions, validation, copy routing, and conflicting Roster names.
- [Workflow Composer repository tests](../../../api/tests/unit_tests/repositories/test_workflow_agent_composer_queries.py) cover binding conversion, configuration selection, and concurrent binding changes. [Composer validator tests](../../../api/tests/unit_tests/services/agent/test_composer_validator.py) cover validation rules.
