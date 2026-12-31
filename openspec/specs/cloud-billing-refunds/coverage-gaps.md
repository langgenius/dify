# Coverage gaps for Cloud Refunds and Billing History

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                                    | Status   | Note                                                                                             |
| ----------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------ |
| A charge and its invoice must both belong to the workspace  | untested | Exercise mismatched ownership separately for the invoice and charge.                             |
| The current subscription uses a cancellation preview        | untested | Check the cap and line items without executing a refund.                                         |
| An earlier subscription can still have a refundable invoice | untested | Select a previous subscription of the same customer and compare the suggestion with its balance. |
| A closed or unrelated case cannot issue a refund            | untested | Try closed, canceled and unrelated cases with a valid payment.                                   |
| A full refund accounts for intervening refunds              | untested | Change the balance between preview and confirmation.                                             |
| Partial refunds must fit the current balance                | untested | Check equality and both invalid boundaries.                                                      |
| A depleted charge cannot be refunded again                  | untested | Check that a previously valid preview cannot authorize another refund.                           |
| An uncertain payment result can be retried                  | untested | Simulate a lost payment confirmation and compare the two refund requests.                        |
| A prorated upgrade stays in the original billing cycle      | untested | Inspect period boundaries and the upgrade charge together.                                       |
| Only completed annual credit resets split a period          | untested | Compare a completed reset with a skipped or unfinished reset.                                    |
| A late renewal leaves grace usage in the previous period    | untested | Place consumption on both sides of the late payment.                                             |
| A downgrade does not rewrite historical balances            | untested | Compare historical limits and both usage pools before and after downgrade.                       |
