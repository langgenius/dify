# Cloud Usage and Balances

## Purpose

Define how Cloud reserves and settles workspace usage and how members interpret the resulting balances. [Model Load Balancing](../model-load-balancing/spec.md) defines when a hosted model invocation commits its charge.

## Requirements

### Requirement: Settle a reservation once

Cloud SHALL reserve available units for a request within its workspace, feature and quota pool. A repeated reservation for the same request SHALL NOT take a second hold. Successful settlement SHALL charge the actual amount and release unused units. Releasing an unsettled hold SHALL restore its entire amount.

#### Scenario: A reservation retry leaves one hold

- **GIVEN** a request has successfully reserved units from a workspace quota pool
- **WHEN** the caller repeats the reservation for the same request before settlement
- **THEN** the original hold remains and available units do not fall again

#### Scenario: A hold must fit the unreserved balance

- **GIVEN** existing reservations leave fewer available units than a new request needs
- **WHEN** the new request attempts to reserve the full amount
- **THEN** the reservation is denied without changing prior holds or the available balance

#### Scenario: Settling below the estimate returns the difference

- **GIVEN** a request reserved more units than it consumed
- **WHEN** the actual amount is committed and the same settlement is repeated
- **THEN** the difference becomes available again, no hold remains and usage rises only once by the actual charge

#### Scenario: Releasing an unused reservation is repeatable

- **GIVEN** a request with an outstanding reservation ends without a charge
- **WHEN** the caller releases the reservation twice
- **THEN** the original available balance is restored once and consumption does not increase

### Requirement: Preserve accounting across an allowance reset

A Cloud allowance reset SHALL preserve live reservations for settlement. A late record of usage already incurred in an earlier period SHALL contribute to history without increasing the new period's consumption.

#### Scenario: Open reservations survive renewal

- **GIVEN** two reservations remain unsettled at a period reset
- **WHEN** one is committed after the reset and the other is released
- **THEN** both can be settled and neither leaves an outstanding hold or a duplicate charge

#### Scenario: Late historical usage stays in its own period

- **GIVEN** usage for a completed period has not yet appeared in history and a new allowance has begun
- **WHEN** the earlier period's usage record arrives
- **THEN** the earlier consumption appears in history and current usage and availability are unchanged

### Requirement: Display the balance of the applicable credit pool

Cloud SHALL report trial credits for Sandbox and paid credits for Professional and Team. Unused trial credits SHALL NOT extend an exhausted paid balance. When balance information is unavailable, Cloud SHALL distinguish an unknown amount from zero while preserving known subscription information.

#### Scenario: The selected pool follows the workspace plan

- **GIVEN** a Sandbox workspace has trial credits and a paid workspace also retains unused trial credits
- **WHEN** a member requests the available credits for each workspace
- **THEN** the Sandbox result uses only trial credits and the paid result uses only paid credits, including zero when exhausted

#### Scenario: An unlimited credit pool has no finite remainder

- **GIVEN** the selected credit pool is unlimited
- **WHEN** a member reads the balance after some usage
- **THEN** the pool remains unlimited and the reported remaining amount is -1

#### Scenario: Unavailable credit data preserves confirmed plan facts

- **GIVEN** the current paid plan and its next reset are known
- **WHEN** the balance lookup fails
- **THEN** the plan, pool and known reset date remain available and the remaining amount is unknown

#### Scenario: Unavailable plan data does not select a pool

- **GIVEN** the workspace subscription cannot be read
- **WHEN** the console requests the effective credit balance
- **THEN** the plan, applicable pool and remaining amount are unknown

### Requirement: Interpret limits by resource type

The Cloud billing view SHALL treat nonpositive count limits as unlimited for apps, members, document uploads and annotations. For App Runs and trigger events, a negative limit SHALL mean unlimited and zero SHALL mean no capacity. A finite quota SHALL be reached at equality.

#### Scenario: Zero has distinct meanings for counts and periodic allowances

- **GIVEN** a workspace has an app count limit of zero and a trigger event allowance of zero
- **WHEN** the member inspects billing before consuming any units
- **THEN** the app count is unlimited and the trigger event allowance is already exhausted

#### Scenario: Only a finite periodic allowance can be exhausted

- **GIVEN** App Runs has an unlimited limit of -1 and a positive trigger allowance is fully consumed
- **WHEN** the member views both quotas
- **THEN** App Runs remains unlimited and the trigger allowance is marked as reached
