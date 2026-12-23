## ADDED Requirements

### Requirement: Review bounded tool history

An authorized trace viewer SHALL be able to review Agent V2 tool calls in start order across retries and parallel execution. The history SHALL preserve final status, display name, redacted inputs, outputs and available errors for both buffered and streaming modes. The history SHALL NOT change execution limits, downstream outputs or public stream visibility.

#### Scenario: Inspect a retry after a buffered failure

- **WHEN** a tool fails and a subsequent attempt succeeds using the same call identifier
- **THEN** reopening the trace shows both calls in order with distinct outcomes and no intermediate text was streamed

#### Scenario: Large tool results compete with error details

- **WHEN** the history exceeds its configurable per-node limits of 100 calls or 262144 bytes of stored JSON by default
- **THEN** the viewer sees a partial history indication and retained call identities and statuses take precedence over errors, followed by tool inputs and outputs
- **AND** the agent can still complete the remaining calls permitted by its execution policy

#### Scenario: Preserve compatibility and confidentiality

- **WHEN** a user reopens an older trace or a caller consumes a non-debugger node event
- **THEN** existing trace details remain available and no new historical tool data appears in the caller's event

#### Scenario: Show how long each call took

- **WHEN** a tool call reaches a final status, including a call that was rejected without being executed
- **THEN** its final live update and its saved history entry include the seconds elapsed since the call was first observed
- **AND** updates for calls that have not finished include no duration
- **AND** each retry attempt measures its own calls independently

#### Scenario: Identify the tool by its provider icon

- **WHEN** a tool call belongs to a prepared tool whose provider icon is known when the run is prepared
- **THEN** its live updates and its saved history entry include that icon as an image address or an emoji
- **AND** calls to tools without a known icon include no icon, so the viewer can show a generic one

#### Scenario: Tell the viewer when a request or response was not saved in full

- **WHEN** a tool request or response exceeds the per-field limit, or the history budget cannot keep it
- **THEN** the saved history entry marks that request or response as truncated, and the live update marks fields shortened by the per-field limit
- **AND** a request or response removed by the history budget is saved empty rather than as a partial value, while error text may keep a readable prefix
- **AND** a request or response saved in full carries no truncation mark
