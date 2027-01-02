# Cloud Billing and Checkout

## Purpose

Define who can inspect a Cloud workspace's billing, where a purchase or subscription change takes the member, and how the console reflects the result.

## Requirements

### Requirement: Authorize billing actions independently

Cloud SHALL distinguish viewing billing, requesting a plan change and managing an existing billing account. Each action SHALL use the current workspace's role or, when RBAC is enabled, its corresponding permission. An unauthorized link request SHALL fail before a billing session is created.

#### Scenario: Workspace roles control billing without RBAC

- **GIVEN** a Cloud workspace with RBAC disabled
- **WHEN** a dataset operator, a regular member and a workspace administrator each visit settings
- **THEN** the dataset operator cannot see billing, the regular member can view billing, and only an owner or administrator can request a plan change or portal link

#### Scenario: Viewing billing grants neither management action

- **GIVEN** a Cloud member has only billing.view under workspace RBAC
- **WHEN** the member opens billing and attempts both management actions directly
- **THEN** billing is visible, both actions are denied and neither request obtains a payment link

#### Scenario: Plan changes and portal access use separate permissions

- **GIVEN** two members can view billing and one also has billing.manage while the other has billing.subscription.manage
- **WHEN** each tries to change the plan and to open the invoice portal
- **THEN** only the first can request a plan change and only the second can open the portal, with the same restrictions enforced outside the page

### Requirement: Choose a checkout or subscription change

Cloud SHALL accept Professional or Team purchases billed monthly or annually. The workspace's current subscriptions, requested price and applicable discounts SHALL determine whether the member starts a purchase, confirms a change or manages billing in the general portal.

#### Scenario: A first purchase starts checkout for the selected plan

- **GIVEN** the workspace has no current subscription
- **WHEN** an authorized member chooses annual Team billing
- **THEN** checkout offers Team at the annual price and the workspace keeps its current entitlements until payment is fulfilled

#### Scenario: A single eligible subscription can be changed in place

- **GIVEN** a workspace has one active or trialing subscription with one recognized monthly Professional item
- **WHEN** the member requests monthly Team or annual Professional at a different price without an applicable discount
- **THEN** the member is asked to confirm an update to the existing item with its quantity preserved

#### Scenario: Unsupported changes open general subscription management

- **GIVEN** the requested price is unchanged, there are several subscriptions or items, payment is past due, or the change is from Team to Professional
- **WHEN** the member asks for a payment link
- **THEN** the general customer portal opens without starting another purchase or proposing a direct update

#### Scenario: An applicable discount prevents an annual switch

- **GIVEN** an otherwise eligible subscriber has a current subscription or customer discount covering the annual target product
- **WHEN** the member changes from monthly to annual billing
- **THEN** the change is rejected with an active-discount explanation and no confirmation link is issued

#### Scenario: An expired or unrelated discount permits the switch

- **GIVEN** the only discount has expired or applies exclusively to other products
- **WHEN** a subscriber with a single eligible item requests annual billing
- **THEN** the subscriber receives the change confirmation for the requested annual price

### Requirement: Enter the workspace billing portal

The invoice action SHALL open a customer portal for the current Cloud workspace. Cloud SHALL reuse its billing customer or create one if absent. A missing destination SHALL leave the member able to retry.

#### Scenario: Invoice access reuses a workspace customer

- **GIVEN** a workspace has no billing customer and two members have portal permission
- **WHEN** the members request invoice access in succession
- **THEN** the first request creates the workspace customer and both links open that customer's portal

#### Scenario: An empty portal response is recoverable

- **GIVEN** a subscriber is on the pricing screen
- **WHEN** the portal request returns no usable destination
- **THEN** the console stays on the screen, reports the failure and allows a fresh attempt

### Requirement: Refresh entitlements after checkout

The Cloud console SHALL report a checkout result once and clear the return indication. On success it SHALL refresh both feature access and the current workspace summary independently, ending the temporary refresh for each when it reports a paid plan or after 30 seconds.

#### Scenario: A cancelled purchase leaves the plan unchanged

- **GIVEN** a member exits checkout without completing payment
- **WHEN** the console receives the cancellation and renders again
- **THEN** the member sees a single cancellation notice and no post-payment plan refresh begins

#### Scenario: The plan badge and features can update separately

- **GIVEN** a Sandbox workspace returns from a successful checkout
- **WHEN** one of the two plan views reports the paid plan while the other still shows Sandbox or fails to load
- **THEN** the member sees one success notice and the console keeps refreshing the unresolved view independently within the refresh period

#### Scenario: Late fulfillment is visible after refocusing

- **GIVEN** the console has reported payment success but the workspace still shows Sandbox
- **WHEN** 30 seconds pass and payment is fulfilled after polling stops
- **THEN** the console stops its temporary polling and can pick up the paid plan on a subsequent window focus
