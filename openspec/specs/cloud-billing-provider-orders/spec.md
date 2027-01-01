# Cloud Model Provider Orders

## Purpose

Describe the legacy standalone provider purchase available on Cloud. This purchase is separate from changing the workspace plan or selecting a route in [Model Providers](../model-providers/spec.md).

## Requirements

### Requirement: Authorize a standalone provider purchase

For the legacy checkout, Cloud SHALL require an owner or administrator when RBAC is off, or billing.manage when RBAC is on. Only Anthropic SHALL be accepted. Creating a checkout link SHALL leave a pending order for the current workspace and buyer.

#### Scenario: Only an authorized buyer can start provider checkout

- **GIVEN** a member lacks billing management authority under the workspace's current permission rules
- **WHEN** the member requests a provider checkout
- **THEN** access is denied without creating a payment link or order

#### Scenario: The supported purchase starts in a pending state

- **GIVEN** an authorized member is in a Cloud workspace with standalone checkout available
- **WHEN** the member requests Anthropic checkout
- **THEN** the member receives a payment link and the order for that buyer and workspace awaits payment

#### Scenario: Other providers cannot use the legacy checkout

- **GIVEN** a member may manage billing
- **WHEN** the member requests a payment link for a different provider
- **THEN** the unsupported provider is rejected and no order is opened

### Requirement: Record a completed checkout once

When Cloud receives completion of a pending provider checkout it SHALL mark the order paid and record the transaction, currency, subtotal and payment time. Completion SHALL NOT create a missing order or revise one that is no longer pending.

#### Scenario: A matching completion settles the order

- **GIVEN** an order awaits payment
- **WHEN** its checkout completes successfully
- **THEN** the order becomes paid with the matching transaction, currency, subtotal and payment time

#### Scenario: An unmatched or repeated completion has no effect

- **GIVEN** a checkout has no matching order, or its order is already paid
- **WHEN** Cloud receives a completion, including a redelivery of a previously applied event
- **THEN** no new order appears and any recorded transaction and paid amount remain unchanged
