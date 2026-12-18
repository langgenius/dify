## ADDED Requirements

### Requirement: Inherit the Root Trace Policy and Verified Call Ancestry

An Agent App message or Workflow run SHALL freeze tracing enablement, content capture and the export destination when execution starts. Native, Temporary and External Calls SHALL inherit the root policy and attach collected spans to the exact verified Parent invocation. Export failures SHALL leave business settlement and basic Call history intact.

#### Scenario: Tracing destinations and target settings change during delegation

- **WHEN** the root or a called Agent changes its tracing settings while the root executes
- **THEN** all delegated spans for that execution use the frozen root policy and destination
- **AND** the next root execution uses its own policy snapshot

#### Scenario: A user follows a provider trace from a Call log

- **WHEN** an exact Call span has a collected provider location and the reader still has the required root and target log access
- **THEN** the Call detail can return that provider span link
- **AND** the link is omitted if collection, location or permission is missing

### Requirement: Count Reported Usage Once per Executed Run

Call usage SHALL be keyed by actual execution identity and counted once across Parent and target log views. Native and Temporary SHALL preserve the result of existing metering. External SHALL use only usage explicitly reported by a verified Invocation receipt and SHALL keep zero and unknown distinct. External provider step tokens SHALL have no effect on usage totals or charging.

#### Scenario: A matched External Invocation is retried or supplemented

- **WHEN** multiple receipts describe the same accepted execution
- **THEN** the first verified usage report is retained once
- **AND** later replies, log reads and trace steps do not add another usage record
