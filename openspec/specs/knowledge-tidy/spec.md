# Knowledge Tidy

## Purpose

Describe how reviewers distinguish duplicate content from semantic coverage and possible factual conflicts.

## Requirements

### Requirement: Present three kinds of findings without choosing a winner

The page SHALL present the three kinds of findings the knowledge service reports, Duplicate, Similar text and Possible conflict, each between two documents with a quoted passage from both. The page SHALL NOT present one side as the right one, and SHALL state that suggestions require review and that no findings does not prove there are no conflicts. How findings are detected is specified in `knowledge-fs: openspec/specs/tidy/spec.md`.

#### Scenario: Reworded copy

- **GIVEN** the knowledge service reports a Similar text finding based on semantic matches
- **WHEN** a reviewer opens its card
- **THEN** the percentage describes the share of text in one document covered by similar passages in the other
- **AND** the reviewer is reminded that facts can differ and to check both sources before disabling a document

#### Scenario: Semantic coverage alongside a conflict

- **GIVEN** a pair has both a possible conflict and a semantic coverage finding
- **WHEN** a reviewer opens the conflict card
- **THEN** the checklist repeats the coverage percentage and reminds the reviewer to compare the facts
- **AND** the card makes no claim of identical content

#### Scenario: Read a semantic score stored as one

- **GIVEN** a saved semantic score could be full coverage or a fraction rounded up by an older scan
- **WHEN** a reviewer opens a similarity or conflict card
- **THEN** the percentage is described as approximately 100% in the text and the accessible meter label
- **AND** an exact duplicate keeps its separate identical-content label

#### Scenario: Overlap is never shown as identical

- **WHEN** textual overlap or partial semantic coverage would round up to 100%
- **THEN** the label and the meter both show at most 99%
- **AND** only Duplicate findings are labelled "Identical"
