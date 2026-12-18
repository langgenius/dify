# Proposal

## Why

Publishing a parent with a known invalid Call Agent reference would expose a configuration the parent cannot use. Editors need the same reference facts and safe remediation in the Workflow Checklist and the publish response.

## What Changes

- Check direct delegation references when publishing Agent configuration or a Workflow.
- Return structured findings and distinguish confirmed defects from incomplete checks.
- Resolve the source published version for referenced Agents and the selected configuration for inline Agents.
- Keep discovery, nested traversal, runtime dispatch and frontend navigation outside this change.

## Capabilities

### Modified Capabilities

- `agent-v2-composer` gains direct-reference publication gating and Workflow Checklist reads.

## Impact

Draft writes can retain unresolved references for repair. A failed publication attempt preserves the current published version.
