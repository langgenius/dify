# Agent V2 Sandbox

## Purpose

Define the product contract for accessing runtime files, preserving Build Home state, and retiring Agent V2 sandbox resources. A Home Snapshot is an immutable version of a Home; a Workspace is a mutable runtime resource for a product scope; a Binding represents a participant with a private Home and resumable session. An operation lease grants temporary access to an existing Binding. These runtime resources are distinct from files uploaded as Agent configuration. See [Runtime Resources](../../../dify-agent/docs/dify-agent/concepts/runtime-resources/index.md) for the backend protocol and capability matrix.

See [Backend Resources](../agent-v2-backend-resources/spec.md) for the standalone service's resource behavior.

## Requirements

### Requirement: Authorize the Exact Working Directory Context

Console sandbox file operations SHALL authorize the requested Conversation, personal Build Draft, or Workflow Node Execution before using its associated active Binding. A caller SHALL NOT choose an arbitrary Binding or backend reference. Listing, reading, and downloading SHALL NOT fall back to another context's Binding when the requested one is unavailable.

#### Scenario: A different context has an active sandbox

- **GIVEN** the requested context has no active Binding and another context for the same Agent has an active Binding with files
- **WHEN** an editor requests the working directory for the first context
- **THEN** the request does not return files from the other context

#### Scenario: Open the folder before a sandbox is available

- **WHEN** an editor opens a working-directory folder and the API reports that no active Binding is available
- **THEN** the editor shows an empty folder without reporting it as a generic file error

### Requirement: Preserve Build Home Only When a Checkpoint Exists

Build Apply SHALL checkpoint the exact source Binding. When a checkpoint is returned, the applied shared configuration SHALL reference the new immutable Home Snapshot. When the backend reports that snapshots are unsupported, Apply SHALL still commit the configuration without a Home Snapshot; a new Binding SHALL start with the backend's default Home. An unavailable source Binding SHALL fail Apply rather than using another Binding.

#### Scenario: Apply a Build Draft on a snapshot-capable backend

- **GIVEN** the personal Build Draft has a valid source Binding and the backend returns a checkpoint
- **WHEN** Apply succeeds
- **THEN** the shared draft references the checkpoint and the active published configuration remains unchanged

#### Scenario: Apply without backend snapshot support

- **WHEN** Build Apply succeeds and the backend returns no snapshot because it does not support checkpointing
- **THEN** the shared draft reflects the applied configuration without a Home Snapshot
- **AND** a subsequent Binding uses the backend's default Home, not the Build Binding's files

#### Scenario: Reject a stale apply after checkpointing

- **WHEN** Apply creates a checkpoint but rejects writeback because a newer Build Draft save won the race
- **THEN** the shared draft is not replaced and the newer personal edits remain
- **AND** the unused checkpoint is discarded

### Requirement: Separate Operation Release from Resource Retirement

The runtime SHALL release an operation lease when the operation ends without retiring the Binding merely because the lease ended. A retired Binding SHALL NOT admit new operations. Physical collection SHALL follow committed retirement; a failed collection SHALL leave retired resources recorded for retry.

#### Scenario: Resume an eligible conversation after its prior operation ends

- **GIVEN** the prior operation released its lease and the conversation's Binding is still active and valid
- **WHEN** the conversation continues
- **THEN** the next operation can acquire a new lease for the same Binding

#### Scenario: Retry physical collection after a failure

- **WHEN** physical collection fails for a retired Binding
- **THEN** its retirement record remains available for retry and the Binding remains unavailable to new operations

## Verification References

- [Sandbox API tests](../../../api/tests/unit_tests/controllers/console/app/test_agent_app_sandbox.py) exercise request routing and error responses. [Working-directory tests](../../../web/features/agent-v2/agent-editor/preview/__tests__/working-directory-panel.spec.tsx) cover the no-active-Binding UI state.
- [Build Apply API tests](../../../api/tests/unit_tests/controllers/console/agent/test_agent_build_session.py) cover checkpoint and image-fresh results, stale source rejection, and compensation after a concurrent save.
- [Workspace service tests](../../../api/tests/unit_tests/services/agent/test_workspace_service.py) cover exact owner lookup, retirement, and retryable collection.
