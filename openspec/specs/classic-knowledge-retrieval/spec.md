# Classic Segments, Metadata and Retrieval

## Purpose

Define how editors change searchable content and compare classic hit testing with retrieval from a workflow. External knowledge connections have a separate lifecycle from local indexes. [Knowledge space retrieval](../knowledge-retrieval/spec.md) covers the newer experience.

## Requirements

### Requirement: Keep searchable segments consistent with edits

Editors SHALL be able to add, change and disable segments of a classic document. Child edits SHALL be confined to the selected parent and subject to the member's edit rights and applicable plan.

#### Scenario: Update an enabled segment

- **GIVEN** an enabled document contains a newly indexed segment with a unique phrase
- **WHEN** the editor replaces the phrase and indexing completes
- **THEN** the updated segment is retrievable with the replacement content and the old version is no longer returned

#### Scenario: Disable one segment

- **GIVEN** two segments of an enabled document can answer the same query
- **WHEN** one is disabled and its index update completes
- **THEN** only the remaining enabled segment can contribute a hit

#### Scenario: Restore edited keywords when re-enabling a segment

- **GIVEN** an editor has added or removed keywords on an economy segment
- **WHEN** the unchanged segment is re-enabled individually, in a batch or with its document
- **THEN** the searchable keywords agree with the saved selection for that segment
- **AND** segments without a usable selection still receive automatically extracted keywords

#### Scenario: Change a child chunk

- **GIVEN** a hierarchical document has two parent segments and the member can edit children
- **WHEN** the member edits a child of the first parent
- **THEN** the edit updates the child under that parent and attempting the same child under the second parent fails

#### Scenario: Cloud restricts child edits

- **GIVEN** a member can view a parent and its children on a Cloud plan without child editing
- **WHEN** the member attempts to modify a child
- **THEN** the change is refused and the original content remains readable

#### Scenario: A CSV import fails during indexing

- **GIVEN** an editor starts a segment import and several rows are saved
- **WHEN** indexing then fails
- **THEN** the import reports the failure and the number already saved so the editor can check existing rows before retrying

### Requirement: Apply metadata to owned documents

Metadata changes SHALL be limited to documents in the selected library. Removing a custom field or turning off built-in fields SHALL remove the affected values from ordinary field selection and filtering.

#### Scenario: Reject a mixed metadata update

- **GIVEN** the final requested change names a document from another library
- **WHEN** an editor submits the batch
- **THEN** no earlier valid change is written

#### Scenario: Remove a custom field

- **GIVEN** a field is present on multiple documents and a different field is still in use
- **WHEN** the editor deletes the first field
- **THEN** its values and field definition disappear from the library while the other field remains

#### Scenario: Toggle built-in fields

- **GIVEN** a library has user-defined metadata and built-in source information
- **WHEN** the editor turns built-in fields off and then on again
- **THEN** custom values survive and restored built-in fields reflect each document's own source and uploader

### Requirement: Retrieve eligible matches and attribute sources

Classic hit tests and workflow retrieval SHALL respect applicable metadata filters and limit returned sources to eligible content. A query without eligible matches SHALL return an empty result.

#### Scenario: Compare filtered hits with workflow sources

- **GIVEN** two similar documents have different values of the same metadata field
- **WHEN** a member tests the query and runs a workflow with the same filter and retrieval settings
- **THEN** both paths restrict matches to the selected value and returned source information identifies the matching document

#### Scenario: No metadata value matches

- **GIVEN** a filter excludes all documents
- **WHEN** the member runs a hit test and then an equivalent workflow query
- **THEN** the test returns no hits without adding a query history entry and the workflow supplies no sources

#### Scenario: A stale match points outside the library

- **GIVEN** a stored match refers to a segment owned by a different dataset
- **WHEN** a classic hit test formats its results
- **THEN** the foreign segment and its attachments are omitted

### Requirement: Use a workspace external knowledge connection

External retrieval SHALL use the selected connection and report provider failures separately from empty results. An authorized editor SHALL be able to confirm deletion after reviewing connection usage.

#### Scenario: Search an external knowledge base

- **GIVEN** an external library has an authenticated connection and no local embedding model
- **WHEN** a member tests a text query
- **THEN** the request uses the external provider and displays its returned content and source details

#### Scenario: Provider authentication or availability fails

- **GIVEN** a configured external provider rejects the credential or times out
- **WHEN** the member runs a hit test
- **THEN** the member sees a provider failure distinct from a successful query with zero matches

#### Scenario: Review an in-use connection

- **GIVEN** a connection is referenced by two external knowledge bases
- **WHEN** an administrator opens its deletion dialog and usage loads successfully
- **THEN** the warning reports both references and confirmation remains available to the administrator

#### Scenario: Usage cannot be checked

- **GIVEN** the connection usage check is pending or fails
- **WHEN** an administrator opens the deletion dialog
- **THEN** confirmation is disabled until a successful check and a failure offers a retry
