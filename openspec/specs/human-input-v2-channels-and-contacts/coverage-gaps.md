# Coverage gaps: human-input-v2-channels-and-contacts

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                               | Status   | Note                                                                                                       |
| ---------------------------------------------------------------------- | -------- | ---------------------------------------------------------------------------------------------------------- |
| A workspace membership grants contact visibility locally               | untested | Compare search, direct lookup and selection for the same identity in two workspaces.                       |
| External contacts remain distinct from members with matching email     | untested | Check both search identities and a cross-workspace edit attempt.                                           |
| An editor may select recipients without managing the directory         | untested | Check editor selection, rejected management and protection of membership-backed contacts.                  |
| EE - Organization search and workspace selection have different scopes | untested | Check blank search, discovery, platform addition and membership independently.                             |
| EE - Membership takes precedence over a platform entry                 | untested | Compare contact identity and classification across simultaneous visibility sources.                        |
| Test credentials without activating them                               | untested | Compare saved settings and configuration version before and after successful and failing connection tests. |
| A stale edit cannot overwrite rotated credentials                      | untested | Exercise a stale saved test, write and deletion followed by a refreshed edit.                              |
| Recreating a channel retires its previous identity                     | untested | Attempt to use the deleted identity after recreating a channel.                                            |
| A Cloud notification does not fall back to deployment mail             | untested | Check notification selection and proof delivery separately after removing the workspace channel.           |
| New email delivery uses the saved sender                               | untested | Compare actual sends before a test and after an accepted channel update.                                   |
| Self-hosted mail depends on deployment configuration                   | untested | Compare the same notification with and without configured deployment mail.                                 |
| A disconnected channel or missing binding removes only the IM option   | untested | Exercise the missing channel, disconnected channel, missing identity and absent binding separately.        |
| EE - Workspace overrides take precedence over an organization default  | untested | Check both recipients and repeat after resetting the override.                                             |
| A superseded synchronization cannot overwrite a new channel version    | untested | Finish an old sync after an edit and compare the subsequent current run.                                   |
| A partial notification failure still permits approval                  | untested | Compare partial and complete delivery failure with and without a direct initiator.                         |
| Revisiting a paused approval does not resend earlier notifications     | untested | Compare notification counts across reentry after mixed outcomes.                                           |
| Card support determines the initial IM message                         | untested | Compare supported cards, link selection and a failed card send with email also enabled.                    |
| An invalid or stale callback cannot decide a form                      | untested | Check invalid authentication and an old request against a waiting form.                                    |
| An identified event can be retried after dispatch fails                | untested | Fail initial dispatch, retry the same event and redeliver after successful processing.                     |
| The absence of an event identifier changes deduplication               | untested | Contrast unidentified arrivals with repeated identified events and inspect the final answer.               |
| Failed processing remains retryable                                    | untested | Interrupt processing before completion and repeat once after recovery.                                     |
| Rebinding prevents a delayed card from authorizing an action           | untested | Change the binding while keeping the provider user, then test loss of contact visibility independently.    |
| A late conflicting decision cannot overwrite the accepted action       | untested | Process two conflicting events in reverse arrival order and inspect the single accepted decision.          |
| A matching redelivery repairs missed continuation                      | untested | Compare a replay while paused with the same replay after continuation.                                     |
| A card update retries the committed decision on the original message   | untested | Compare the target and content across retries and verify isolation after provider replacement.             |
