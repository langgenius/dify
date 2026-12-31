# Code Outputs and HTTP Request Inputs

## Purpose

Specify which values can leave a Code node and how HTTP Request nodes construct typed requests. These rules apply before the [workflow's retry and error strategies](../workflow-execution/spec.md) determine the next path.

## Requirements

### Requirement: Validate declared Code outputs

A Code node SHALL check declared output names, shapes, element types and applicable limits before publishing a result. It SHALL identify missing outputs and reject extra top-level outputs where a schema is declared.

#### Scenario: A nested field is missing

- **GIVEN** an object output declares a nested number
- **WHEN** the program returns the parent object without the required number
- **THEN** the attempt fails and identifies the missing output path

#### Scenario: The program returns an extra output

- **GIVEN** the node declares one output
- **WHEN** the program returns that output and a second undeclared one
- **THEN** the result fails output validation and neither field is published as a successful result

#### Scenario: An array mixes element types

- **GIVEN** the node declares an array of strings
- **WHEN** one non-null element is a number
- **THEN** the attempt fails on the incompatible element even if earlier elements are strings

#### Scenario: Nested values exceed the depth limit

- **GIVEN** a program returns a deeply nested object
- **WHEN** validation enters a level beyond the configured maximum
- **THEN** the node reports a depth failure before downstream execution

#### Scenario: Boolean values in number outputs

- **GIVEN** the declared fields are a number and an array of numbers
- **WHEN** the program supplies true and a list containing false and true
- **THEN** the numeric outputs are one and a list containing zero and one

#### Scenario: A scalar exceeds its limits

- **GIVEN** a numeric scalar has configured range and precision limits
- **WHEN** the program returns positive or negative infinity or more fractional digits than allowed
- **THEN** infinities fail the range check and excess precision fails the precision check

### Requirement: Distinguish validation from JSON delivery

Code output validation SHALL be evaluated separately from downstream serialization. The current numeric range check does not exclude scalar NaN, and numeric arrays check element types without applying the scalar range check. Passing these checks does not guarantee that a value can be represented in JSON.

#### Scenario: Non-finite values reach different validation boundaries

- **GIVEN** the executor supplies a numeric NaN and a numeric array containing infinities and NaN
- **WHEN** the node checks the declared scalar and array outputs
- **THEN** these values pass the current output checks, unlike a scalar infinity
- **AND** consumers cannot assume the non-finite values survive JSON delivery

### Requirement: Apply the workflow failure strategy after retries

A failed Code attempt SHALL participate in configured retries before the selected error strategy takes effect.

#### Scenario: A retry repairs the output

- **GIVEN** the first result lacks a declared field and a retry is available
- **WHEN** the next attempt supplies the full result
- **THEN** only the successful output reaches the normal path and the failure branch stays idle

#### Scenario: Output validation keeps failing

- **GIVEN** a Code node has exhausted retries with invalid output
- **WHEN** the configured failure strategy is applied
- **THEN** a default strategy sends the fallback on the normal path, a failure branch sends error details only on that path and an unhandled failure stops the run

### Requirement: Preserve typed values in JSON request bodies

An HTTP Request node SHALL resolve variables in a JSON body as JSON values. Objects and numbers SHALL retain their types and a string in an unquoted value position SHALL become a JSON string.

#### Scenario: Pass a nested object

- **GIVEN** an upstream node produces an object containing another object and an array
- **WHEN** the request uses it as a property value
- **THEN** the receiver gets the nested structure without an extra layer of string encoding

#### Scenario: Keep a number numeric

- **GIVEN** the selected variable is a number
- **WHEN** the request inserts it into an unquoted JSON value position
- **THEN** the receiver gets a JSON number with the original value

#### Scenario: Encode an unquoted identifier

- **GIVEN** the template puts a string variable in an unquoted value position on a separate line
- **WHEN** the variable resolves to a UUID
- **THEN** the resulting request is valid JSON and the identifier is a string

### Requirement: Resolve authentication before sending

Bearer, Basic and custom header authentication SHALL require a nonblank resolved key. The request SHALL apply the configured header and scheme only after successful resolution.

#### Scenario: A selected key resolves to blank

- **GIVEN** the request uses Bearer, Basic or custom authentication
- **WHEN** the selected key is empty or contains only whitespace
- **THEN** the node reports an authorization configuration error before sending a request

#### Scenario: Use the configured authorization scheme

- **GIVEN** a nonblank key is available
- **WHEN** the request is prepared with Bearer, Basic or custom authentication
- **THEN** Bearer uses its scheme prefix, Basic encodes a username and password pair or preserves already encoded credentials, and custom authentication places the supplied value directly in the selected header
