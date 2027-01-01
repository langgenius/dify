# Coverage gaps for Cloud Subscription Lifecycle

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                                           | Status   | Note                                                                                          |
| ------------------------------------------------------------------ | -------- | --------------------------------------------------------------------------------------------- |
| A repeated invoice preserves intervening usage                     | untested | Replay the invoice after a debit and compare the remaining balance.                           |
| A prorated upgrade preserves usage                                 | untested | Check the paid period and usage before and after the upgrade.                                 |
| An older invoice cannot restore an earlier plan                    | untested | Compare the payment history with current plan and balance.                                    |
| Delivery can resume after payment processing                       | untested | Cause a notification failure after fulfillment and observe the retry.                         |
| A delayed status cannot undo a newer change                        | untested | Deliver status changes in reverse order and compare entitlements.                             |
| Distinct changes within a second remain eligible                   | untested | Compare a distinct update with redelivery of the first event.                                 |
| An active status leaves a pending payment eligible for fulfillment | untested | Deliver an active status before the paid invoice for the same period.                         |
| Scheduled cancellation adds no credit grace                        | untested | Compare a grant before the boundary with the first expiry check at the boundary.              |
| Renewal grace affects credits independently                        | untested | Compare remaining credits and non-credit benefits across the grace boundary.                  |
| Elapsed reconciliation time alone cannot cancel a plan             | untested | Reconcile an active subscription after its credit expiry.                                     |
| A terminal subscription restores the free plan                     | untested | Check both terminal statuses with a partially used trial pool.                                |
| A partial refund of the current invoice ends paid benefits         | untested | Check partial and full refunds against the same active-plan conditions.                       |
| Refunds outside the current period preserve benefits               | untested | Track the current invoice and allowances through all three refund targets.                    |
| A new payment takes precedence over a refund retry                 | untested | Interrupt refund processing and complete another payment before retrying.                     |
| Each reminder uses its own UTC day                                 | untested | Check each notice at the first instant of its UTC day and its exclusion at the next midnight. |
| Renewal prevents an obsolete reminder                              | untested | Compare a moved expiry with a stale local expiry and no current cancellation.                 |
| An unverified cancellation does not generate a notice              | untested | Check recipients and failure reporting for a mixed run.                                       |
| An immediate rerun suppresses the same notice                      | untested | Repeat the same stage and then advance to a different stage.                                  |
| Cleanup exceptions are grouped by expiry day                       | untested | Verify the selected workspaces, recipient and suppression on an immediate repeat.             |
| An empty exception window produces no reminder                     | untested | Check the exclusive upper bound without other eligible exceptions.                            |
