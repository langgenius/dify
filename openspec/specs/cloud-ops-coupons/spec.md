# Cloud Coupon Operations

## Purpose

Define how authorized Cloud operators issue shared or individual promotion codes through support cases and retrieve usage for the resulting codes.

## Requirements

### Requirement: Issue codes only from an eligible case

Cloud SHALL require a coupon case that is neither completed nor canceled. A shared code SHALL be generated directly. Individual codes SHALL be tracked as a generation task. The case SHALL retain successful output and close on completion.

#### Scenario: An ineligible case cannot issue codes

- **GIVEN** a case is completed, canceled or intended for another type of request
- **WHEN** an operator attempts to generate promotion codes
- **THEN** the operation is rejected without issuing a code or starting a generation task

#### Scenario: A shared code is available on completion

- **GIVEN** an open coupon case requests a shared promotion code
- **WHEN** the operator successfully generates it
- **THEN** the result is saved with the case and the case closes with the shared code available

#### Scenario: Individual codes can finish after the request returns

- **GIVEN** an open case requests individual codes and generation is still pending
- **WHEN** the operator checks the case before and after the task succeeds
- **THEN** the first check shows pending generation and the later check shows the saved result and completed case

#### Scenario: Failed generation does not appear complete

- **GIVEN** an individual code generation task has been accepted
- **WHEN** the task fails and the operator refreshes the case
- **THEN** the case reflects the failure without a successful code result

### Requirement: Limit usage export to codes associated with the case

Cloud SHALL require export authority and identifiable promotion codes generated for the selected case. An export SHALL be restricted to the usage of those codes.

#### Scenario: An incomplete result cannot be exported

- **GIVEN** the case has no generated codes or its result lacks usable code identifiers
- **WHEN** an authorized operator requests a usage export
- **THEN** the export is rejected without returning an unscoped report

#### Scenario: An export covers the selected case only

- **GIVEN** two coupon cases have issued different codes with recorded usage
- **WHEN** an authorized operator exports the first case
- **THEN** the report includes usage for its associated codes and excludes codes issued by the second case
