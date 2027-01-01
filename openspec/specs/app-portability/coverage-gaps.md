# App imports, packages and creator publishing coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                              | Status   | Note                                                                                                |
| ----------------------------------------------------- | -------- | --------------------------------------------------------------------------------------------------- |
| Confirm a pending definition once                     | untested | Check the pending state, the first successful confirmation and replay after success.                |
| Protect the ownership of pending imports              | untested | Compare the three failure responses and destination app count.                                      |
| Recheck app capacity at confirmation                  | untested | Verify that the pending import survives quota rejection and can be confirmed when capacity returns. |
| Reject incompatible nodes before changing a draft     | untested | Compare each target draft before and after incompatible YAML and package imports.                   |
| Do not recreate a deleted target                      | untested | Delete the pending target and verify no new app appears.                                            |
| EE - Recheck overwrite access on confirmation         | untested | Revoke the target grant between staging and confirmation and compare the saved draft.               |
| Reuse the pinned tool in the source workspace         | untested | Inspect the packaged version and compare provider identities and tool count after import.           |
| EE - Only include permitted workflow definitions      | untested | Compare the bundled definitions for a denied caller, a maintainer and a permitted exporter.         |
| Recreate a tool when the destination name is occupied | untested | Check both the rewritten caller and the original destination tool after the name collision.         |
| Deny dependency creation before import                | untested | Check that the caller and dependency lists stay unchanged on a permission failure.                  |
| Remove only newly imported dependencies on failure    | untested | Check destination inventory after both dependency and caller failures.                              |
| Submit an ordinary app without secret values          | untested | Inspect the submitted definition and verify the ordering of upload, authorization and redirect.     |
| Stop before creating a submission                     | untested | Check that each rejected submission produces no package and makes no upload.                        |
| Stop the handoff on an external failure               | untested | Exercise failures at upload and authorization and inspect the next action in each case.             |
