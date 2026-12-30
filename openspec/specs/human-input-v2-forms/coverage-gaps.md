# Coverage gaps: human-input-v2-forms

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                                     | Status   | Note                                                                                                          |
| ---------------------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------------- |
| An email recipient can read before requesting a code                         | untested | Open a public page without proof and inspect the definition, view count and absence of verification mail.     |
| Reopening refreshes file access without rewriting the task                   | untested | Read twice across a draft change and compare resolved content and file identities.                            |
| The earlier deadline governs every view                                      | untested | Check both orders of expiry, including equality with the earlier deadline.                                    |
| A public link does not replace a signed-in delivery                          | untested | Try each public operation with delivery types reserved for authenticated users.                               |
| Recreating a contact at the same address does not restore a delivery         | untested | Check deletion, recreation and an address change against the previous delivery.                               |
| Console checks the recipient in the form’s workspace                         | untested | Use the same link with the intended account, another account and no session.                                  |
| EE - An account contact can retain platform access after leaving a workspace | untested | Recheck the form first with platform-only access and then with no workspace visibility.                       |
| Web App delivery is bound to its end user                                    | untested | Vary the end user and app independently against one initiator link.                                           |
| An access request sends proof to the delivery address                        | untested | Compare the mail recipient and contents with the separate challenge response.                                 |
| A throttled access request sends no extra message                            | untested | Observe retry guidance and mail count at the sending limit.                                                   |
| An unsuccessful send provides no usable challenge                            | untested | Compare failed and delayed sends with a previously issued challenge.                                          |
| Missing proof does not spend a code attempt                                  | untested | Inspect the remaining attempt allowance and retry with valid proof.                                           |
| A correct code cannot recover an exhausted or expired challenge              | untested | Exercise the failed-attempt and elapsed-time limits with the correct code afterward.                          |
| Proof is bound to the intended recipient and delivery                        | untested | Try proof across deliveries and after a change to the contact address.                                        |
| A valid challenge cannot extend a form deadline                              | untested | Submit within the challenge lifetime but outside the form lifetime.                                           |
| Attach a file before email verification                                      | untested | Check both upload methods, file ownership, expiry and the unchanged submission requirement.                   |
| An invalid or obsolete grant cannot upload files                             | untested | Compare incompatible grants with a genuine grant whose delivery is no longer eligible.                        |
| Only an accepted attachment is restored to its run                           | untested | Compare accepted, unsubmitted and foreign-run file references on continuation.                                |
| The run must reach its active pause                                          | untested | Test early arrival, a retry at the pause and submission after a stop.                                         |
| Invalid fields do not record a successful decision                           | untested | Check rejection and a corrected retry with the same email proof.                                              |
| Two eligible responses cannot settle one form twice                          | untested | Race independent deliveries and separate valid challenges and inspect the accepted decision and continuation. |
| Messaging update failure does not undo acceptance                            | untested | Force a card update failure and check both the accepted answer and continuation.                              |
| A rejected proof records the failure without exposing the code               | untested | Inspect the failure reason, recipient and absence of both proof values.                                       |
| An unavailable success history prevents a partial submission                 | untested | Interrupt success recording, then check the form state and retry with the original proof.                     |
