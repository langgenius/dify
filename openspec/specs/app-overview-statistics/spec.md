# App overview statistics

## Purpose

Define the message-based metrics shown in an app's overview. Workflow run metrics follow [workflow runs and retention](../workflow-runs-and-retention/spec.md).

## Requirements

### Requirement: Scope overview data by app, time and invocation source

Overview statistics SHALL require access to an app that supports the requested metric. Daily statistics SHALL group records in the requesting account's time zone, include the start of a supplied range and exclude its end. Debugger calls SHALL be excluded.

#### Scenario: Count a local calendar day

- **GIVEN** a member queries one local day containing a production message at its start and a debug message at midday
- **WHEN** a second production message arrives exactly at the start of the next local day
- **THEN** only the first production message counts toward the selected day

#### Scenario: Refuse invalid metric requests

- **GIVEN** a member requests statistics for a foreign app, session interactions for a text generation app or an invalid date on an accessible supported app
- **WHEN** Studio evaluates each request
- **THEN** the first two report an unavailable app and the invalid date is reported as an input error

### Requirement: Report satisfaction and response time in their displayed units

Satisfaction SHALL report likes per thousand messages, rounded to two decimal places, with zero for a zero denominator. Average response time for text generation SHALL report mean provider latency in milliseconds.

#### Scenario: Calculate likes per thousand

- **GIVEN** a day contains three eligible messages, one liked, one disliked and one without feedback
- **WHEN** the member reads satisfaction for that day
- **THEN** the reported value is 333.33 and a calculated rate with a zero denominator is zero

#### Scenario: Convert mean latency to milliseconds

- **GIVEN** two eligible text generations have provider latencies of 0.25 and 0.75 seconds
- **WHEN** the member requests the day's average response time
- **THEN** the app reports 500 milliseconds
