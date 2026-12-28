## ADDED Requirements

### Requirement: Project Only the Parent's Actual Call Exchanges

Agent App and Workflow Call history SHALL retain ordered, sanitized exchange events, independent status reasons and the final reply when present. Thinking SHALL include only the admitted Parent's immediate Calls.

#### Scenario: A remote authorization action precedes a stop

- **WHEN** an External Call reports an authorization requirement and later stops
- **THEN** current status reflects the latest authoritative facts
- **AND** Call history retains the original safe authorization action and the final reply independently

### Requirement: Authorize Each Execution Before Traversing Its Calls

A Console reader SHALL be authorized for the exact source address. Following a Native target or accessing its child exchanges directly SHALL require current target log access. File and full Workflow permissions SHALL be checked separately.

#### Scenario: A reader with A log access follows B

- **WHEN** a reader can see A's logs and lacks B's log grant
- **THEN** the reader can review A's actual B handoff
- **AND** B's execution and its direct child calls remain inaccessible

### Requirement: Read Internal Trace Through the Exact Delegated Invocation

External Internal trace reads SHALL derive the Invocation from the verified Call and require current External target log access. The trace SHALL reflect retained steps and the recorded root capture policy. Raw Data SHALL require explicit root content capture.

#### Scenario: A reader's External log grant is revoked

- **WHEN** the reader requests a previously available trace or Raw Data location
- **THEN** the direct request is denied
- **AND** the separately authorized business handoff remains available
