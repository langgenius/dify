# Spec Delta

<!-- Add a Purpose for a new capability. Use the applicable OpenSpec delta headings. Attach each gherkin block to the requirement it verifies; for MODIFIED, preserve unchanged scenarios and existing gherkin blocks. -->

## ADDED Requirements

### Requirement: Example behavior

The system SHALL record an eligible vote for an open poll and SHALL reject votes for a closed poll.

#### Executable Scenario

```gherkin
Feature: Poll voting
  Scenario: Vote on an open poll
    Given an open poll with the option "Cats"
    When an eligible voter chooses "Cats"
    Then the poll has one vote for "Cats"
```

#### Scenario: Reject a vote on a closed poll

- **WHEN** a voter submits a choice to a closed poll
- **THEN** the vote is rejected without changing the tally
