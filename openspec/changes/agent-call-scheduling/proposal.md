## Why

The same Agent Call can outlive its broker message, worker process or Parent run. Durable scheduling and separate cancellation facts let both Parent entrypoints recover without starting duplicate work.

## What Changes

- Apply backend workspace concurrency and preserve admission order for eligible Calls.
- Persist dispatch and observation leases, execution deadlines and cancellation facts.
- Close owned descendants on Parent stop or completion and on Workflow termination.
- Resolve missing native receipts with an authenticated read of the original admission.

## Capabilities

### Modified Capabilities

- `agent-v2-backend-run` gains durable Call scheduling and cancellation.
