# Workflow Model Results and Parameter Extraction

## Purpose

Define the results available to downstream nodes after an LLM or Parameter Extractor runs. [Workflow execution](../workflow-execution/spec.md) defines graph-wide failure handling.

## Requirements

### Requirement: Complete one invocation through a direct response or polling

An LLM node SHALL supply the completed answer, usage and finish information for a successful invocation. A pending response SHALL provide progress without completing the node. The effective deadline and maximum polling attempts SHALL bound the wait.

#### Scenario: Stream a direct answer

- **GIVEN** the model supplies incremental text and finishes successfully
- **WHEN** a consumer reads all text events
- **THEN** the chunks form the answer exactly once and the closing event does not append the full answer again

#### Scenario: Wait for a polled result

- **GIVEN** a provider starts work and returns pending results before completing
- **WHEN** the node reports progress and then receives the finished answer
- **THEN** the final text event carries the completed answer once and downstream nodes receive the final outputs and usage

#### Scenario: Polling exceeds a limit

- **GIVEN** the provider continues reporting pending work
- **WHEN** the effective wait deadline or attempt limit is reached
- **THEN** the attempt fails with the corresponding limit error and does not publish a partial answer as success

#### Scenario: A provider returns an incomplete status

- **GIVEN** a provider reports success without a result or a pending job without continuation state
- **WHEN** the node processes that response
- **THEN** the attempt fails with a description of the missing information

### Requirement: Keep answer text, reasoning and structured data distinct

An LLM node SHALL respect its reasoning format. When a structured result is required the final object SHALL satisfy the declared schema before downstream use.

#### Scenario: Separate reasoning from the answer

- **GIVEN** the node uses separated reasoning and a response contains tagged reasoning
- **WHEN** the provider also supplies a dedicated reasoning value
- **THEN** the answer excludes tagged reasoning and the dedicated value takes precedence in the reasoning output

#### Scenario: Keep tagged output

- **GIVEN** the node uses tagged reasoning
- **WHEN** the model returns an answer with inline reasoning tags
- **THEN** the text retains the tagged content and the separate reasoning value is empty

#### Scenario: Use a validated object

- **GIVEN** structured output is enabled for an object with required properties
- **WHEN** the model supplies a conforming result
- **THEN** the downstream node can select the object separately from the text and usage outputs

#### Scenario: Reject an unusable structured result

- **GIVEN** the answer is readable but a structured result is required
- **WHEN** validation finishes with a missing object or a property of the wrong type
- **THEN** the node reports a structured output failure instead of silently providing a successful object

### Requirement: Expose extraction quality separately from execution status

The Parameter Extractor SHALL validate a model response against the declared parameters and expose the extraction flag, reason and normalized fields. A completed model call with invalid extraction SHALL still produce a node result that downstream logic can inspect.

#### Scenario: Extract from a tool call or a text response

- **GIVEN** the model returns a complete object in tool arguments or embedded in answer text
- **WHEN** all declared parameters have valid values
- **THEN** the result has a success flag of one, no failure reason and the extracted values

#### Scenario: No object can be extracted

- **GIVEN** the node requests a string and a number
- **WHEN** the model returns prose without a JSON object
- **THEN** the node completes with a zero success flag, an extraction reason, an empty string and zero

#### Scenario: A required field is missing

- **GIVEN** the model returns the expected number of fields but substitutes an unrelated name for a required parameter
- **WHEN** the node validates the result
- **THEN** the failure reason identifies the missing required parameter and the output contains its type default
- **AND** a response with too few parameters reports a count mismatch first

#### Scenario: Number conversion fails

- **GIVEN** the requested parameter is numeric
- **WHEN** the model returns a string that cannot be converted to a number
- **THEN** the result includes a zero success flag, a validation reason and zero for that field

#### Scenario: A choice is outside the allowed list

- **GIVEN** a string parameter has a fixed choice list
- **WHEN** the model returns a different string
- **THEN** the extraction is flagged as unsuccessful and the reason identifies the invalid selection
