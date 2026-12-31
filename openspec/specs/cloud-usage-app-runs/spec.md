# Cloud App Run Limits

## Purpose

Define monthly App Runs and rolling requests per minute (RPM) for Cloud invocations subject to workspace limits. The resource owner's workspace shares both allowances across covered apps, credentials and channels.

## Requirements

### Requirement: Count app invocations at admission

Where monthly App Runs enforcement applies, Cloud SHALL charge one run before forwarding an eligible invocation. An explicit refusal SHALL prevent forwarding. An unavailable or unusable monthly quota decision SHALL allow the request past this check. App Runs SHALL be separate from API call and trigger event quotas.

#### Scenario: Apps and channels draw from the same allowance

- **GIVEN** two apps belong to one workspace with one monthly run remaining
- **WHEN** one admitted Web App invocation uses the last run and a Service API invocation targets the other app
- **THEN** the second invocation is rejected for the workspace's monthly limit before reaching the app

#### Scenario: MCP discovery leaves the allowance intact

- **GIVEN** an app is exposed through its Cloud MCP server
- **WHEN** a client initializes, lists tools and makes one permitted tool call
- **THEN** only the tool call consumes an App Run

#### Scenario: A run stays charged after forwarding

- **GIVEN** the workspace has available monthly runs
- **WHEN** a forwarded invocation is canceled, its response stream fails or the app returns an error
- **THEN** the admitted run remains counted once

#### Scenario: A missing quota decision differs from an exhausted allowance

- **GIVEN** the monthly check cannot obtain a usable billing response
- **WHEN** an otherwise eligible invocation arrives
- **THEN** the monthly check allows forwarding, while a subsequent confirmed exhaustion blocks a new invocation

### Requirement: Apply plan changes to monthly usage

Cloud SHALL track usage even for unlimited App Runs. A plan upgrade SHALL preserve usage. An ordinary downgrade to Sandbox SHALL begin with zero used runs once per downgrade. A new UTC calendar month SHALL reset usage without changing the assigned allowance.

#### Scenario: An upgrade carries consumption forward

- **GIVEN** a workspace has already consumed App Runs this month
- **WHEN** the workspace upgrades to a plan with unlimited runs and uses another run
- **THEN** the previous usage is retained and the new run increases the count without imposing a finite cap

#### Scenario: Repeating a downgrade cannot erase new usage

- **GIVEN** a paid workspace returns to Sandbox and consumes a run after its counter resets
- **WHEN** the same downgrade is applied again
- **THEN** the post-downgrade run remains counted and any intervening allowance adjustment is retained

#### Scenario: A new calendar month restores monthly capacity

- **GIVEN** a workspace has a finite monthly allowance and some usage
- **WHEN** the monthly reset takes effect at the beginning of a new UTC month
- **THEN** usage starts again at zero and the plan and assigned allowance are unchanged

### Requirement: Apply a rolling workspace limit before monthly usage

When RPM enforcement is active, Cloud SHALL apply a shared rolling 60-second limit before monthly App Runs. A zero limit SHALL block covered invocations and a negative limit SHALL be unlimited. Changing plans or limits SHALL NOT reset recent activity.

#### Scenario: A different app cannot bypass the rolling window

- **GIVEN** an invocation on one app has used the last available slot for the workspace
- **WHEN** another app receives a request before a slot expires
- **THEN** the request is refused without consuming a monthly run or extending the window, and a slot becomes available as earlier activity ages out

#### Scenario: A lower limit respects recent activity

- **GIVEN** recent calls already reach a newly assigned lower RPM limit
- **WHEN** the new limit takes effect while those calls are still within the window
- **THEN** further calls are limited until enough earlier activity leaves the window

#### Scenario: Zero and unlimited RPM have opposite outcomes

- **GIVEN** the same monthly quota is available to workspaces with zero and negative RPM limits
- **WHEN** each receives an otherwise eligible app invocation
- **THEN** the zero limit blocks execution and the negative limit permits the monthly check to proceed

#### Scenario: A failed RPM lookup leaves monthly limits in force

- **GIVEN** the workspace has exhausted monthly runs
- **WHEN** the rolling limit cannot be obtained for a new invocation
- **THEN** the monthly allowance still blocks that invocation

#### Scenario: Later failures do not return a rolling slot

- **GIVEN** a request has passed the rolling limit
- **WHEN** the monthly quota refuses the invocation or the forwarded app fails
- **THEN** the admitted request still counts in the rolling window

### Requirement: Notify the owner of sustained limiting

With owner notifications enabled, Cloud SHALL suppress repeated notices for enforced refusals at a positive RPM limit across apps in the same workspace. Notification failure SHALL NOT change the admission decision.

#### Scenario: Several apps generate one owner alert

- **GIVEN** the workspace has a positive enforced limit and owner alerts are enabled
- **WHEN** two apps encounter limit refusals within the same notification suppression period
- **THEN** the owner is notified once for that workspace and both requests remain refused

#### Scenario: A failed alert cannot authorize a request

- **GIVEN** an invocation exceeds the enforced positive limit
- **WHEN** delivery of the limit alert fails
- **THEN** the invocation remains refused and no monthly run is consumed
