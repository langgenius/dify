## Why

A Parent can delegate to a saved BYOA External Agent and continue an active remote Task without losing Call identity, authorization, or asynchronous delivery.

## What Changes

- Run External Calls on the general worker's `conversation` queue with the shared durable Call scheduler.
- Record the Call's owned Invocation, dispatch-selected connection revision and scoped remote Task identity.
- Deliver matching input and authorization requests, persist one-shot supplements and observe actual cancellation.
- Allow explicit context continuation only after a verified prior Task terminal in the same scope and connection revision.

## Capabilities

### Modified Capabilities

- `agent-v2-backend-run` gains BYOA A2A delegation.
