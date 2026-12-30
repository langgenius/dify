# Coverage gaps for Cloud Billing and Checkout

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                                 | Status   | Note                                                                        |
| -------------------------------------------------------- | -------- | --------------------------------------------------------------------------- |
| Workspace roles control billing without RBAC             | untested | Compare page visibility and both link requests across the built-in roles.   |
| Viewing billing grants neither management action         | untested | Check both the visible actions and denial of direct requests.               |
| Plan changes and portal access use separate permissions  | untested | Exercise both directions of the permission split in the same workspace.     |
| A first purchase starts checkout for the selected plan   | untested | Verify the selected interval and plan before and after opening checkout.    |
| A single eligible subscription can be changed in place   | untested | Check both an upgrade and an interval change without a second subscription. |
| Unsupported changes open general subscription management | untested | Exercise the unchanged, ambiguous, recovery and downgrade cases.            |
| An applicable discount prevents an annual switch         | untested | Check both customer and subscription discounts.                             |
| An expired or unrelated discount permits the switch      | untested | Check product scope independently of expiration.                            |
| Invoice access reuses a workspace customer               | untested | Check customer identity across two different authorized accounts.           |
| An empty portal response is recoverable                  | untested | Verify the error and a successful retry after an empty result.              |
| A cancelled purchase leaves the plan unchanged           | untested | Observe repeat renders and whether either plan refresh starts.              |
| The plan badge and features can update separately        | untested | Delay each view in turn and simulate an initial read failure.               |
| Late fulfillment is visible after refocusing             | untested | Check the timeout and a later focus after fulfillment.                      |
