## ADDED Requirements

### Requirement: Preserve Context and Quota During Output Retry

Each output-validation retry within the same node execution SHALL reuse the latest available session state and cumulative per-operation dispatch allowance at its original limit. The node SHALL provide failed field names, expected types and safe reasons without including raw invalid values in the correction feedback. A new independent node execution SHALL receive a fresh allowance.

#### Scenario: Retain reservations across an attempt with no calls

- **GIVEN** an Agent node uses two of three allowed calls and fails output validation
- **WHEN** a retry makes no calls and fails validation again
- **THEN** the next retry receives the latest context and failure feedback and may dispatch at most one additional call to that operation
- **AND** the node reports the cumulative usage against the original limit
