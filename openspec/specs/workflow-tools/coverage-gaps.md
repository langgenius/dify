# Coverage gaps for Workflow Tools

Each row identifies assertions still needed for a scenario in the [specification](spec.md).

| Scenario                                                                      | Status   | Note                                                                                                  |
| ----------------------------------------------------------------------------- | -------- | ----------------------------------------------------------------------------------------------------- |
| Duplicate app binding or non-alphanumeric tool name is rejected               | untested | Attempt a second binding for one app and reject names with spaces or hyphens.                         |
| Unpublished workflow app cannot be published as a tool                        | untested | Publish a draft-only app as a tool and verify the missing published workflow error.                   |
| End-user tool credentials block workflow-as-tool creation and republishing    | untested | Check rejection on both initial binding and republishing after adding an end-user-authenticated tool. |
| Pinned workflow version cannot be deleted while referenced by a workflow tool | untested | Delete the pinned version while the binding exists and verify it remains available.                   |
| Republishing the backing workflow marks the workflow tool out of sync         | untested | Publish a new version and compare the reported sync state with the version actually executed.         |
| Reserved output keys are omitted from output schema                           | untested | Project an End schema with a regular field and all three reserved keys.                               |
| Workflow tool execution isolates trace metadata and emits typed outputs       | partial  | Check file emission, JSON suppression and usage accounting in the same traced run.                    |
