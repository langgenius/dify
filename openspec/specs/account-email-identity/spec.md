# Account Email Identity

## Purpose

Define when two email addresses identify the same Dify account, how sign-in and email changes resolve an address to an account, and how an operator repairs the stored equivalence value for existing accounts. Workspace invitations are specified in [Workspace Members](../workspace-members/spec.md).

## Requirements

### Requirement: Equivalent addresses share one normalized value

Every account SHALL store a normalized value of its email, and two addresses SHALL be equivalent exactly when their normalized values are equal. Normalization SHALL lowercase the whole address with Unicode case rules. For consumer Gmail (`gmail.com`, `googlemail.com`) it SHALL also drop dots and any `+tag` from the local part and use `gmail.com` as the domain. For consumer Microsoft (`outlook.com`, `hotmail.com`, `live.com`, `msn.com`), Apple (`icloud.com`, `me.com`, `mac.com`) and Proton (`protonmail.com`, `proton.me`, `pm.me`, `protonmail.ch`) domains it SHALL drop any `+tag`; Apple domains SHALL become `icloud.com`, and Proton SHALL also drop dots, underscores and hyphens from the local part. Any other domain SHALL keep its local part unchanged apart from case. Normalizing a normalized value SHALL return it unchanged.

#### Scenario: Case-only variants are equivalent

- **GIVEN** an address and the same address with different letter case
- **WHEN** both are normalized
- **THEN** they produce the same value

#### Scenario: Consumer Gmail ignores dots, tags and the googlemail domain

- **GIVEN** `First.Last+tag@googlemail.com`
- **WHEN** it is normalized
- **THEN** the value is `firstlast@gmail.com`

#### Scenario: Microsoft, Apple and Proton domains ignore tags

- **GIVEN** addresses with a `+tag` on a listed Microsoft, Apple or Proton domain
- **WHEN** they are normalized
- **THEN** the tag is dropped, Microsoft and Apple keep dots, Apple legacy domains become `icloud.com`, and Proton drops dots, underscores and hyphens

#### Scenario: Other domains keep the local part

- **GIVEN** an address with dots, underscores, hyphens or a `+tag` on a domain that is not listed, including subdomains of listed domains
- **WHEN** it is normalized
- **THEN** only the letter case changes

#### Scenario: Normalization is stable

- **GIVEN** a normalized value
- **WHEN** it is normalized again
- **THEN** the value is unchanged

### Requirement: Other services that write accounts follow the same rule

Dify publishes the acceptance cases of the normalization rule as a machine-readable list of input and expected value. Any change to the rule SHALL add acceptance cases that cover it. A service that writes Dify accounts directly SHALL produce the expected value for every acceptance case, so that Dify recognizes the accounts it writes.

#### Scenario: Dify produces every published acceptance case

- **GIVEN** the published acceptance cases
- **WHEN** Dify normalizes each input
- **THEN** each result equals its expected value

#### Scenario: EE - Accounts written by Dify Enterprise are found by equivalent addresses

- **GIVEN** an account that Dify Enterprise created or renamed
- **WHEN** Dify looks up an address equivalent to that account's email
- **THEN** Dify finds that account instead of treating the address as new

### Requirement: Resolve an address to one account

When workspace invitations, email registration, third-party (OAuth) sign-in or Web app sign-in resolve an address to an account, an account whose email matches the address exactly SHALL win. Otherwise the oldest account with an equivalent address SHALL be chosen. Console password and email-code sign-in are outside this requirement: they match only the address as entered or its lowercase form.

#### Scenario: Exact address wins, then the oldest equivalent account

- **GIVEN** two accounts with equivalent addresses, created at different times
- **WHEN** an address is resolved that matches one of them exactly
- **THEN** that account is chosen, and an address matching neither exactly resolves to the older account

### Requirement: Email changes reject addresses already in use

Changing an account's email from the Console or the Web app SHALL be refused when another account holds an equivalent address, or when the new address is the account's current address in any letter case. Changing to another spelling or alias of the account's own address SHALL be allowed. A refused change SHALL leave the account and its linked sign-in methods unchanged.

#### Scenario: Address equivalent to another account is refused

- **GIVEN** another account holding the same address, a provider alias of it, or a case variant of it
- **WHEN** an account requests to change its email to that address
- **THEN** the change is refused as an address in use

#### Scenario: Own provider alias is allowed

- **GIVEN** an account whose email is `john.doe@gmail.com`
- **WHEN** it changes its email to `johndoe+new@gmail.com`
- **THEN** the change succeeds

#### Scenario: Current address is refused and linked sign-ins are kept

- **GIVEN** an account with a linked third-party sign-in
- **WHEN** it requests to change its email to its current address, in the same or a different letter case
- **THEN** the change is refused as an address in use and the linked sign-in remains

### Requirement: Operators can repair stored normalized values

An operator command SHALL recompute the normalized value of every account. Without an explicit apply option it SHALL report what would change and write nothing. Applying SHALL be idempotent, SHALL skip an account whose email changed after it was read, and SHALL report groups of accounts that share a normalized value so an operator can review them. It SHALL never merge or delete accounts.

#### Scenario: Dry run reports without writing

- **GIVEN** accounts whose stored normalized value is missing or stale
- **WHEN** the operator runs the command without the apply option
- **THEN** the changes are reported and no account is modified

#### Scenario: Apply recomputes every account and is idempotent

- **GIVEN** accounts with missing, stale and correct normalized values
- **WHEN** the operator applies the command twice
- **THEN** the first run corrects every account and the second run changes nothing

#### Scenario: Duplicate groups are reported

- **GIVEN** several accounts whose normalized values are equal
- **WHEN** the operator runs the command, with or without the apply option
- **THEN** each group of such accounts is reported for review, and the dry run reports only groups formed by the values already stored

#### Scenario: Account changed during the run is skipped

- **GIVEN** an account whose email changes after the command reads it
- **WHEN** the command applies its changes
- **THEN** that account is not overwritten and is reported as skipped
