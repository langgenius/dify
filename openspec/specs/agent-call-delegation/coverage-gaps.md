# Agent Call delegation coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                                      | Status   | Note                                                                                                                           |
| ------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------------------------------ |
| Select the published release while a newer draft exists       | untested | Check the exact candidate set and compare the Card with the published and draft descriptions.                                  |
| EE - Use a target without management rights                   | untested | Check permissions for selection, editing and connection creation independently and inspect the returned Card.                  |
| Resolve saved targets outside a filtered page                 | untested | Compare a transient lookup failure with confirmed deletion, disablement, a missing connection and denied access.               |
| Deny a Card after access is lost                              | untested | Check the returned fields and compare the saved target list before and after refused access.                                   |
| Read an older configuration without delegation settings       | untested | Reopen the saved configuration and check both defaults and the independent node task.                                          |
| Keep a target after removing its last mention                 | untested | Compare the prompt and configured identities after addition, each mention and removal.                                         |
| Preserve unresolved references after target removal           | untested | Check that the initial save adds the target once and that removal leaves two unresolved mentions.                              |
| Recover an addition after explicit removal                    | untested | Contrast replay of the confirmed operation with a new addition and a full save based on the obsolete draft.                    |
| Apply a Builder edit after Composer changes                   | untested | Check an ordinary edit against intervening target changes and reject separate attempts to insert, replace or delete a mention. |
| Publish with a valid linked release and invalid draft edits   | untested | Compare the selected inline configuration and the linked publication with their unused revisions and a nested dependency.      |
| Block a direct publication with an unresolved mention         | untested | Verify the same rejection for direct publication of an Agent App and an inline Workflow configuration.                         |
| EE - Report a defect in a source the editor cannot change     | untested | Compare remediation offered with and without permission to edit the source and check the disclosed fields.                     |
| Retry an incomplete publication check                         | untested | Check the retry action and active version before and after a successful lookup.                                                |
| A later draft cannot expand a running Parent’s authority      | untested | Exercise both grants on an already running Agent App and Workflow Agent after a draft edit.                                    |
| Revoke access before a queued Call starts                     | untested | Check the retained Call identity and reason for each revocation and verify no receiver request.                                |
| Reject controls from a sibling execution                      | untested | Check isolation for each action and inspect the original Call for unintended changes.                                          |
| Republish while a fresh Call waits                            | untested | Compare the release used for execution and input validation before and after a publication change.                             |
| Continue the original release after a separate assignment     | untested | Check concurrent continuation, original history and denial when the original version becomes unusable.                         |
| Delegate again from a published child                         | untested | Compare the received inputs, resource access, permitted next targets, actor and deadline at both levels.                       |
| Run a temporary assignment with selected materials            | untested | Inspect the child inputs and delegation controls, then check that the assignment appears only in the Call chain.               |
| Recover temporary work after a failed Call                    | untested | Check that the failed Call remains readable and that concurrent continuation cannot acquire the same history.                  |
| Keep temporary task names separate                            | untested | Check the name boundary, blank and legacy records, inheritance and a configured target supplied with a name.                   |
| Release capacity to the earliest eligible Call                | untested | Check admission order and the number of starts when several attempts compete for a single opening.                             |
| Delegate while the owning Call holds the last slot            | untested | Check the limit for one owner and repeat with an owner that has already finished.                                              |
| Recover a lost receipt after a Dify Agent starts              | untested | Simulate lost acceptance, then count starts and compare the recovered execution identity.                                      |
| Stop a branch with a grandchild                               | untested | Inspect active and pending descendants on both sides of a branch stop.                                                         |
| Close one Workflow while a child is waiting                   | untested | Race closure with the last dispatch check and verify that the second run can still launch.                                     |
| Acknowledge a stop without confirming cancellation            | untested | Check the wait reason and execution state independently before and after final confirmation.                                   |
| Answer a clarification on the selected Call                   | untested | Check wait selection, partial output and the full ordered exchange before and after a reply.                                   |
| Expire a wait before the execution deadline                   | untested | Verify the second wait can receive a result without restarting the child.                                                      |
| Finish with an undelivered question                           | untested | Check final outcome precedence and historical visibility and repeat with an ended Parent.                                      |
| Retry a result after a failed Parent model request            | untested | Compare delivery after a failed model request with delivery after a saved response across both retrieval paths.                |
| Retain the reply when the declared format fails               | untested | Assert both the structured failure and faithful retention of the unparseable reply.                                            |
| Change the connection before and after dispatch               | untested | Observe connection and task selection across both connection changes and a fresh assignment.                                   |
| Receive a direct message without a task                       | untested | Check that a message result supplies no inferred task identity or continuation.                                                |
| Lose the external acceptance response                         | untested | Check that no second submission, blind cancellation or continuation occurs after ambiguous acceptance.                         |
| Answer only the current external question                     | untested | Verify rejection of the obsolete answer and delivery of a current answer to the same verified task.                            |
| Keep a remote authorization request after a stop              | untested | Compare retained authorization information, the stop receipt and a later provider outcome.                                     |
| Continue a finished external context once                     | untested | Check remote context continuity and reject duplicate, cross-actor, cross-context and changed-connection attempts.              |
| Reject continuation after a local stop                        | untested | Check rejection even after the provider has acknowledged the stop request.                                                     |
| Refuse material from another execution in the same workspace  | untested | Test initial and supplemental selection from the same workspace without the owning execution’s authority.                      |
| Reject an unapproved external file transfer                   | untested | Verify that local read access alone produces neither an external upload nor a task.                                            |
| Retain delivered output after retirement                      | untested | Compare the delivered file identity across replay and retirement and check expiry of the borrowed grant.                       |
| Discover only the Workflow attempts with direct Calls         | untested | Compare recorded attempts with the current Workflow definition and with an empty run.                                          |
| EE - Read a handoff without entering a child execution        | untested | Check access through navigation and direct reopening of the child and full Workflow records.                                   |
| Download only the file delivered on the selected Call         | untested | Match file bytes to the original attempt, then check refusal under a different Call and after access loss.                     |
| Keep the root policy across nested delegation                 | untested | Check ancestry, destination and content capture across a nested assignment and the next root run.                              |
| Omit a provider link for an unrelated span                    | untested | Check link visibility against exact span identity, accepted export and current permissions.                                    |
| EE - Revoke external trace access while retaining the handoff | untested | Check the frozen capture policy and reopen previously accessible trace locations after target access is revoked.               |
| Keep the first verified usage report                          | untested | Compare zero, absent reports and repeated replies while checking both views and the metered total.                             |
| Keep a child’s usage consistent in both logs                  | untested | Check the retained report and metered total after replay and a mismatched execution report.                                    |
