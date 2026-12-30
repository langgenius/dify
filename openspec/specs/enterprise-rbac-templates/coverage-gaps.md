# Coverage gaps: enterprise-rbac-templates

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                                | Status   | Note                                                                                |
| ----------------------------------------------------------------------- | -------- | ----------------------------------------------------------------------------------- |
| EE - A role template edit applies to the next workspace                 | untested | Compare effective role definitions in workspaces created before and after the edit. |
| EE - A preset role template remains available                           | untested | Verify preset protection and catalog visibility.                                    |
| EE - Delete a bound custom role template and retry                      | untested | Inspect role and permission set template associations after both requests.          |
| EE - A duplicate permission set name conflicts within its resource type | untested | Verify a name collision against the original set in the same type.                  |
| EE - Preset and absent permission sets have different deletion outcomes | untested | Compare a protected preset with a previously removed template.                      |
| EE - Repeated initialization respects a removed default binding         | untested | Remove an inherited binding and check its absence after another initialization.     |
| EE - Introduce a new resource type in an existing workspace             | untested | Verify initial grants for the new resource type alongside an earlier local removal. |
