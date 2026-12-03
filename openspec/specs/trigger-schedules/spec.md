# Trigger Schedules

## Purpose

Define the observable contract for native workflow schedule triggers (`trigger-schedule`): visual and cron schedule configuration rules, publication-time schedule plan synchronization, distributed due-schedule polling, and scheduled workflow execution with quota and error handling. Shared `AppTrigger` enablement, workflow eligibility rules, and draft schedule debug behavior are owned by [Trigger Workflow Execution](../trigger-workflow-execution/spec.md).

## Requirements

### Requirement: Convert visual and cron configurations into validated schedules

A `trigger-schedule` node SHALL default to `mode: "visual"`, `frequency: "daily"`, `visual_config` at `12:00 AM` (`on_minute: 0`, `weekdays: ["sun"]`, `monthly_days: [1]`), and `timezone: "UTC"`. Visual mode SHALL translate `hourly`, `daily`, `weekly`, and `monthly` into 5-field cron expressions; `cron` mode SHALL accept 5-field or `@` macros. Next runs SHALL be computed in the IANA timezone and normalized to UTC; invalid inputs SHALL raise a configuration error.

#### Scenario: Visual frequencies map to standard cron expressions

- **WHEN** a `visual` schedule node is configured with `hourly` (`on_minute: 15`), `daily` (`time: "2:30 PM"`), `weekly` (`time: "12:00 AM"`, `weekdays: ["fri", "mon"]`), or `monthly` (`time: "9:05 AM"`, `monthly_days: [15, 1, "last"]`)
- **THEN** they produce `15 * * * *`, `30 14 * * *`, `0 0 * * 1,5`, and `5 9 1,15,L * *` respectively

#### Scenario: Invalid schedule configuration is rejected

- **WHEN** a schedule node uses an unsupported `mode` or `frequency`, specifies `cron` mode without `cron_expression`, supplies a 6-field cron string without `@`, uses an invalid time string such as `"13:00 PM"`, or specifies an invalid timezone such as `"Mars/Phobos"`
- **THEN** schedule parsing fails with a configuration error before persisting or executing

### Requirement: Synchronize one schedule plan per published workflow app

Publishing a `WORKFLOW` app SHALL extract the first `trigger-schedule` node (multiple schedule nodes are not supported) and synchronize one `WorkflowSchedulePlan` for `(tenant_id, app_id)` in the publication transaction, computing `next_run_at` from the publication timestamp. Invalid schedule config SHALL fail and roll back publication; removing all schedule nodes SHALL delete the app's existing plan.

#### Scenario: Publishing a workflow with a schedule node creates or updates its schedule plan

- **GIVEN** a `WORKFLOW` app with a valid `trigger-schedule` node
- **WHEN** the workflow is published
- **THEN** a single `WorkflowSchedulePlan` is created or updated with the node's `node_id`, `cron_expression`, `timezone`, and computed UTC `next_run_at`

#### Scenario: Publishing a workflow after removing its schedule node deletes the schedule plan

- **GIVEN** an app that previously had a published `WorkflowSchedulePlan`
- **WHEN** the editor removes the `trigger-schedule` node and publishes the workflow
- **THEN** the app's `WorkflowSchedulePlan` is deleted

### Requirement: Poll due schedules with non-blocking claims and circuit-breaking

The poller (`poll_workflow_schedules`) SHALL claim only `WorkflowSchedulePlan` rows with `next_run_at <= now` whose matching `AppTrigger` (`schedule`) has status `enabled`, using `SKIP LOCKED` batches (default size 100). It SHALL advance `next_run_at` and enqueue `run_schedule_trigger` per plan, rolling back on broker failure. When `WORKFLOW_SCHEDULE_MAX_DISPATCH_PER_TICK` is positive (default `0`, unlimited), polling SHALL stop at that cap.

#### Scenario: Disabled or rate-limited schedules are not claimed

- **GIVEN** a due `WorkflowSchedulePlan` whose `AppTrigger` status is `disabled` or `rate_limited`
- **WHEN** `poll_workflow_schedules` runs
- **THEN** that schedule plan is neither claimed nor advanced, and no execution task is published

#### Scenario: Broker failure rolls back next_run_at advancement

- **GIVEN** a batch of due `enabled` schedules claimed by the poller
- **WHEN** publishing the schedule tasks to the message broker fails
- **THEN** the transaction rolls back so `next_run_at` remains at its prior due timestamp for retry on the next tick

#### Scenario: Per-tick dispatch limit bounds polling

- **GIVEN** 150 due schedules with `batch_size: 100` and `max_dispatch_per_tick: 100`
- **WHEN** `poll_workflow_schedules` runs one tick
- **THEN** it claims and publishes 100 schedules, logs that the dispatch limit was reached, and defers the remaining 50 to the next tick

### Requirement: Execute scheduled workflow runs as workspace owner or admin

`run_schedule_trigger` SHALL resolve the workspace's `owner` (preferring `owner` over `admin`), failing with `ScheduleNotFoundError` or `AccountNotFoundError` if missing. Before dispatching with `{}` inputs, it SHALL reserve `trigger` quota; if exhausted, it SHALL mark workspace `enabled` triggers `rate_limited` and exit cleanly. Dispatch failure SHALL refund quota and raise `ScheduleExecutionError` without automatic retry.

#### Scenario: Quota exhaustion skips schedule execution and marks workspace rate-limited

- **GIVEN** a scheduled execution for a workspace with exhausted `trigger` quota
- **WHEN** `run_schedule_trigger` executes
- **THEN** all `enabled` `AppTrigger` records in that workspace are marked `rate_limited`, no workflow run is queued, and the task exits without error

#### Scenario: Dispatch failure refunds quota and raises ScheduleExecutionError

- **GIVEN** a valid `WorkflowSchedulePlan` and available `trigger` quota
- **WHEN** asynchronous workflow dispatch fails
- **THEN** the reserved `trigger` quota charge is refunded and `ScheduleExecutionError` is raised without retrying the task
