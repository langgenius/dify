# Platform Jobs and MCP

## Purpose

Describe how platform clients follow a background operation and how an MCP client discovers and invokes operations. The [operation catalog](../openapi-operation-catalog/spec.md) defines the operation surface. [App MCP servers](../app-mcp-server/spec.md) expose individual applications separately.

## Requirements

### Requirement: Offer the next step for the current job state

A job SHALL be visible and stoppable only under its original caller and app. Waiting SHALL return the current state, any available result and the applicable next steps. A stop request SHALL report the observed state without inventing a completed cancellation.

#### Scenario: A bounded wait expires

- **GIVEN** the job is running and no result arrives before the wait ends
- **WHEN** the client receives the current state
- **THEN** the job remains running and the wait hint carries the same app and job identifiers

#### Scenario: An answerable form pauses a run

- **GIVEN** a job pauses at a form offering two actions that the caller can submit
- **WHEN** the client checks the job
- **THEN** the paused result lists both submission choices followed by a wait step for the resumed run

#### Scenario: A human must respond elsewhere

- **GIVEN** a form requires a recipient who cannot answer through this login
- **WHEN** the caller waits for the paused job
- **THEN** the response explains that a person must respond and offers a wait step without a submission action

#### Scenario: Stop an active job

- **GIVEN** the owner is following an active workflow job
- **WHEN** the owner requests a stop
- **THEN** the stop request targets that workflow and the returned job state can be checked again until it becomes terminal

#### Scenario: Continue a completed chat

- **GIVEN** a successful chat job has a conversation identifier
- **WHEN** the caller inspects its result
- **THEN** the caller receives a reply hint for the same conversation while a non-conversational operation has no reply hint

#### Scenario: Change the app or caller

- **GIVEN** a client has learned an existing job identifier
- **WHEN** it waits or requests a stop under a different app or identity
- **THEN** both operations report a missing job and the original execution is unchanged

### Requirement: Discover platform operations without widening authority

Platform MCP SHALL negotiate the session and list tools for authenticated clients. Operation discovery SHALL filter out deprecated operations and respect the supported caller kind. Invocation SHALL apply the underlying operation's authorization.

#### Scenario: Initialize and list tools

- **GIVEN** a valid bearer is available and platform MCP is enabled
- **WHEN** the client initializes and lists tools
- **THEN** the client receives protocol and tool information without running an application

#### Scenario: Discover available operations

- **GIVEN** two credentials admit different operation families
- **WHEN** the clients search for operations and follow each next offset
- **THEN** each receives the applicable non-deprecated entries without page duplicates and the last result has no next offset

#### Scenario: A client lacks authority

- **GIVEN** a client names an operation for which additional sign-in access is required
- **WHEN** the client tries to invoke it through a platform tool
- **THEN** the client receives the access challenge and no unauthorized change occurs

#### Scenario: Distinguish tool failure from protocol failure

- **GIVEN** a client has initialized successfully
- **WHEN** it calls an unknown tool and then a known tool whose operation fails without an authentication challenge
- **THEN** the first reply identifies invalid parameters and the second is a tool result with its error flag set

#### Scenario: Follow a run from MCP

- **GIVEN** a permitted tool invocation starts a background run
- **WHEN** the client receives the job result and follows the wait instructions
- **THEN** the client can retrieve the result under the same app and caller including any intervening pause
