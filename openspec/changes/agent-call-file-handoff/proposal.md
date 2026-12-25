## Why

Delegated Agents need to share selected materials and results across execution workspaces. The caller, the receiving execution and a log viewer each need current permission to read a file.

## What Changes

- Resolve selected inputs and supplements against their trusted execution grants and the target's file profile.
- Attach verified child output to the original Call before releasing its workspace.
- Reauthorize downloads and preserve the metadata and source of delivered files.
- Require a verified receiving policy before sending files to a BYOA provider.

## Capabilities

### Modified Capabilities

- `agent-v2-backend-run` gains durable Call file delivery and scoped reads on Agent App and Workflow.

## Impact

Uses the existing file storage, Native run capabilities and BYOA transport. Persists upload provenance and Call file associations.
