# Enterprise Audit and Invocation Logs

## Purpose

Define organization-wide audit history and application invocation records in the Legacy Enterprise administration dashboard. [Workflow runs and retention](../workflow-runs-and-retention/spec.md) covers Studio run history and workspace app logs.

## Requirements

### Requirement: Query and download audit history by local calendar day

The audit view SHALL interpret a selected range from the start of the first local day through the end of the last. The dashboard SHALL support a CSV download in the browser’s time zone, including both archived and online records within the selected range.

#### Scenario: EE - Local calendar boundaries govern the audit list

- **GIVEN** audit events occur just before, within and just after a selected local date in a time zone different from UTC
- **WHEN** an administrator queries the audit log for that day
- **THEN** the online results include events on that local day and exclude events on the neighboring local days

#### Scenario: EE - Download a range spanning the archive boundary

- **GIVEN** there are archived and online events within the same selected date range
- **WHEN** the administrator downloads the audit history
- **THEN** the CSV contains events from both periods and displays timestamps in the browser’s time zone

### Requirement: Attribute audited actions without disclosing management secrets

Audit events SHALL preserve the operator name for a signed-in administrator. Actions performed with an Admin API key SHALL NOT expose the raw key in the audit record.

#### Scenario: EE - Represent session and key operators safely

- **GIVEN** an administrator performs an audited action using a named session and a client performs an audited action using an Admin API key
- **WHEN** the events are inspected in audit history and in the download
- **THEN** the signed-in operator is identifiable by name and neither representation exposes the raw key

### Requirement: Filter and page invocation logs across environments

The invocation log SHALL accept only a range whose start precedes its end. It SHALL include built-in and deployed environments in the combined view and restrict results to the selected environment in a scoped view. Paging SHALL keep a stable newest-first order.

#### Scenario: EE - A nonpositive interval is invalid

- **GIVEN** an administrator is querying invocation logs
- **WHEN** the end of the requested range equals or precedes its start
- **THEN** the range is rejected as invalid

#### Scenario: EE - A named environment excludes built-in calls

- **GIVEN** the same app has invocations in the built-in environment and two deployed environments
- **WHEN** the administrator filters to one deployed environment
- **THEN** the results and counts include only calls from that environment
- **AND** removing the environment filter restores calls from all three sources within the range

#### Scenario: EE - Calls sharing a timestamp remain individually reachable

- **GIVEN** several built-in and deployed invocations share a timestamp across a page boundary
- **WHEN** the administrator advances through the combined pages and returns to the previous page while the records are unchanged
- **THEN** each invocation appears once in the forward traversal and navigating back restores the previous results in the same order

### Requirement: Apply the invocation retention window by source

The dashboard SHALL hide built-in records older than the configured rolling retention window without deleting those records from their source. Cleanup SHALL delete expired deployed-environment records, stop on failure and leave younger records intact. The default retention period SHALL be 30 days.

#### Scenario: EE - Age out built-in and deployed invocations differently

- **GIVEN** both sources have invocations just inside and outside the configured retention window
- **WHEN** the administrator views invocation logs and the scheduled cleanup completes
- **THEN** only in-window invocations appear in the dashboard
- **AND** older built-in records remain at their source while older deployed records have been deleted

#### Scenario: EE - Cleanup stops after a failed batch and can continue later

- **GIVEN** expired deployment records require several cleanup batches and the first batch succeeds
- **WHEN** a later batch fails
- **THEN** the current cleanup stops without processing subsequent batches
- **AND** a later successful cleanup removes the remaining expired records and leaves unexpired records available
