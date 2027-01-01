# Coverage gaps: enterprise-resource-groups

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                     | Status   | Note                                                                              |
| ------------------------------------------------------------ | -------- | --------------------------------------------------------------------------------- |
| EE - Usage Control follows the deployment feature            | untested | Check both visibility states without a license restriction.                       |
| EE - Failed membership removal preserves the app quota       | untested | Compare membership and quota after failure and after a successful retry.          |
| EE - Compare blocking and tracking at the request limit      | untested | Compare the admission decision and the triggered-limit record under both actions. |
| EE - A completed request frees capacity for another app      | untested | Use two apps to verify group-wide concurrency and release.                        |
| EE - Token exhaustion does not consume request-rate capacity | untested | Observe the token denial and request count for the same attempted call.           |
