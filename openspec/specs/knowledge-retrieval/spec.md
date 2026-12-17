# Knowledge Retrieval Test

## Purpose

Define how callers filter interactive knowledge queries and how the Retrieval Test page preserves or clears metadata conditions across retrieval modes.

## Requirements

### Requirement: Filter an Interactive Query by Metadata

The console and service APIs SHALL accept optional metadata filters on interactive text and image queries, scoped to the authorised knowledge base and current request. Filters MAY constrain creation dates, document types, entities, freshness, languages, node kinds, sources, tags and custom metadata. Each list SHALL contain at most 100 values and a custom metadata group SHALL contain at most 50 typed conditions combined by AND or OR.

#### Scenario: Pass filters through admission and streaming

- **GIVEN** a caller supplies tags and a custom metadata condition
- **WHEN** the caller requests admission and opens the resulting stream
- **THEN** the normalised filters accompany the query in the authorised knowledge base
- **AND** a later query without filters in the same session carries no filters

#### Scenario: Reject an invalid query filter

- **WHEN** a caller supplies an internal node selector, permission override, oversized list or invalid custom comparison
- **THEN** admission is refused without issuing a capability and a direct attempt to open the stream is rejected without forwarding the query

### Requirement: Set Custom Metadata Conditions in the Composer

For **Fast** and **Deep**, the composer SHALL let a user filter by existing metadata fields using typed comparisons. Applying conditions SHALL keep them visible when switching between these modes. **Research** tasks cannot accept filters, so selecting **Research** SHALL require clearing any active filters. Closing an unfinished edit SHALL leave the previous selection intact.

#### Scenario: Apply and clear a metadata condition

- **GIVEN** a user has selected a numeric metadata field
- **WHEN** the user applies a comparison against zero, switches to **Deep** and runs the query
- **THEN** the query includes the numeric comparison and **Research** stays unavailable until the user clears the condition
- **AND** the next query after clearing has no metadata filters
