# Coverage gaps for Cloud Trigger Recovery After Payment

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                                      | Status   | Note                                                                                  |
| ------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------- |
| Payment restores only the paying workspace's limited triggers | untested | Compare the status of each trigger and run counts across both workspaces.             |
| A failed restoration can be retried                           | untested | Force a restore failure and redeliver the same payment.                               |
| Redelivery respects a later manual pause                      | untested | Disable a restored trigger between two deliveries.                                    |
| Recovery does not move the next scheduled run                 | untested | Observe the same due time before and after payment and the later scheduling decision. |
