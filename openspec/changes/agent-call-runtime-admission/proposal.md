# Agent Call Runtime Admission

## Why

Agent Call needs to authorize new and queued work against the configuration that the Parent actually runs. The service must observe later revocation and target changes before granting dispatch.

## What Changes

- Bind the effective delegation configuration and authorized upload references to the trusted Agent App or Workflow node execution.
- Enforce current actor, target, version and explicit material checks at admission and dispatch.
- Preserve previously admitted work and its history when dispatch is refused. Bind a new External Call to its current connection at dispatch.

Parent tools, child execution, scheduling, and material handoff remain in their respective changes. Existing Call history remains readable.

## Capabilities

- Add Agent Call admission behavior to `agent-v2-backend-run`.
