# App log deletion coverage gaps

The following scenarios still need verification.

| Scenario                                               | Status   | Note                                                                                                                                          |
| ------------------------------------------------------ | -------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| Preserve export access for non-Owners                  | untested | Check that an Admin can still export and cannot access deletion controls or perform deletion operations directly.                             |
| EE - Enforce the target's log permission               | untested | Verify access denial for an Owner missing the required application or Agent log permission.                                                   |
| Plan expires between preview and submission            | untested | Verify that a preview cannot authorize submission after the paid plan expires.                                                                |
| Manage existing work after a downgrade                 | untested | Verify that the Owner can still monitor and stop existing tasks and read their history.                                                       |
| Export and deletion overlap                            | untested | Verify the export warning and that neither task blocks submission of the other.                                                               |
| Switch tabs while both tasks run                       | untested | Check independent task status, controls and progress when switching tabs.                                                                     |
| Select a bounded deletion period                       | untested | Check that all time requires a selection and recent dates are allowed in the displayed time zone.                                             |
| Resolve unsupported filters before preview             | untested | Verify explicit reselection for keywords, Agent sources and non-terminal statuses before preview.                                             |
| Review the applicable filters                          | untested | Verify that each application type offers only supported deletion filters.                                                                     |
| A conversation started long ago but has newer messages | partial  | Tests verify the skip count and the surviving conversation. They do not check every message in it.                                            |
| A timeout is distinguishable from an empty period      | partial  | Tests check null counts on timeout. They do not verify that a timed-out preview creates no task.                                              |
| Confirm a specific application and selection           | untested | Check the displayed scope, exact name confirmation and invalidation after a filter change.                                                    |
| Preview the number of workflow runs                    | untested | Verify that Console shows the run count and prevents submission for an empty selection.                                                       |
| Require a new preview after a timeout                  | untested | Check that a timeout clears stale counts, suggests a shorter range and blocks deletion until a retry finds eligible logs.                     |
| Delete a chatflow conversation with an exclusive run   | partial  | Tests verify deletion of the conversation, feedback and linked run. They do not check all messages and node executions for that conversation. |
| Reuse an upload in two finished runs                   | partial  | Tests verify the later run and its inputs survive file reclamation. They do not exercise preview or download from its log.                    |
| Warn operators to download files before deletion       | untested | The Console deletion confirmation is pending.                                                                                                 |
| Reopen an application with active work                 | untested | Check that reopening the dialog or racing another submission reveals the existing task.                                                       |
| Stop a running deletion                                | untested | Verify that Console distinguishes a stop request from a stopped task and retains committed counts.                                            |
| Receive a background result                            | untested | Check background results, duplicate notification suppression and log list refresh after each outcome.                                         |
| Inspect a partial failure                              | untested | Check history details and require a fresh preview and confirmation for another attempt.                                                       |
| Log deletion fails partway through                     | partial  | Tests verify committed counts and failure details separately. They do not check both in a single conversation task history response.          |
