## ADDED Requirements

### Requirement: Discover Recorded Agent Call Nodes From Workflow Logs

The Console SHALL let a reader admitted to a retained Workflow log discover the recorded Agent node execution identities that have direct Calls in that run. The result SHALL contain the identifiers and display labels needed for log navigation. Full Workflow execution data SHALL remain separately authorized.

#### Scenario: EE - A Workflow log reader opens Calls for a recorded Agent node

- **WHEN** a reader with Workflow log access discovers the Agent Call nodes for an admitted run
- **THEN** the reader can use an execution identity returned by discovery to open that node's Call log
- **AND** the full Workflow execution view continues to require its own permission

#### Scenario: A selected run has no Agent Call nodes

- **WHEN** an admitted run contains no recorded Agent nodes with direct Calls
- **THEN** discovery returns an empty list

### Requirement: Offer Scoped Downloads for Delivered Call Log Files

The Console SHALL supply a scoped download address for a delivered file only when the reader can access it and the file is available. Existing stable file references SHALL remain usable. A download SHALL recheck the reader's authorization and the recorded association between the selected execution, Call, and file before streaming any bytes.

#### Scenario: A log reader downloads a retained file from the original Call

- **WHEN** an authorized file reader follows the download address from an admitted Call log
- **THEN** the reader receives the retained attachment associated with that Call

#### Scenario: EE - A reader loses access after reading the Call log

- **WHEN** current log or file access is unavailable when the reader follows a previously returned address
- **THEN** the download returns no file bytes
