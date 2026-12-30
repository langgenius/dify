# Proposal

## Why

Workflow log readers need a way to reach the recorded node that made a Call. Call log readers also need a download address for each retained file, while file access stays governed by the original execution and current reader.

## What Changes

- Let an authorized Workflow log reader locate the Agent nodes that made Calls in the selected retained run.
- Include a scoped download address alongside the stable file reference in Console Call log details.
- Recheck access to the exact execution and delivered file when the reader follows the address.

## Capabilities

### Modified Capabilities

- `agent-v2-backend-run` covers the discovery and download behavior of retained Call logs.

## Impact

The Console gains an additive discovery contract and additive file metadata. The full Workflow execution view keeps its own permission. This change covers backend log navigation and attachment download.
