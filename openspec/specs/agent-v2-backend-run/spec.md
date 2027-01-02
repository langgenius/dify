# Agent V2 Backend Run

## Purpose

Define the observable lifecycle of one run in the standalone Agent backend. This is distinct from a product conversation turn or a Workflow attempt, which may apply its own retry and session policy.

See [Backend Composition](../agent-v2-backend-composition/spec.md) for behavior within an admitted run and [Backend Session](../agent-v2-backend-session/spec.md) for state carried across runs.

## Requirements

### Requirement: Classify known model failures

The backend SHALL distinguish a known model request timeout from a run limit or an unrelated failure using structured evidence.

#### Scenario: Identify a model request timeout

- **WHEN** a model request times out and the delegated run fails
- **THEN** the failure carries a stable timeout reason independent of the provider's error text
- **AND** a run budget or unrelated timeout does not receive that reason

### Requirement: Admit Each Keyed Run at Most Once Within Retention

The backend SHALL accept a new run asynchronously. Within retention, an identical normalized request with the same idempotency key SHALL return the original run and its current status without another execution, including when submitted to a different backend process sharing the same run store. Reusing a retained key for a different normalized request SHALL fail. Requests without a key SHALL create independent runs.

#### Scenario: Retry after losing the admission response

- **GIVEN** the first request was accepted and its response was lost
- **WHEN** the caller retries the same request with the same key while the original run is retained
- **THEN** the caller receives the original run and no model or tool work is started again

### Requirement: Separate Admission From Execution Failure

After a well-formed submission is admitted, the backend SHALL report execution-time validation and runtime failures through the run outcome. A disconnect from an event subscriber SHALL NOT cancel an admitted run.

#### Scenario: Reject an invalid module reference in an admitted run

- **WHEN** an admitted run refers to a module dependency that cannot be resolved
- **THEN** the run fails before resource acquisition or model invocation

### Requirement: Resume Observation Without Rerunning

A retained run SHALL expose ordered events through polling and streaming. Resuming from a cursor SHALL return only retained events after it. A stream SHALL close after delivering a terminal event; a cursor that already consumed the terminal event SHALL NOT receive it again. The backend SHALL commit the terminal event and its corresponding status together and SHALL publish at most one terminal event.

#### Scenario: Reconnect after a partial response

- **GIVEN** a subscriber consumed a text event before it disconnected
- **WHEN** it reconnects from that event's cursor and the run is still retained
- **THEN** it receives subsequent retained events without receiving the acknowledged event again or starting a new execution

#### Scenario: Observe an expired run

- **WHEN** a caller requests events for a run that is no longer retained
- **THEN** the backend reports the run as not found rather than reporting a successful empty run

### Requirement: Distinguish Cancellation Acknowledgement From Completion

The first accepted cancellation intent or terminal completion SHALL win. The backend MAY acknowledge cancellation before cleanup completes, but SHALL publish the cancellation terminal event only after the runner exits and its cleanup has run. A repeated accepted cancellation SHALL NOT produce another terminal event.

#### Scenario: Cancel while a runtime resource is still held

- **WHEN** cancellation is accepted while the runner holds an operation lease
- **THEN** the caller can receive acknowledgement while status is still running
- **AND** the cancellation terminal event follows release of the lease

### Requirement: Bound Execution Without Promising Crash Recovery

The backend SHALL enforce a model-request budget and an execution deadline. Exhausting either SHALL fail the run as a run-limit failure, not as caller cancellation. The backend SHALL stop admitting runs during orderly shutdown. It SHALL NOT automatically resume or restart a run after its owning process crashes.

#### Scenario: Replay after the execution owner crashes

- **GIVEN** the run record is retained but its owner crashed before reporting a terminal outcome
- **WHEN** the caller resubmits the same keyed request
- **THEN** the backend returns the retained run without restarting execution

## Verification References

- [Run routes](../../../dify-agent/tests/local/dify_agent/server/test_runs_routes.py), [scheduler](../../../dify-agent/tests/local/dify_agent/runtime/test_run_scheduler.py), and [terminal finalization](../../../dify-agent/tests/integration/dify_agent/storage/test_terminal_finalization.py) cover admission, cancellation and terminal behavior. See the [operations guide](../../../dify-agent/docs/dify-agent/guide/index.md#scheduling-and-shutdown-semantics) for transport, limits and shutdown details.
