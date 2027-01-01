# Coverage gaps for Cloud Model Provider Orders

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                             | Status   | Note                                                                           |
| ---------------------------------------------------- | -------- | ------------------------------------------------------------------------------ |
| Only an authorized buyer can start provider checkout | untested | Check denial under role-based and permission-based access.                     |
| The supported purchase starts in a pending state     | untested | Match the returned checkout to its workspace, buyer and initial payment state. |
| Other providers cannot use the legacy checkout       | untested | Check an unsupported provider with valid billing permissions.                  |
| A matching completion settles the order              | untested | Compare checkout details and the recorded payment.                             |
| An unmatched or repeated completion has no effect    | untested | Compare missing orders, repeated events and new events for paid orders.        |
