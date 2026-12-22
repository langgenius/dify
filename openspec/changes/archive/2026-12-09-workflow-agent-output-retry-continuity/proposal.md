# Proposal

## Why

Workflow Agent output validation retries currently start another Agent run with fresh tool quotas and stale session history. This can exceed the developer-configured limit and repeat completed work without explaining why the output failed.

## What Changes

- Retain cumulative limited-tool reservations and the latest session state across output-validation attempts within a single node execution.
- Provide safe, field-specific validation feedback on retry; preserve original output routing and fallback precedence.
- Keep fresh quotas for independent node executions and ordinary conversation turns. No UI, HITL, or deployment changes.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `agent-v2-backend-composition`: Support explicitly inherited reservations and keep exhausted tools visible.
- `agent-v2-workflow-execution`: Continue context and quota across output-validation retries.

## Impact

The standalone backend accepts an optional reservation summary. Omission preserves independent-run behavior and existing idempotency. API and Agent backend must both support explicit inheritance for retry continuity.
