# Prompt and Code Generation Helpers

## Purpose

Describe how an author generates or revises instructions for an individual workflow node or a basic app. Whole-workflow generation and graph editing are separate operations.

## Requirements

### Requirement: Select generation or revision from the current content

The helper SHALL use the selected draft node to generate from empty content or the default code template for the requested language. With existing content it SHALL distinguish a workflow node edit from a basic app prompt edit.

#### Scenario: Start a model or agent instruction

- **GIVEN** the selected draft node is an LLM or Agent node and the current instruction is empty
- **WHEN** the author requests generation
- **THEN** the helper generates a prompt for the selected node type using the author's instruction

#### Scenario: Replace the default code template

- **GIVEN** a Code node is empty or contains the unmodified default template for its selected language
- **WHEN** the author requests code in Python or JavaScript
- **THEN** the helper generates code in the chosen language and treats the template as a starting point

#### Scenario: Revise a workflow node

- **GIVEN** a node is selected and its current content is neither empty nor the default template
- **WHEN** the author asks for a change
- **THEN** the helper revises the supplied content in the context of that workflow node

#### Scenario: Revise a basic app prompt

- **GIVEN** the author supplies existing prompt text without a node identifier
- **WHEN** the author requests a revision
- **THEN** the helper revises the existing prompt without requiring a workflow draft

### Requirement: Report why generation cannot proceed

The helper SHALL distinguish unavailable targets, incompatible inputs and model configuration failures. A failed lookup SHALL stop generation before a model is invoked.

#### Scenario: Look up a missing target

- **GIVEN** generation starts from blank content with a selected node
- **WHEN** the app is missing, its draft is absent or the requested node is absent from that draft
- **THEN** the helper identifies the missing app, workflow or node respectively and returns no generated content

#### Scenario: An unsupported node is selected

- **GIVEN** a draft contains a node other than an LLM, Agent or Code node
- **WHEN** an author requests generation from empty content for that node
- **THEN** the helper reports the unsupported node type

#### Scenario: No starting point is available

- **GIVEN** there is no selected node and the current content is empty
- **WHEN** the author requests generation
- **THEN** the helper reports incompatible parameters

#### Scenario: A model is unavailable

- **GIVEN** the request has a valid target and instruction
- **WHEN** the model provider is uninitialized or its quota is exhausted
- **THEN** the response distinguishes missing provider setup from exhausted quota and neither case yields replacement content
