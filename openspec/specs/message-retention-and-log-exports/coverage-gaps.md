# Message retention and log exports coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                                            | Status   | Note                                                                                                    |
| ------------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------- |
| Include the start and exclude the cutoff on self-hosted deployments | untested | Check both timestamp boundaries without any Cloud plan information.                                     |
| Respect the entire downgrade grace period                           | untested | Check the exact expiry boundary and repeat just beyond it with the same old messages.                   |
| Keep protected or unclassified Cloud messages                       | untested | Verify that missing plan data leaves that workspace intact while a known eligible workspace is cleaned. |
| Recover only eligible results                                       | untested | Check both account and workspace isolation and reject a mismatched scope.                               |
| Dismiss a result while retaining its file                           | untested | Check dismissal and subsequent access to the same completed CSV.                                        |
| Recheck entitlement before acting on a result                       | untested | Test both role loss and a Cloud downgrade against every result action.                                  |
| EE - Remove inaccessible targets from results                       | untested | Revoke one target grant and check list, link issuance, dismissal and retry.                             |
| Retry the same failure from two tabs                                | untested | Compare attempt identities, filters and status for simultaneous retries and an unrelated requester.     |
| Distinguish link expiry from file expiry                            | untested | Check the shorter link lifetime, a changed target and the ready export's own expiry.                    |
| Check plan and role for conversation export                         | untested | Compare preview and creation decisions for the three role and plan combinations.                        |
| EE - A log permission alone cannot export conversations             | untested | Grant log access without elevating the workspace role and verify export refusal.                        |
| Export the entire matching conversation                             | untested | Compare counts and message identifiers for a match in the middle of a conversation.                     |
| Preserve typed completion inputs and older prompts                  | untested | Read the two exported input values and compare row count with the preview.                              |
| Resume a partially written Chatflow export                          | untested | Compare message IDs after a failed conversation read and a failed message read.                         |
