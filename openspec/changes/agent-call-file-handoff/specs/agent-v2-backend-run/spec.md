## ADDED Requirements

### Requirement: Verify File Authority for Each Agent Call

Agent Call admission, dispatch and supplementation SHALL verify the original execution's authority for the selected files and the target's media constraints. External delivery SHALL also require a verified policy for the pinned recipient.

#### Scenario: Another execution selects a protected ToolFile

- **WHEN** an unrelated execution submits a protected file reference from the same workspace
- **THEN** the backend denies the transfer before the child receives the material

### Requirement: Retain Delivered Files Across Workspace Retirement

A successful handoff SHALL associate the actual stored file with its original Call. Replayed handoffs SHALL reuse the recorded association. Retirement SHALL preserve delivered files and resources belonging to other branches.

#### Scenario: The child publishes a file and the Parent later stops

- **WHEN** the child publishes its owned output and the runtime later retires
- **THEN** an authorized Parent can still obtain the file from the original Call
- **AND** the cancelled child's borrowed file permissions cease

### Requirement: Reauthorize Call File Downloads

Downloads SHALL check the actual runtime or Console reader's current authority. File metadata SHALL retain a stable reference and show a distinct reason for access denial, link expiry or deletion.

#### Scenario: A borrowed link is used after revocation

- **WHEN** the receiving child presents an existing link after its Call is stopped
- **THEN** the download is denied before streaming bytes
