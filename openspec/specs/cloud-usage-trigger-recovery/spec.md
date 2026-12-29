# Cloud Trigger Recovery After Payment

## Purpose

Define how a Cloud invoice payment restores triggers paused by quota exhaustion. [Schedules](../trigger-schedules/spec.md) and [Webhooks](../trigger-webhooks/spec.md) define admission when a trigger subsequently fires.

## Requirements

### Requirement: Restore only triggers currently limited by quota

When Cloud processes a successful invoice payment, it SHALL enable triggers currently marked as rate-limited for the paying workspace. This action SHALL leave manually disabled and already enabled triggers unchanged and SHALL NOT itself dispatch a workflow or recalculate a schedule.

#### Scenario: Payment restores only the paying workspace's limited triggers

- **GIVEN** one workspace has a rate-limited trigger, a manually disabled trigger and an enabled trigger, and another workspace has a rate-limited trigger
- **WHEN** the first workspace's successful payment is processed
- **THEN** only its rate-limited trigger changes to enabled and no workflow is launched by the payment

#### Scenario: A failed restoration can be retried

- **GIVEN** the attempt to restore a workspace's rate-limited triggers fails
- **WHEN** the same payment is delivered again and restoration succeeds
- **THEN** the original failure is reported and triggers still marked as rate-limited become enabled on the retry

#### Scenario: Redelivery respects a later manual pause

- **GIVEN** a payment has already enabled a trigger and a member subsequently disables it
- **WHEN** the successful payment is delivered again
- **THEN** the manually disabled trigger remains disabled and no extra run is queued

#### Scenario: Recovery does not move the next scheduled run

- **GIVEN** a published schedule was rate-limited while its next run became due
- **WHEN** payment restores the trigger before the next schedule check
- **THEN** the stored time remains due until the ordinary schedule check claims the enabled schedule, advances it and queues a run
