# API extensions and moderation

## Purpose

Define the checks for saving a workspace API extension and how moderation outcomes reach a model caller. [Workflow execution](../workflow-execution/spec.md) describes how Chatflow handles moderated turns.

## Requirements

### Requirement: Validate workspace API extensions before saving

Studio SHALL require a nonempty workspace-unique extension name, a nonempty endpoint and an API key of at least five characters. The endpoint SHALL pass a connectivity check with the effective key before creation or update. Editing with the keep-existing-key placeholder SHALL reuse the stored key. Reads SHALL mask keys.

#### Scenario: Reject duplicate names and short keys

- **GIVEN** the workspace already has an extension named Review
- **WHEN** a member creates another Review or proposes a four-character key for a new extension
- **THEN** validation fails before checking connectivity and no extension is added
- **AND** a distinct name and five-character key pass these field checks

#### Scenario: Keep the key on an ordinary edit

- **GIVEN** a member edits an existing extension using its current name and the keep-existing-key placeholder
- **WHEN** the configured endpoint accepts the connectivity check
- **THEN** the update uses the original key and subsequent reads still show a masked value

#### Scenario: Reject an unresponsive extension

- **GIVEN** a proposed new extension or an edit to a working extension passes field validation
- **WHEN** the endpoint fails its connectivity check
- **THEN** Studio reports a connection error without adding a new extension or replacing the previous settings

### Requirement: Enforce timely moderation verdicts across batches

An enabled hosted moderation check SHALL evaluate distinct nonempty segments, reuse verified workspace verdicts and group remaining text within the configured item and byte limits. All batches SHALL share a deadline. A confirmed rejection SHALL take precedence over an unavailable batch. Incomplete or late results SHALL NOT establish approval.

#### Scenario: Reuse a verified verdict for repeated text

- **GIVEN** one segment is already approved in this workspace and two other distinct segments fit separate batches
- **WHEN** a check receives the approved segment, the two other segments and a duplicate of one of them
- **THEN** the provider checks each new segment once and receives no previously approved text

#### Scenario: Enforce a timely rejection despite an outage

- **GIVEN** two batches are being checked and one becomes unavailable
- **WHEN** the other reports a flagged segment before the shared deadline
- **THEN** the caller receives the rejection for the current phase with its configured reply, without the rejected content

#### Scenario: Do not approve unchecked text

- **GIVEN** the first batch is approved and a later batch misses the deadline or returns fewer verdicts than requested
- **WHEN** moderation assesses the remaining text
- **THEN** the check reports unavailability for the unresolved text and a later live check must classify it again
- **AND** the timely approval remains reusable

### Requirement: Distinguish platform outages from explicit moderation failure

A recognized platform moderation timeout or outage without a confirmed rejection SHALL allow the model invocation to proceed. A stream SHALL continue enforcing available cached verdicts when supported. Explicit moderation policies SHALL report failure safely when their checker is unavailable.

#### Scenario: Allow continuation only for a recognized platform outage

- **GIVEN** a platform check times out with no known rejection
- **WHEN** the user submits a message
- **THEN** the model invocation can proceed without treating the message as newly approved
- **AND** during an affected stream a known cached rejection still blocks the flagged segment

#### Scenario: Report explicit policy failures safely

- **GIVEN** an application supplies its own moderation policy
- **WHEN** the checker becomes unavailable
- **THEN** the caller receives a retryable unavailability message without provider diagnostics or the unchecked result
