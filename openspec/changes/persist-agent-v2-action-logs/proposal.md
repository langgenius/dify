## Why

Reopening a workflow trace loses Agent V2 tool activity, making failed calls and retries difficult to diagnose.

## What Changes

Save a bounded history for new runs and show it in the existing trace viewer. Keep live events, execution quotas, model outputs and older runs unchanged. No backfill or standalone agent history is included.

## Capabilities

### Modified Capabilities

- `agent-v2-workflow-execution` gains historical tool call details.

## Impact

Operators can adjust the count and stored-JSON byte budgets for new logs. Existing deployments inherit defaults without migration.
