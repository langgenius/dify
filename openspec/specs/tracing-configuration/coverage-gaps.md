# Tracing Configuration coverage gaps

| Scenario                                                                | Status   | Note                                                                                         |
| ----------------------------------------------------------------------- | -------- | -------------------------------------------------------------------------------------------- |
| Unknown provider identifier is rejected                                 | partial  | Check rejection across configuration reads, writes, deletion and activation.                 |
| Known but uninstalled provider fails as unavailable on write or enable  | partial  | Check create, update and enable fail while delete and disable still succeed.                 |
| Enabling tracing requires an active readable provider configuration     | partial  | Submit an explicit null provider when enabling tracing.                                      |
| Disabling tracing succeeds without an active provider configuration     | untested | Disable tracing without a stored provider and read back the saved policy.                    |
| Workflow-only Agent does not own independent tracing settings           | untested | Attempt a configuration write for a workflow-only Agent and verify that no owner is created. |
| Verification failure persists nothing and leaks no secrets              | partial  | Check the public error body for credentials and raw vendor responses.                        |
| Historical or unreadable configuration remains readable and replaceable | partial  | Read a row that fails schema validation and replace it using fresh secrets.                  |
| Non-editor workspace member is denied tracing mutations                 | partial  | Check that the same restriction applies to policy changes.                                   |
| EE - RBAC permissions gate application and Agent tracing operations     | partial  | Check the separate layout and monitoring permissions for reads.                              |
| Capability query returns adapter declarations without probing runtime   | partial  | Assert that neither the provider nor the Agent runtime receives a request.                   |
