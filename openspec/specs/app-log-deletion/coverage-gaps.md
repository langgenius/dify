# App log deletion coverage gaps

The following scenarios still need verification.

| Scenario                                               | Status   | Note                                                                                                                                          |
| ------------------------------------------------------ | -------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| Preserve export access for non-Owners                  | partial  | HTTP tests deny deletion to Admins. Check that the dialog still offers export and hides deletion and its history.                             |
| Export and deletion overlap                            | untested | Verify the export warning and that neither task blocks submission of the other.                                                               |
| Switch tabs while both tasks run                       | untested | Check independent task status, controls and progress when switching tabs.                                                                     |
| Select a bounded deletion period                       | partial  | The API requires both bounds. Check the initial all-time state, recent dates and time zone in the dialog.                                     |
| Resolve unsupported filters before preview             | partial  | The API rejects unsupported filters. Check the dialog prompts for explicit reselection before preview.                                        |
| Review the applicable filters                          | partial  | Tests cover the supported API selections. Check the controls offered for each application type.                                               |
| A conversation started long ago but has newer messages | partial  | Tests verify the skip count and the surviving conversation. They do not check every message in it.                                            |
| Confirm a specific application and selection           | partial  | The API checks the name and uses the saved selection once. Check the confirmation summary and reset after editing.                            |
| Preview the number of workflow runs                    | partial  | Tests verify counts and reject empty selections. Check run count display and the disabled confirmation button.                                |
| Require a new preview after a timeout                  | partial  | The API invalidates the old preview. Check the cleared estimate, shorter-range suggestion and disabled confirmation.                          |
| Delete a chatflow conversation with an exclusive run   | partial  | Tests verify deletion of the conversation, feedback and linked run. They do not check all messages and node executions for that conversation. |
| Reuse an upload in two finished runs                   | partial  | Tests verify the later run and its inputs survive file reclamation. They do not exercise preview or download from its log.                    |
| Warn operators to download files before deletion       | untested | The Console deletion confirmation is pending.                                                                                                 |
| Reopen an application with active work                 | partial  | Tests verify the latest task and conflicts. Check the dialog restores progress on reopen or conflict.                                         |
| Stop a running deletion                                | partial  | Tests cover the stop request, terminal state and committed counts. Check the warning and pending state in Console.                            |
| Receive a background result                            | untested | Check background results, duplicate notification suppression and log list refresh after each outcome.                                         |
| Inspect a partial failure                              | partial  | Tests verify history and single-use confirmation. Check the failure summary and new attempt flow in Console.                                  |
