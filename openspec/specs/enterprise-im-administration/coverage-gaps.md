# Coverage gaps: enterprise-im-administration

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                                | Status   | Note                                                                                                      |
| ----------------------------------------------------------------------- | -------- | --------------------------------------------------------------------------------------------------------- |
| EE - Create a channel only when none exists                             | untested | Compare the empty state, first creation, duplicate and safe readback.                                     |
| EE - Rotate credentials for the same provider organization              | untested | Compare channel and directory identities across same-organization rotation.                               |
| EE - Distinguish a missing channel from a stale version                 | untested | Exercise stale versions and removed channel identities for each saved-channel operation.                  |
| EE - An ordinary edit cannot switch directories                         | untested | Compare a detected change with an unverifiable organization.                                              |
| EE - Replacement starts a separate directory                            | untested | Inspect channel identity, selectable identities, member summaries and latest results after replacement.   |
| EE - An unsynchronized directory has no latest result                   | untested | Distinguish no channel from a channel with no completed sync.                                             |
| EE - A repeated start reuses the active sync                            | untested | Compare concurrent starts, the initiator and the terminal summary.                                        |
| EE - Results stay within the selected outcome                           | untested | Verify category-specific totals, invalid category rejection and unchanged contacts for unmatched entries. |
| EE - A channel edit during sync prevents stale directory changes        | untested | Change the channel during a run and inspect current identities and bindings.                              |
| EE - A contact survives a membership change                             | untested | Compare contact identity, summary and detail after workspace membership loss.                             |
| EE - Only a current synchronized identity can be bound                  | untested | Try an invalid source, an old identity and a selectable current identity.                                 |
| EE - Reassignment preserves overrides and repeating it is safe          | untested | Verify both summaries and the workspace override before and after a repeated reassignment.                |
| EE - A failed reassignment loses neither prior default                  | untested | Exercise failure during replacement and a competing binding update.                                       |
| EE - Removing an organization binding leaves workspace overrides intact | untested | Check the empty summary, remaining override and repeated removal response.                                |
