# Cloud Subscription Lifecycle

## Purpose

Define how a Cloud workspace gains and loses subscription benefits, which payment takes precedence when updates arrive out of order, and who receives expiry notices.

## Requirements

### Requirement: Apply a paid invoice once

Cloud SHALL grant the purchased benefits for the service period of a qualifying paid invoice exactly once. A payment record and the resulting entitlement change SHALL remain distinct so that later delivery of an earlier payment cannot replace newer benefits.

#### Scenario: A repeated invoice preserves intervening usage

- **GIVEN** a workspace has received a renewal allowance and spent part of it
- **WHEN** the same paid invoice arrives again under a different event identifier
- **THEN** the current period and the reduced balance stay unchanged

#### Scenario: A prorated upgrade preserves usage

- **GIVEN** a monthly subscriber has already used part of the current allowance
- **WHEN** a paid upgrade invoice includes the prorated period for the new plan
- **THEN** the upgraded allowance applies for the paid service period and existing usage carries over

#### Scenario: An older invoice cannot restore an earlier plan

- **GIVEN** a newer payment has already established the workspace's current plan
- **WHEN** a superseded invoice arrives late
- **THEN** the payment is recorded without granting an earlier allowance or replacing current benefits

#### Scenario: Delivery can resume after payment processing

- **GIVEN** a paid invoice has granted benefits but its payment notification to other Cloud features failed
- **WHEN** the payment is delivered again
- **THEN** the outstanding notification is retried with the original payment details without repeating the grant

### Requirement: Order subscription changes independently of payments

Cloud SHALL ignore older subscription status updates when applying entitlements. Distinct events created in the same second SHALL remain eligible for processing. A newer status alone SHALL NOT count as fulfillment of an invoice.

#### Scenario: A delayed status cannot undo a newer change

- **GIVEN** an up-to-date subscription status has already been applied
- **WHEN** a status for the same subscription created earlier arrives
- **THEN** Cloud retains the newer status and does not repeat changes to workspace benefits

#### Scenario: Distinct changes within a second remain eligible

- **GIVEN** the first status update has been processed
- **WHEN** a distinct valid update for that subscription arrives with the same creation second
- **THEN** the second update is evaluated even though its timestamp matches the first

#### Scenario: An active status leaves a pending payment eligible for fulfillment

- **GIVEN** a qualifying invoice has been paid but its workspace benefits have not yet been applied
- **WHEN** a newer status update arrives before the payment is processed
- **THEN** the invoice remains eligible for its outstanding grant

### Requirement: Separate credit expiry from plan validity

Scheduled cancellation SHALL preserve benefits for the purchased period. While awaiting renewal, paid credits SHALL be subject to their own grace period. Plan reconciliation SHALL use subscription status, and a canceled or unpaid subscription SHALL lose paid benefits.

#### Scenario: Scheduled cancellation adds no credit grace

- **GIVEN** a paid annual subscription is scheduled to end at the period boundary
- **WHEN** a monthly grant is due before that boundary and credit expiry is checked at the boundary
- **THEN** the in-period grant remains eligible and paid credits expire at synchronization without extra renewal grace

#### Scenario: Renewal grace affects credits independently

- **GIVEN** a subscription is awaiting renewal with a positive credit grace period and no scheduled cancellation
- **WHEN** credit expiry is checked before grace ends and again once grace has elapsed without renewal
- **THEN** the first check preserves paid credits and the second withdraws them without changing the plan's other allowances

#### Scenario: Elapsed reconciliation time alone cannot cancel a plan

- **GIVEN** a renewal remains unresolved after the plan reconciliation period
- **WHEN** the subscription is confirmed to be active
- **THEN** the workspace keeps its plan benefits even if its paid credits have already expired

#### Scenario: A terminal subscription restores the free plan

- **GIVEN** a paid workspace has already used some trial credits
- **WHEN** a confirmed canceled or unpaid status takes effect
- **THEN** the effective plan becomes Sandbox, paid benefits end and the prior trial usage is retained

### Requirement: Apply refunds to the matching paid period

A confirmed full or partial refund of the currently fulfilled subscription invoice SHALL withdraw paid benefits. Refunds of older subscriptions, superseded invoices or one-time purchases SHALL leave the current subscription intact. A retry SHALL recheck which invoice currently supplies the benefits.

#### Scenario: A partial refund of the current invoice ends paid benefits

- **GIVEN** the current invoice established the workspace's active paid benefits
- **WHEN** a refund for part or all of that payment is confirmed
- **THEN** the matching subscription is canceled and paid credits and non-credit benefits revert to the free plan rules

#### Scenario: Refunds outside the current period preserve benefits

- **GIVEN** the current paid period is covered by a newer invoice
- **WHEN** a previous invoice, an older subscription payment or a separate one-time purchase is refunded
- **THEN** the current subscription and its allowances remain in effect

#### Scenario: A new payment takes precedence over a refund retry

- **GIVEN** withdrawal of benefits for a refunded invoice could not finish
- **WHEN** a newer invoice is fulfilled before the refund is retried
- **THEN** the retry preserves the benefits granted by the newer invoice

### Requirement: Address expiration reminders to the workspace owner

Cloud SHALL select subscriptions by their recorded UTC expiry day, seven days before expiry, on the expiry day and fourteen days afterward. An owner notice SHALL require a known owner and confirmation that the billing provider records a cancellation. Each run SHALL reassess eligibility.

#### Scenario: Each reminder uses its own UTC day

- **GIVEN** a workspace has an owner and a subscription with a recorded cancellation
- **WHEN** the reminder date is seven days before expiry, the expiry date itself or fourteen days later in UTC
- **THEN** the owner is sent the corresponding advance, same-day or overdue notice with the workspace name and expiry date

#### Scenario: Renewal prevents an obsolete reminder

- **GIVEN** the prior expiry date would qualify for a notice
- **WHEN** a renewal has moved the expiry outside that window or cancellation is no longer recorded even though fulfillment is delayed
- **THEN** no notice for the old cancellation is sent

#### Scenario: An unverified cancellation does not generate a notice

- **GIVEN** one candidate has no owner or subscription reference and another has a status lookup that keeps failing
- **WHEN** the reminders are evaluated alongside an eligible cancellation
- **THEN** the unverified candidates receive no notice, the lookup failure is reported and the eligible owner can still be notified

#### Scenario: An immediate rerun suppresses the same notice

- **GIVEN** an owner has already been sent a reminder for a workspace and expiry date
- **WHEN** the same reminder is rerun within its duplicate suppression period
- **THEN** the owner receives no duplicate, and a different reminder stage remains eligible on its own date

### Requirement: Notify operations separately when cleanup exceptions expire

Seven UTC calendar days before a cleanup exception expires, Cloud SHALL include the workspace in a consolidated notice to the designated operations recipient. This notice SHALL be independent of customer cancellation reminders.

#### Scenario: Cleanup exceptions are grouped by expiry day

- **GIVEN** two workspace cleanup exceptions expire seven UTC days from today and another expires the following day
- **WHEN** the exception reminder runs and is immediately repeated
- **THEN** the operations recipient receives one summary naming the first two workspaces, with no customer notice generated by this process

#### Scenario: An empty exception window produces no reminder

- **GIVEN** the nearest exception expires at the start of the eighth UTC day from today
- **WHEN** today's exception reminder runs
- **THEN** there is no summary to send
