# Proposal

## Why

A Composer editor needs to choose a currently usable target, inspect the published release, and repair existing references when an asset changes. Runtime dispatch needs the same target identity and exact release facts for the actual execution principal.

## What Changes

- Add independent candidate, saved-reference status, and Card reads for Agent App and Workflow Composer.
- Scope candidates and Cards to the caller's workspace and existing target access rules.
- Provide detached target and exact-version facts for runtime admission and dispatch.
- Keep workflow publication enforcement and runtime orchestration in their own changes.

## Capabilities

### Modified Capabilities

- `agent-v2-composer` gains target discovery and versioned reference inspection.

## Impact

These are additive read contracts. Existing saved candidate identities and previous Composer clients continue to work.
