# Classic Knowledge Bases and Document Indexing

## Purpose

Describe access, import and ongoing maintenance for classic datasets in the console. [Knowledge spaces](../knowledge-spaces/spec.md) and [upgrading classic knowledge](../knowledge-upgrade/spec.md) describe the newer library experience and migration.

## Requirements

### Requirement: Create a usable classic knowledge base

The console SHALL create a uniquely named knowledge base within the workspace, honor the applicable visibility policy and require an available embedding model when high-quality indexing needs one.

#### Scenario: Choose economical indexing

- **GIVEN** a member can create a classic knowledge base and has no configured embedding model
- **WHEN** the member selects economical indexing and a new name
- **THEN** creation can proceed without selecting an embedding model

#### Scenario: Use high-quality indexing

- **GIVEN** the workspace has a usable default embedding model
- **WHEN** a member prepares a high-quality import without specifying a different model
- **THEN** the import uses the default embedding model
- **AND** if no usable model can be resolved the member receives a model configuration error

#### Scenario: Select who can see the library

- **GIVEN** the workspace uses classic membership permissions
- **WHEN** the creator chooses private, all members or selected members
- **THEN** access follows the choice and changing from selected members to private removes the prior member list

#### Scenario: Creator access cannot be initialized

- **GIVEN** workspace roles govern creation
- **WHEN** the workspace fails to apply the creator's access policy
- **THEN** creation fails and no inaccessible new library remains in the list

### Requirement: Recheck grants and confirm deletion

The console SHALL enforce current read, edit, key management and delete permissions separately. Before deletion it SHALL show whether an app depends on the library when usage information is available.

#### Scenario: A member loses access

- **GIVEN** a member had a library open and has no other grant
- **WHEN** an administrator removes access and the member reloads or attempts an edit
- **THEN** the library is unavailable to that member and the edit is rejected
- **AND** an independently authorized workspace key continues to follow its own bindings

#### Scenario: Reading a dataset does not authorize key management

- **GIVEN** a member has dataset read access without workspace key management permission
- **WHEN** the member attempts to create or list workspace knowledge keys
- **THEN** management is refused even for a readable dataset

#### Scenario: Confirm a library used by an app

- **GIVEN** an authorized member opens deletion and the usage check finds an associated app
- **WHEN** the member reviews the warning
- **THEN** the member can cancel without changes or explicitly confirm deletion despite the association

#### Scenario: Clear key bindings after deletion

- **GIVEN** one key targets only this dataset and a second targets two datasets
- **WHEN** deletion succeeds
- **THEN** the sole binding no longer authorizes any request and the second key still works for its surviving dataset

### Requirement: Separate import estimates from indexing outcomes

An estimate SHALL preview the proposed import without adding documents. An accepted batch SHALL expose per-document processing outcomes, including failures.

#### Scenario: Estimate before import

- **GIVEN** a member has selected supported files and a splitting rule
- **WHEN** the member previews the proposed chunks and changes the rule
- **THEN** the member can compare estimates without adding documents or starting an indexing run

#### Scenario: One file fails to index

- **GIVEN** two files are accepted in one batch
- **WHEN** one completes and the other encounters a processing error
- **THEN** the status view distinguishes the completed document from the failed one and includes failure details
- **AND** only enabled, successfully indexed content is eligible for retrieval

#### Scenario: Pause and resume

- **GIVEN** a document is indexing
- **WHEN** the member pauses it and requests recovery
- **THEN** the paused document can resume while a second recovery on an unpaused document is refused

#### Scenario: Retry selected failures

- **GIVEN** the selection contains a disabled failed document twice, an archived document and a successful document
- **WHEN** the member retries the selection
- **THEN** only the eligible failed document is queued once and retry does not itself make it searchable

### Requirement: Maintain source and summary state

Website synchronization SHALL apply only to a live website source. Summary generation SHALL require an enabled summary index and valid targets. Retrieval SHALL exclude disabled content even when an index exists.

#### Scenario: Refresh an existing website document

- **GIVEN** a member has requested a refresh of a website document
- **WHEN** a second refresh arrives before completion
- **THEN** the second request reports an active sync and the original document remains the target of the first run

#### Scenario: Reject an ineligible source

- **GIVEN** an archived website document and an uploaded file are present
- **WHEN** the member requests website synchronization for each
- **THEN** neither document starts a website sync or loses its previous state

#### Scenario: Request summaries for a mixed selection

- **GIVEN** the summary index is enabled but one document is missing
- **WHEN** the member requests summaries for the entire selection
- **THEN** the operation fails without partially scheduling summaries for the remaining documents

#### Scenario: Disable a document with a summary

- **GIVEN** a searchable document has both segment and summary matches
- **WHEN** a member disables the document and indexing changes have taken effect
- **THEN** neither its segments nor its summary contributes a hit until the document is eligible again
