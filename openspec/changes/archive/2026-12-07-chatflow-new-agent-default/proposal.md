# Proposal

## Why

Chatflow editors cannot add a New Agent node when the global New Agent setting is enabled unless operators also enable a Chatflow-specific setting.

## What Changes

- Use the global New Agent setting for node availability in both Workflow and Chatflow.
- Remove the Chatflow-specific setting and its Docker alias from Web configuration.
- Apply the change to node selection. Agent execution and session continuity are outside the scope.

## Capabilities

### Modified Capabilities

- `agent-v2-workflow-execution` updates node availability in Workflow and Chatflow editors.

## Impact

Deployments that previously used the Chatflow-specific setting to hide New Agent in Chatflow will offer New Agent there whenever the global setting is enabled.
