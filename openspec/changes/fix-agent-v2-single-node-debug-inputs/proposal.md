# Proposal

## Why

Editors cannot debug a built-in Agent V2 node that references upstream values they have yet to save in their draft.

## What Changes

Collect referenced task and enabled route inputs when debugging a built-in Agent V2 node. Accept the shared workflow selector format and retain compatibility with earlier Agent V2 callers. Snapshot-only metadata inputs continue to be resolved from the editor's draft or supplied by the caller.

## Capabilities

### Modified Capabilities

- `agent-v2-workflow-execution` covers the inputs and validation for single-node debugging.

## Impact

The Workflow editor and draft execution of built-in Agent V2 nodes are affected. Classic Agent and External Agent retain their input contracts.
