# App log deletion coverage gaps

The following scenarios still need verification.

| Scenario                                               | Status   | Note                                                                                                                                          |
| ------------------------------------------------------ | -------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| Export and deletion overlap                            | partial  | Tests verify the warning and deletion submission during an export. Check that an active deletion also allows a new export.                    |
| Switch tabs while both tasks run                       | untested | Check independent task status, controls and progress when switching tabs.                                                                     |
| A conversation started long ago but has newer messages | partial  | Tests verify the skip count and the surviving conversation. They do not check every message in it.                                            |
| Delete a chatflow conversation with an exclusive run   | partial  | Tests verify deletion of the conversation, feedback and linked run. They do not check all messages and node executions for that conversation. |
| Reuse an upload in two finished runs                   | partial  | Tests verify the later run and its inputs survive file reclamation. They do not exercise preview or download from its log.                    |
| Reopen an application with active work                 | partial  | Tests verify the latest task and conflicts. Check the dialog restores progress on reopen or conflict.                                         |
| Stop a running deletion                                | partial  | Tests cover the stop request, terminal state and committed counts. Check the warning and pending state in Console.                            |
| Receive a background result                            | untested | Check background results, duplicate notification suppression and log list refresh after each outcome.                                         |
| Inspect a partial failure                              | partial  | Tests verify history and single-use confirmation. Check the failure summary and new attempt flow in Console.                                  |
