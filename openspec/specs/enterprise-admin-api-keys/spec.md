# Enterprise Admin API Keys

## Purpose

Define the management keys issued by the Legacy Enterprise administration dashboard and used by clients of the Admin API. [OpenAPI authentication](../openapi-auth/spec.md) covers separately issued OpenAPI credentials.

## Requirements

### Requirement: Create and revoke named management keys

An administrator SHALL supply a nonempty, unused name when creating an Admin API key. Deleting a key SHALL revoke its authority. A deletion request for an absent key SHALL report that it is missing.

#### Scenario: EE - Create a distinct key and reject duplicate names

- **GIVEN** an administrator creates a key with a previously unused name
- **WHEN** the administrator lists keys and tries to create another key with the same name or with an empty name
- **THEN** the first key appears in the list and both invalid creation attempts fail without adding another key

#### Scenario: EE - Revocation prevents later calls

- **GIVEN** a client has successfully used an Admin API key
- **WHEN** an administrator deletes it and the client repeats the operation with that key
- **THEN** authentication is denied and the requested operation is not performed
- **AND** repeating the deletion reports a missing key

### Requirement: Record successful key use before allowing the operation

A key-authenticated Admin API call SHALL require a recognized key and a successful update of its last-use time. Missing, malformed or unknown credentials SHALL be rejected.

#### Scenario: EE - A successful call advances the last-use time

- **GIVEN** a listed key has a known previous use time
- **WHEN** a client later authenticates with that valid key and performs an allowed operation
- **THEN** the operation succeeds and the dashboard shows a later last-use time for the key

#### Scenario: EE - A failure to record use prevents the operation

- **GIVEN** a client presents a valid key for a change and its last-use time cannot be updated
- **WHEN** the client submits the request
- **THEN** authorization fails without applying the change
- **AND** after use tracking recovers, retrying with the same key can complete the operation

#### Scenario: EE - Missing and invalid credentials grant no access

- **GIVEN** a client requests a protected administrative operation
- **WHEN** the client omits credentials, supplies a malformed authorization value or uses an unrecognized key
- **THEN** the operation is denied in every case
