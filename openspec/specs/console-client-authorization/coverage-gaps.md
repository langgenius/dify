# Coverage gaps: console-client-authorization

These scenarios have no linked test in this repository. The notes identify the missing assertions.

| Scenario                            | Status   | Note                                                                            |
| ----------------------------------- | -------- | ------------------------------------------------------------------------------- |
| Choose resources across workspaces  | untested | Use one selected app and one selected knowledge base with unselected neighbors. |
| A token with no business access     | untested | Check discovery and an attempted resource operation.                            |
| Reject a stale selection atomically | untested | Withdraw candidate access between discovery and save.                           |
| Narrow an existing grant            | untested | Use the original token for both apps after the edit and workspace switch.       |
| Revoke a personal token             | untested | Replay a previously successful read after revocation.                           |
| Choose one of several apps          | untested | Compare implicit and explicit app choices for a mixed token.                    |
| Remove one binding                  | untested | Read both resources after each step using the same secret.                      |
| Wait for a decision                 | untested | Check both responses before taking a browser action.                            |
| Approve with the intended account   | untested | Compare the selected identity with the device result and race two polls.        |
| Deny a device request               | untested | Follow a denial with a second browser decision.                                 |
| The device code expires             | untested | Advance beyond expiry before both actions.                                      |
| Review and authorize a client       | untested | Exercise consent through account lookup and renewal.                            |
| Refuse mismatched exchange details  | untested | Vary each value separately during exchange.                                     |
| Disconnect one agent                | untested | Try access and renewal for both connections.                                    |
