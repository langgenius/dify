# Web App batch text generation

## Purpose

Define how a text generation Web App accepts a CSV file, runs its rows and lets the user recover from partial failures. [Web App runtime](../webapp-runtime-and-conversations/spec.md) defines individual generations.

## Requirements

### Requirement: Validate the batch before starting any generation

CSV headers SHALL match the configured prompt variable names in order. At least one nonempty data row is required. The Web App SHALL reject a batch with a blank required value or a string exceeding its configured maximum and identify the offending row and variable.

#### Scenario: Match the prompt columns before running

- **GIVEN** the prompt variables are Topic followed by Tone
- **WHEN** a user supplies Tone followed by Topic or provides only the correct header without data
- **THEN** the app reports the header mismatch or missing data respectively and starts no generation

#### Scenario: Report the first invalid row

- **GIVEN** Topic is required and allows at most five characters
- **WHEN** the first record contains Apple and the second contains only spaces or the six-character string Orange
- **THEN** the app identifies Topic on CSV line 3 and runs neither record
- **AND** a five-character value satisfies the length limit

### Requirement: Track each row through execution and recovery

The Web App SHALL run the first group of valid rows and advance pending rows as results arrive. It SHALL prevent another batch from replacing unfinished or failed work. Users SHALL be able to distinguish failed rows, request a retry and reset the results.

#### Scenario: Advance waiting rows without replacing the batch

- **GIVEN** a valid file contains enough rows for multiple full groups
- **WHEN** the user starts the file and tries to submit another file while the first group runs
- **THEN** the second submission is blocked and the first batch retains its rows
- **AND** when the first group completes, queued rows advance to running

#### Scenario: Recover failed rows or clear the batch

- **GIVEN** some rows generated text successfully and another row failed
- **WHEN** the user views the results and requests a retry of failed rows
- **THEN** the failed row can run again while completed rows keep their results
- **AND** resetting the batch clears both task states and generated text
