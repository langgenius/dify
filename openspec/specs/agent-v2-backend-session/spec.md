# Agent V2 Backend Session

## Purpose

Define what carries over between separate standalone Agent runs. Resuming a session starts a new run; it does not resume an in-flight execution or replay its event stream. Product callers own the session and choose the effective configuration.

## Requirements

### Requirement: Use Current Configuration With Restored State

The backend SHALL build each run from the request's current configuration. It SHALL restore compatible state by module name, not position. A session snapshot SHALL NOT restore prior configuration, live runtime handles, or credentials. Removing an optional module SHALL NOT prevent restoring the retained modules solely because the module set has changed.

#### Scenario: Continue with an updated instruction

- **GIVEN** a prior run returned history and the caller now supplies a different instruction with that history
- **WHEN** the next run starts with the history module enabled
- **THEN** it can use the prior conversation history but uses the current instruction, not the earlier transient instruction

### Requirement: Preserve Resumable History Across Outcomes

With history enabled, the backend SHALL retain captured history without persisting transient instructions. It SHALL repair interrupted trailing tool calls before reuse rather than executing them to finish a prior run. A successful terminal outcome SHALL carry the resulting state snapshot. A failure or cancellation SHALL include a snapshot when the runner produced one after cleanup.

#### Scenario: Continue after a tool call was interrupted

- **GIVEN** the previous snapshot contains a tool call without a result because its run was interrupted
- **WHEN** the caller starts a new turn from that snapshot
- **THEN** history represents the interruption and the backend does not dispatch the old call to complete it

### Requirement: Validate Snapshot Compatibility

The backend SHALL accept supported legacy snapshots by converting them to the current state-only representation without restoring obsolete runtime objects. It SHALL reject unsupported versions or invalid state rather than silently treating them as empty history.

#### Scenario: Read a supported legacy snapshot

- **WHEN** a caller starts a run with a valid supported legacy snapshot
- **THEN** compatible state is available to that run and any returned snapshot uses the current representation

### Requirement: Reset Tool Call Budgets for Each Run

For a tool operation configured with a per-run call limit, the backend SHALL enforce that limit before dispatch. A new run SHALL start with fresh allowances even when it restores history from a run that exhausted its allowance.

#### Scenario: Call a limited tool in the next turn

- **GIVEN** the previous run exhausted the tool's call allowance
- **WHEN** a new run restores its history and invokes the tool within the new run's allowance
- **THEN** the previous run's usage does not cause the invocation to be denied

## Verification References

- [Runner tests](../../../dify-agent/tests/local/dify_agent/runtime/test_runner.py), [protocol tests](../../../dify-agent/tests/local/dify_agent/protocol/test_protocol_schemas.py), and [per-run tool limit tests](../../../dify-agent/tests/local/dify_agent/runtime/test_run_tool_limits.py). See [Agent run lifecycle](../../../dify-agent/docs/dify-agent/concepts/run-lifecycle/index.md) for state and compatibility details.
