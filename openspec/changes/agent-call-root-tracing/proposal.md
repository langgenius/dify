## Why

Operators need to follow delegated Agent executions from the App message or Workflow run that launched them and reconcile the usage of each execution across log views.

## What Changes

- Freeze capture, content and the export destination at the root execution.
- Attach verified Native, Temporary and External execution spans to their actual Parent Call.
- Expose collected third-party span links and deduplicated, permission-scoped usage through Agent Call logs.

## Capabilities

### Modified Capabilities

- `agent-v2-backend-run` adds inherited Agent Call tracing and execution-scoped usage.

## Impact

Adds nullable trace bindings and a Native execution usage read model. The existing exporter delivers the root trace and the existing model metering path remains the source for quota accounting.
