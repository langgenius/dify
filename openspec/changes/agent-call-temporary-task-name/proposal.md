# Proposal

## Why

Several temporary children in one run share the same generic label. A short name supplied by the Parent helps readers distinguish their assignments in Thinking and Logs.

## What Changes

Allow a Parent to name a new temporary assignment. Return that name with its live updates and retained Call records, including continuations. Label formatting belongs to the client.

## Capabilities

### Modified Capabilities

- `agent-v2-backend-run` adds an optional temporary assignment name.

## Impact

Existing unnamed Calls and configured targets keep their current presentation data. The nullable field is added through a forward migration for installations that have already applied the original Agent Call schema.
