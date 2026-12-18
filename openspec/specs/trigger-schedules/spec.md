# Trigger Schedules

## Purpose

Define the observable contract for native workflow schedule triggers: visual and cron schedule configuration rules, publication-time schedule plan synchronization, distributed due-schedule polling, and scheduled workflow execution with quota and error handling. Shared trigger enablement, workflow eligibility rules, and draft schedule debug behavior are owned by [Trigger Workflow Execution](../trigger-workflow-execution/spec.md).

## Requirements

### Requirement: Convert visual and cron configurations into validated schedules

A schedule trigger node SHALL default to visual mode, daily frequency at `12:00 AM` (`on_minute: 0`, `weekdays: ["sun"]`, `monthly_days: [1]`), and `UTC` timezone. Visual mode SHALL translate `hourly`, `daily`, `weekly`, and `monthly` settings into 5-field cron expressions; cron mode SHALL accept 5-field expressions or `@` macros. Next run times SHALL be computed in the IANA timezone and normalized to UTC; invalid inputs SHALL fail before persisting or executing.

#### Scenario: Visual frequencies map to standard cron expressions

- **WHEN** a visual schedule node is configured with `hourly` (`on_minute: 15`), `daily` (`time: "2:30 PM"`), `weekly` (`time: "12:00 AM"`, `weekdays: ["fri", "mon"]`), or `monthly` (`time: "9:05 AM"`, `monthly_days: [15, 1, "last"]`)
- **THEN** they produce `15 * * * *`, `30 14 * * *`, `0 0 * * 1,5`, and `5 9 1,15,L * *` respectively

#### Scenario: Invalid schedule configuration fails before persisting or executing

- **WHEN** a schedule node uses an unsupported mode or frequency, specifies cron mode without a cron expression, supplies a 6-field cron string without `@`, uses an invalid 12-hour time such as `"13:00 PM"`, or specifies an invalid timezone such as `"Mars/Phobos"`
- **THEN** schedule evaluation fails before persisting a schedule plan or executing a schedule run

### Requirement: Synchronize one schedule plan per published workflow app

Publishing a workflow app SHALL extract the first schedule trigger node in the published graph (multiple schedule nodes in one workflow are not supported) and synchronize one active schedule plan for that app in the publication transaction, computing its initial next run time from publication time. Invalid schedule configuration SHALL fail and roll back publication; removing all schedule nodes SHALL delete the app's existing schedule plan.

#### Scenario: Publishing a workflow with a schedule node creates or updates its schedule plan

- **GIVEN** a workflow app with a valid schedule trigger node
- **WHEN** the workflow is published
- **THEN** a single schedule plan is created or updated with the node's cron expression, timezone, and computed UTC next run time

#### Scenario: Publishing a workflow after removing its schedule node deletes the schedule plan

- **GIVEN** an app that previously had a published schedule plan
- **WHEN** the editor removes the schedule trigger node and publishes the workflow
- **THEN** the app's schedule plan is deleted

### Requirement: Poll due schedules with non-blocking claims and circuit-breaking

The poller SHALL use non-blocking claims for due plans with `enabled` triggers, preventing duplicate claims. It SHALL advance each claimed plan but queue a run only if the app is available. Queueing or commit failure rolls back advancement; a post-enqueue commit failure can cause redelivery. A positive dispatch cap SHALL stop polling at the first batch boundary at or above the cap.

#### Scenario: Disabled or rate-limited schedules are not claimed

- **GIVEN** a due schedule plan whose published trigger status is `disabled` or `rate_limited`
- **WHEN** the schedule poller runs
- **THEN** that schedule plan is neither claimed nor advanced, and no execution is queued

#### Scenario: Queueing failure or post-enqueue commit failure rolls back next run advancement

- **GIVEN** a batch of due enabled schedules claimed by the poller
- **WHEN** publishing the execution tasks fails
- **THEN** the batch rolls back so each plan's next run time remains due for the next polling tick
- **AND** if publishing succeeds but committing the next run advancement subsequently fails, the advancement rolls back and the next polling tick can enqueue those schedules again

#### Scenario: Per-tick dispatch limit bounds polling

- **GIVEN** 150 due schedules, a polling batch size of 100, and a per-tick dispatch cap of 50
- **WHEN** the schedule poller runs one tick
- **THEN** it stops after dispatching the 100-schedule batch (the first batch boundary at or after the cap) and defers the remaining 50 to the next tick

### Requirement: Keep enabled schedules advancing during quota disablement

When a due schedule is polled while its app is quota-disabled, the poller SHALL advance it to the next scheduled time without queueing work or consuming quota. Restoration SHALL preserve the schedule and trigger switch. A poll that finds an available app SHALL handle delays normally.

#### Scenario: Restoration skips missed occurrences without changing the schedule

- **GIVEN** a daily 09:00 schedule whose app is disabled by quota at 08:00 and restored at 11:00 in the configured timezone
- **WHEN** the schedule is polled during disablement and again at 11:00
- **THEN** neither poll queues work or consumes quota, and restoration preserves the cron expression, timezone and trigger switch
- **AND** if the trigger is enabled, the next day's 09:00 occurrence queues one run; a manually disabled trigger stays disabled

#### Scenario: A delayed poll still runs an eligible occurrence

- **GIVEN** an enabled schedule whose app stayed available
- **WHEN** the next poll is late
- **THEN** one run is queued despite the delay

### Requirement: Execute scheduled workflow runs as workspace owner or admin

Scheduled execution SHALL skip unavailable apps and disabled or rate-limited triggers before reserving quota. It SHALL resolve the workspace owner or an admin fallback, failing on a missing plan or actor. It SHALL reserve trigger quota before dispatch with empty inputs. Exhaustion rate-limits enabled workspace triggers and skips dispatch without error. Dispatch failure refunds quota and fails without automatic retry.

#### Scenario: Quota exhaustion skips schedule execution and marks workspace rate-limited

- **GIVEN** a scheduled execution for a workspace with exhausted trigger quota
- **WHEN** the schedule execution task runs
- **THEN** all enabled triggers in that workspace are marked rate-limited, no workflow run is queued, and the task completes without error

#### Scenario: Dispatch failure refunds quota and raises execution failure

- **GIVEN** a valid schedule plan and available trigger quota
- **WHEN** asynchronous workflow dispatch fails
- **THEN** the reserved trigger quota charge is refunded and the schedule execution fails without automatic task retry
