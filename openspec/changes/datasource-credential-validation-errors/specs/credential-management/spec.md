## ADDED Requirements

### Requirement: Distinguish installed datasource credential validation outcomes

When a member creates or changes API-key credentials for an installed datasource plugin, Dify SHALL require positive provider validation before saving. Dify SHALL report provider-declared validation failure, provider-declared rate limiting, and unavailable or unconfirmed validation as distinct outcomes with stable identifiers. A failed validation SHALL leave existing credential values and name intact and prevent creation of a new credential.

#### Scenario: Known validation failure during creation

- **WHEN** an installed datasource provider declares a credential validation failure for a new API-key credential
- **THEN** Dify reports the known validation failure and no credential is created

#### Scenario: Rate-limited update

- **GIVEN** a member has an existing datasource API-key credential
- **WHEN** the installed datasource provider reports a rate limit while validating replacement values
- **THEN** Dify reports rate limiting and the stored credential retains its prior name and values

#### Scenario: Provider validation cannot be confirmed

- **WHEN** validation cannot run, ends without positive confirmation, or reports an unrecognized failure
- **THEN** Dify reports that validation is unavailable and saves no changes

#### Scenario: Name-only edit

- **GIVEN** a saved datasource API-key credential
- **WHEN** a member changes only its name
- **THEN** Dify saves the new name without contacting the provider or replacing the credential values

### Requirement: Explain datasource credential validation failures in Console

The Console SHALL localize its primary explanation based on the validation outcome identifier. It MAY show a safe provider message as supplemental detail for a known validation failure. Dify SHALL include the server request identifier when available. Credentials and internal traces SHALL remain out of user-visible errors.

#### Scenario: Localized rate-limit explanation with request identifier

- **GIVEN** the Console uses a non-English locale and the server has a request identifier
- **WHEN** the provider reports a validation rate limit
- **THEN** the Console shows the localized retry-later explanation and makes the request identifier available for support

#### Scenario: Unsafe provider detail stays out of the response

- **WHEN** a known validation failure includes provider text containing a credential value
- **THEN** the user receives the localized primary explanation without the credential value
