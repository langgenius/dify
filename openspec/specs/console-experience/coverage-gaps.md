# Coverage gaps: console-experience

These scenarios have no linked test in this repository. The notes identify the missing assertions.

| Scenario                               | Status   | Note                                                                                 |
| -------------------------------------- | -------- | ------------------------------------------------------------------------------------ |
| Community installation                 | untested | Change the local configuration and inspect sign-in options and publication together. |
| Switch between Cloud plans             | untested | Switch in both directions and compare the editor and usage display.                  |
| A subscription lookup fails            | untested | Simulate an unavailable plan service during installation.                            |
| Unknown storage usage                  | untested | Compare both views for a missing usage figure.                                       |
| EE - Missing workspace creation policy | untested | Check both local defaults with the override absent.                                  |
| EE - Invalid plugin policy             | untested | Supply an unsupported value and check the available methods.                         |
| First visit to Studio                  | untested | Read the initial state and the highlighted task.                                     |
| Resume partial progress                | untested | Compare two sessions after repeating a completion.                                   |
| Skip and enable again                  | untested | Reopen after skip and after manual enablement.                                       |
| Finish the available tasks             | untested | Complete only tasks available to a restricted member and reload.                     |
| Choose a different workspace           | untested | Cross two workspaces with opposite manual visibility choices.                        |
| Reload a customized profile            | untested | Check all three values after a new sign-in with a second account as a control.       |
| Search across types or within one type | untested | Repeat a term with overlapping labels and one hidden app.                            |
| Start fresh after a workspace switch   | untested | Inspect the empty search and then reissue the previous term.                         |
| One result group fails                 | untested | Fail a single provider and activate an unaffected row.                               |
