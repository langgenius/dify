# External Agent management and monitoring

## Purpose

Define how members verify, maintain and inspect External Agents. [Agent conversation runtime](../agent-v2-conversation-runtime/spec.md) defines production call eligibility for aggregate metrics.

## Requirements

### Requirement: Verify a connection before saving it

Only authorized members SHALL be able to verify and save an External Agent connection. Invalid authentication settings or denied access SHALL stop verification before contacting the remote service. Failed verification SHALL NOT authorize a save. Connection details SHALL omit credential values.

#### Scenario: Check permission before contacting a remote Agent

- **GIVEN** a member without management access submits a valid remote endpoint for verification
- **WHEN** the workspace checks the request
- **THEN** verification is refused and the remote service is not contacted
- **AND** invalid authentication settings from an authorized member also prevent remote verification

#### Scenario: Keep failed verification separate from a saved connection

- **GIVEN** a manager is verifying a proposed connection
- **WHEN** the remote service rejects the authentication check
- **THEN** the failure produces no successful verification that could be used to save the connection
- **AND** after successful verification and save the public details omit the credential

### Requirement: Prevent stale connection edits and separate profile changes

A connection save SHALL require the expected current revision. A stale edit SHALL report a conflict and preserve the newer connection. Editing display information or toggling availability SHALL leave the recorded connection saver and save time unchanged.

#### Scenario: Resolve a conflicting save

- **GIVEN** two managers start from the same connection revision and one saves a verified replacement
- **WHEN** the second submits a replacement based on the older revision
- **THEN** the second save conflicts and reloading shows the current connection, its saver and its save time

#### Scenario: Edit, disable and remove an External Agent

- **GIVEN** a manager has a saved External Agent connection
- **WHEN** the manager edits its displayed description and disables the Agent
- **THEN** the new description and disabled state are visible without changing the connection saver or save time
- **AND** the manager can re-enable it and after deletion the original detail lookup reports no such Agent

### Requirement: Limit monitoring detail by access

Monitoring SHALL return the aggregate summary without an app breakdown to members with summary-only access. An authorized caller SHALL receive only the requested, permitted and redacted trace step when inspecting raw content.

#### Scenario: Keep app details out of aggregate monitoring

- **GIVEN** two members may view a production summary but only one may inspect individual apps
- **WHEN** both open External Agent monitoring
- **THEN** the member limited to the summary receives no app list and the authorized member can see the breakdown

#### Scenario: Inspect only the permitted step

- **GIVEN** a trace contains several steps and a tool parameter carrying authorization data
- **WHEN** an authorized member opens the raw view for the tool step
- **THEN** the view contains only the selected step and the authorization value is redacted

### Requirement: Remove sensitive trace content before shortening it

Trace presentation SHALL redact credentials and signed links before truncation. File summaries SHALL omit private identifiers, download authority, embedded bodies and inline file data while preserving safe descriptive metadata.

#### Scenario: Avoid exposing a secret prefix at the display boundary

- **GIVEN** a credential or signed file link begins before the display limit and ends after it
- **WHEN** the trace is prepared for display
- **THEN** no usable link or credential fragment survives in the shortened text

#### Scenario: Show file metadata without its content

- **GIVEN** a reported file includes a name, type, size, private identifiers, a signed link and embedded bytes
- **WHEN** a member inspects the trace
- **THEN** the summary shows the sanitized filename, type and size without private identifiers, access details or file contents
- **AND** embedded file data in adjacent fields is also redacted
