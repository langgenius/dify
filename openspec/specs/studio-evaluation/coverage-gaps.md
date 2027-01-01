# Studio evaluation runs coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                            | Status   | Note                                                                                                    |
| --------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------- |
| Keep the admitted version throughout the run        | untested | Compare target versions across publication for a Workflow, a snippet and an Agent.                      |
| Reject an ineligible workflow before creating a run | untested | Check the run list and target activity for each failure including a snippet with declared input fields. |
| Reject unavailable evaluation access                | untested | Check disabled, Community and Sandbox admission independently.                                          |
| Resume completed and unfinished rows correctly      | untested | Compare saved checkpoints, published configuration and evaluation settings before and after retry.      |
| EE - Revoke custom evaluator access before retry    | untested | Revoke only evaluator access and inspect run state and dispatch.                                        |
| Reject a second retry of an active run              | untested | Check the active attempt count when retry requests overlap.                                             |
| Stop work appropriate to the target                 | untested | Inspect stop requests by target type and the resulting run status.                                      |
| Cancel before work starts                           | untested | Check queued work after cancellation and try to cancel the terminal run again.                          |
