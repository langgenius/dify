# Agent V2 Backend Resources

## Purpose

Define observable behavior when the standalone Agent backend materializes, uses, and checkpoints sandbox resources. The Dify API owns product authorization and durable resource retirement; see [Agent V2 Sandbox](../agent-v2-sandbox/spec.md).

See [Agent Stub](../agent-v2-agent-stub/spec.md) for sandbox-initiated file transfers and configuration access, as distinct from Binding file operations.

## Requirements

### Requirement: Materialize a Distinct Binding With Its Own Home

Each successful creation SHALL produce a distinct Binding even when the caller reuses the same Home Snapshot. When no snapshot is requested, the Binding SHALL start with the backend's default Home. Attaching a Binding to an existing Workspace SHALL require backend support; unsupported attachment SHALL fail rather than silently create a different Workspace.

#### Scenario: Create two Bindings from one snapshot

- **GIVEN** a snapshot-capable backend and an available Home Snapshot
- **WHEN** the caller creates two Bindings from that snapshot and writes a file to the first Binding's private Home
- **THEN** the second Binding's Home and the immutable snapshot do not acquire that change

#### Scenario: Materialize a Home on OpenShell

- **WHEN** a caller creates a Binding on OpenShell with a Home Snapshot reference
- **THEN** it starts from the deployment image; OpenShell does not restore the referenced snapshot

### Requirement: Checkpoint the Exact Source Binding

When checkpointing is supported, the backend SHALL capture the specified Binding's Home as an immutable snapshot, not its mutable Workspace contents. A backend without checkpoint support SHALL report that no snapshot was created. A failed checkpoint SHALL NOT use another Binding as its source.

#### Scenario: Checkpoint with files in both scopes

- **GIVEN** the specified Binding has one file in its Home and a different file in its Workspace
- **WHEN** the caller successfully checkpoints its Home and materializes a new Binding from that snapshot in a new Workspace
- **THEN** the new Home includes the Home file without copying the old Workspace file

### Requirement: Release Operation Resources Without Replacing the Binding

A run that uses a Binding, or a Binding file operation, SHALL acquire the specified Binding and release any lease it acquired when the operation ends, including on failure or cancellation. Releasing an operation SHALL NOT destroy the underlying Binding. Acquiring a Binding whose resource is gone SHALL fail rather than silently materialize an empty replacement.

#### Scenario: Read Binding files after a run ends

- **GIVEN** a completed run left a file in a Binding that remains available
- **WHEN** a caller reads the file using that Binding
- **THEN** the operation can acquire a new lease and read the previously written file

## Verification References

- [Home Snapshot tests](../../../dify-agent/tests/local/dify_agent/server/test_home_snapshots.py), [Local backend tests](../../../dify-agent/tests/local/dify_agent/runtime_backend/test_local.py), and [Binding file tests](../../../dify-agent/tests/local/dify_agent/server/test_binding_files.py). See [Runtime Resources](../../../dify-agent/docs/dify-agent/concepts/runtime-resources/index.md) for backend-specific behavior.
