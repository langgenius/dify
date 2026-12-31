# App and Knowledge Service API Clients

## Purpose

Describe what an integration can do with app and dataset credentials, how it keeps end users separate and how to follow an accepted write. [OpenAPI authentication](../openapi-auth/spec.md) describes the separate platform API.

## Requirements

### Requirement: Resolve the app and end user before running

The Service API SHALL require a valid credential, an available workspace and app, enabled API access and the caller fields required by the operation. End-user identity SHALL be specific to the app.

#### Scenario: A disabled app cannot run

- **GIVEN** a client still holds a previously accepted app key
- **WHEN** the app is disabled or the owner turns off API access before the next request
- **THEN** the request reports the availability or API access failure and no generation starts

#### Scenario: Missing caller information

- **GIVEN** a chat request has an accepted app credential but no required user value
- **WHEN** the client submits it
- **THEN** validation fails before the app begins generating a response

#### Scenario: The same caller label is reused

- **GIVEN** a client uses the same user label with two different app keys
- **WHEN** it starts a conversation in each app
- **THEN** the two histories are separate and neither app can continue the other's conversation

#### Scenario: Another caller knows a message identifier

- **GIVEN** two end users use the same app
- **WHEN** one requests the other's conversation or submits feedback for the other's message
- **THEN** no foreign content is returned and no feedback is applied to that message

### Requirement: Read results and control the original task

The Service API SHALL distinguish blocking results from an event stream. A stop request SHALL apply only to a matching task in the calling app and end-user scope. History pagination SHALL preserve that scope.

Generated Service API clients SHALL preserve the identifiers reported for human input and external waits in blocking Chatflow and Workflow pause reasons.

#### Scenario: Compare a blocking and a streaming answer

- **GIVEN** a chat app supports both response modes
- **WHEN** a client requests a blocking reply and a separate streaming reply
- **THEN** the first returns the completed answer in one response and the second exposes incremental events with identifiers that tie them to the run

#### Scenario: Identify a paused execution

- **GIVEN** a blocking Chatflow or Workflow run pauses for human input or an external agent
- **WHEN** a client parses the pause reasons
- **THEN** it retains the reported form version and node execution ID for human input so the caller can choose the matching submission API
- **AND** it retains the wait type, wait ID, frame ID, node execution ID and published execution ID for an external agent
- **AND** it accepts older responses that omit these fields without inventing values

#### Scenario: Use the wrong app mode

- **GIVEN** a client has a valid key for a text generation app
- **WHEN** it requests a chat conversation
- **THEN** the operation reports an incompatible mode and creates no chat history

#### Scenario: Stop a live task

- **GIVEN** a streaming chatflow response has returned a task identifier
- **WHEN** a different user requests a stop and then the original user requests it
- **THEN** the unrelated request leaves the task running and the owner's request signals that task to stop

#### Scenario: Read older records

- **GIVEN** a member of the integration has more conversations and messages than fit on one page
- **WHEN** the client continues the conversation list with its last identifier and requests earlier messages with the first message identifier
- **THEN** the next page stays within the original user and conversation scope and does not repeat the boundary record

### Requirement: Apply current knowledge bindings on every operation

A resource token SHALL cover only live API-enabled knowledge bases bound to it in an available workspace. A collection request SHALL exclude unusable bindings and fail when none remain.

#### Scenario: List a mixed set of bindings

- **GIVEN** a token covers an app, one usable knowledge base and a disabled one
- **WHEN** the client lists knowledge bases
- **THEN** only the usable knowledge base is returned and removing that last usable grant causes access to fail

#### Scenario: Distinguish inaccessible targets

- **GIVEN** a client addresses an unbound dataset, a bound missing dataset and a bound API-disabled dataset
- **WHEN** the client requests each dataset explicitly
- **THEN** the first request is forbidden, the second reports a missing resource and the third reports disabled access

#### Scenario: A document belongs to another library

- **GIVEN** the caller may use two libraries
- **WHEN** it supplies a document from the first library under the second library's identifier
- **THEN** the mismatched request cannot read or change that document

### Requirement: Follow document writes and preserve compatibility

The knowledge client SHALL distinguish accepted import work from completed indexing. Compatibility operations SHALL preserve public identifiers, input meanings and failure categories.

#### Scenario: Import text or a file

- **GIVEN** a writable dataset has an indexing configuration
- **WHEN** the client submits named text or a supported multipart upload
- **THEN** each accepted import identifies the document and batch for subsequent status checks
- **AND** a missing file fails validation before indexing

#### Scenario: Check a batch without documents

- **GIVEN** the requested library exists but the batch query has no matches
- **WHEN** the client checks processing status
- **THEN** the response contains an empty result while a missing library yields a resource error

#### Scenario: Rename through a legacy text operation

- **GIVEN** a document already has indexed content
- **WHEN** the client supplies a new name and an explicit null text value through the compatibility entry point
- **THEN** the document is renamed without reindexing while an empty string is treated as a content update

#### Scenario: Use a legacy knowledge source import

- **GIVEN** a source accepts page or file coordinates
- **WHEN** the client submits a page with its workspace or a file with its bucket and an idempotency key
- **THEN** the accepted response identifies a processing run and retains the item coordinates and retry identity
- **AND** invalid input is distinguished from an unusable upstream reply

#### Scenario: Bind several knowledge tags

- **GIVEN** an editor submits several knowledge tags for one accessible library
- **WHEN** the editor reads its tags and then removes one binding
- **THEN** only the requested binding is removed and the tags on other libraries remain unchanged
