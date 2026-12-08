## Why

Agent App and Workflow operators need stable Call history with separate permission for each execution they inspect. A parent log includes the exchanges its Parent received and sent.

## What Changes

- Read ordered, sanitized Call exchanges and project direct Thinking updates.
- Locate retained Calls from an App message, Workflow node run or verified Native execution.
- Require each called Agent's current log permission before opening its execution and immediate children.
- Make retained BYOA Internal trace and its redacted Raw Data available through the exact admitted Call.

## Capabilities

### Modified Capabilities

- `agent-v2-backend-run` adds direct Call Thinking, layered log access and BYOA Internal trace reads.

## Impact

Adds read-only Console APIs, scoped runtime events and persisted sanitized log data. Existing runtime Inputs and Outputs remain available to the executing Agents.
