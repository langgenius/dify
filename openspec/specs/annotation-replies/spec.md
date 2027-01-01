# Annotation replies

## Purpose

Define how an app's editors import question and answer pairs and keep matching data consistent with edits. [Workflow execution](../workflow-execution/spec.md) describes the effect of a matching reply on a Chatflow turn.

## Requirements

### Requirement: Validate annotation CSV files before accepting an import

Studio SHALL read the first two columns as question and answer, strip surrounding whitespace and skip pairs containing a blank or the literal `NaN` in either field, ignoring case. Imports SHALL satisfy the configured record limits, a maximum of 2,000 characters per question and 10,000 per answer, and any positive subscription quota.

#### Scenario: Import only complete pairs

- **GIVEN** a CSV has a header, one complete pair, one blank answer and one question containing only NaN
- **WHEN** an editor imports it within a permitted range that allows one pair
- **THEN** the import enters the waiting state with one valid record
- **AND** a file with no valid pair or only one column is rejected

#### Scenario: Identify an oversized field

- **GIVEN** a CSV has a header and a valid question of 2,000 characters with an answer of 10,000 characters
- **WHEN** the editor adds a third line with a question or answer exceeding its limit by one character
- **THEN** the whole import is rejected and the error identifies the field, row 3 and its limit
- **AND** the original pair alone satisfies both length limits

#### Scenario: Reject an import that exceeds remaining capacity

- **GIVEN** an app has room for two more annotations under a positive quota and the file is within the per-import maximum
- **WHEN** the editor submits three valid pairs
- **THEN** no import starts, while two valid pairs fit the quota
- **AND** a file with more valid records than the per-import maximum is rejected even with sufficient quota

### Requirement: Update matching data only for committed annotation changes

A threshold-only change SHALL preserve the existing embeddings. Edits while annotation replies are disabled SHALL NOT trigger indexing. With replies enabled, a successful bulk deletion SHALL request index removal once per matched annotation in the app. Failed changes SHALL NOT remove matching data.

#### Scenario: Keep embeddings when adjusting the threshold

- **GIVEN** annotation replies are enabled and indexed questions exist
- **WHEN** an editor changes only the threshold to 0.75
- **THEN** the new threshold takes effect and existing annotations and embeddings remain in place without reindexing

#### Scenario: Skip indexing for disabled replies

- **GIVEN** an app has annotation replies disabled
- **WHEN** an editor adds, changes or removes an annotation
- **THEN** the edit is saved without an indexing request

#### Scenario: Remove only committed matches from the index

- **GIVEN** a selection repeats one annotation and includes another app's annotation
- **WHEN** the editor deletes the selection
- **THEN** only the matching annotation in this app is removed and its index deletion is requested once
- **AND** if the bulk change rolls back, the annotations remain and no index deletion is requested
