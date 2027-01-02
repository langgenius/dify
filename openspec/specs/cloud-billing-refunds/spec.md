# Cloud Refunds and Billing History

## Purpose

Define how a Cloud support operator investigates a charge, checks the refundable balance, and executes a refund for the correct workspace. Changes to paid benefits follow the [subscription lifecycle](../cloud-billing-subscriptions/spec.md).

## Requirements

### Requirement: Check the customer and preview the refund

A Cloud refund SHALL target an invoice and charge belonging to the workspace's billing customer. The preview SHALL show the currency, amount charged, prior refunds, remaining refundable balance and suggested refund. A preview SHALL NOT move funds.

#### Scenario: A charge and its invoice must both belong to the workspace

- **GIVEN** an operator is reviewing an invoice for a workspace
- **WHEN** either the invoice customer or the underlying charge customer differs from the workspace's customer
- **THEN** the refund target is rejected and no refund is created

#### Scenario: The current subscription uses a cancellation preview

- **GIVEN** the invoice belongs to the current subscription and part of the charge has already been refunded
- **WHEN** the cancellation preview shows a credit greater than the remaining refundable balance
- **THEN** the suggested refund is capped at the remaining balance and the operator sees the preview line items

#### Scenario: An earlier subscription can still have a refundable invoice

- **GIVEN** the customer has a new subscription and an older charge with a positive refundable balance
- **WHEN** the operator previews the invoice for the older subscription
- **THEN** the suggested amount is the full remaining balance on that charge without a cancellation preview for the new subscription

### Requirement: Respect the case and remaining balance at execution

Cloud SHALL require an open refund case and recheck the target and available amount before executing. A full refund SHALL return the remaining balance. A partial refund SHALL be positive and no larger than that balance. Retries of the same refund for the same case, invoice, mode and amount SHALL identify one financial operation.

#### Scenario: A closed or unrelated case cannot issue a refund

- **GIVEN** a support case has been closed or canceled, or concerns an action other than a refund
- **WHEN** an operator attempts to execute a refund
- **THEN** the request is refused before any money moves

#### Scenario: A full refund accounts for intervening refunds

- **GIVEN** the charge was partly refunded after the operator opened the preview
- **WHEN** the operator confirms a full refund from an eligible case
- **THEN** only the remaining refundable amount is requested and a successful refund closes the case

#### Scenario: Partial refunds must fit the current balance

- **GIVEN** a charge has a positive remaining balance
- **WHEN** the operator requests a partial refund equal to that balance, or tries zero, a negative amount or more than the balance
- **THEN** the equal amount is allowed and each invalid amount is rejected without a refund

#### Scenario: A depleted charge cannot be refunded again

- **GIVEN** earlier refunds have returned the entire charge
- **WHEN** an operator requests another full refund
- **THEN** the charge is reported as no longer refundable

#### Scenario: An uncertain payment result can be retried

- **GIVEN** the payment provider failed to confirm a refund and the case records a failed attempt
- **WHEN** an operator retries the same case, invoice, mode and amount while it is still eligible
- **THEN** the request retains the original refund identity so the retry cannot create a duplicate payout

### Requirement: Reconstruct the billing periods used for refund review

Cloud SHALL attribute historical usage to fulfilled periods and completed credit resets. The report SHALL preserve earlier allowances after a plan change, separate trial and paid consumption, and account for the effective cutoff of a refund.

#### Scenario: A prorated upgrade stays in the original billing cycle

- **GIVEN** a monthly subscriber upgrades partway through the month and the upgrade payment is subsequently refunded
- **WHEN** an operator reviews that period
- **THEN** the upgrade belongs to the original cycle and the effective refund cutoff is preserved

#### Scenario: Only completed annual credit resets split a period

- **GIVEN** an annual subscription has one completed monthly reset and another recorded as skipped
- **WHEN** the operator inspects the annual usage history
- **THEN** the completed reset starts a new usage period and the skipped reset creates no boundary

#### Scenario: A late renewal leaves grace usage in the previous period

- **GIVEN** renewal is paid after the scheduled start of the next period
- **WHEN** usage incurred during the renewal grace period is reviewed
- **THEN** consumption before payment during grace is attributed to the preceding period

#### Scenario: A downgrade does not rewrite historical balances

- **GIVEN** a workspace has used paid and trial credits and has since returned to Sandbox
- **WHEN** the operator inspects the earlier paid period
- **THEN** the historical paid limit is retained and trial usage is reported separately without adding trial capacity to the paid limit
