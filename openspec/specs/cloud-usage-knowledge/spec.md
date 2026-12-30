# Cloud Knowledge Capacity

## Purpose

Define Cloud document occupancy and vector storage availability for billing and the [Documents page](../knowledge-documents/spec.md). Document counts and storage capacity measure different resources.

## Requirements

### Requirement: Count retained documents until removal

A document retained in a Cloud workspace SHALL occupy a document slot independently of whether it is enabled or its processing succeeded. A document that is still being deleted SHALL remain counted until its removal is complete.

#### Scenario: Disabling a document does not release a slot

- **GIVEN** an enabled document occupies the last available slot
- **WHEN** a member disables it and refreshes the document quota
- **THEN** the slot remains occupied and disabling the document alone cannot admit another upload

#### Scenario: A processing failure still occupies capacity

- **GIVEN** an uploaded document remains listed after processing fails
- **WHEN** the workspace's document count is refreshed
- **THEN** the failed document is included once while it remains in the workspace

#### Scenario: Only completed removal frees the document slot

- **GIVEN** a document is pending deletion and no other document changes occur
- **WHEN** usage is read during deletion and again after removal completes
- **THEN** the pending document counts on the first read and the second count is lower by one

### Requirement: Distinguish empty storage from an unavailable reading

Cloud SHALL report the plan's vector storage limit separately from measured usage. When no vector store is bound, the reading SHALL represent zero usage. If measurement fails after resolving the limit, the dedicated storage reading SHALL retain the limit and mark usage unknown.

#### Scenario: A workspace without a vector store has no measured usage

- **GIVEN** the workspace has a positive storage allowance, no bound vector store and available document slots
- **WHEN** the storage reading is checked as part of adding a document
- **THEN** usage is zero with the plan limit intact and this capacity check allows processing to proceed

#### Scenario: A failed reading preserves the limit without claiming free space

- **GIVEN** the plan limit is known but the storage measurement fails
- **WHEN** the member opens the Cloud billing usage view
- **THEN** the storage reading retains its limit and identifies unknown usage, and the usage card omits the meter and threshold claim

#### Scenario: Unverified storage blocks the Documents page

- **GIVEN** a member has selected files on the Documents page
- **WHEN** the confirmation check reports unknown usage or fails to read the quota
- **THEN** the page sends no files and prompts the member to try again later

#### Scenario: The classic knowledge API distinguishes paid access during a measurement failure

- **GIVEN** a classic knowledge operation checks storage and receives an explicit unknown-usage result
- **WHEN** the same storage check runs for Sandbox, Professional and Team
- **THEN** Sandbox receives a temporary unavailability error and the paid plans pass this check, subject to the operation's other limits

#### Scenario: A full storage allocation blocks a new upload

- **GIVEN** the latest reading has a finite storage limit and usage equals that limit
- **WHEN** a member confirms processing on the Documents page
- **THEN** the page blocks the upload even if a document slot remains
