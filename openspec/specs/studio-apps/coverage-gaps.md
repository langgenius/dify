# Studio apps coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                                      | Status   | Note                                                                                                            |
| ------------------------------------------------------------- | -------- | --------------------------------------------------------------------------------------------------------------- |
| Narrow the catalog by creator and every selected tag          | untested | Verify combined filtering with a missing tag, a third creator and a different mode.                             |
| Distinguish an unpublished flow from an edited published flow | untested | Check both filter values against draft edits and a basic chatbot.                                               |
| EE - Recent work follows app visibility                       | untested | Compare the recent list and permission sets with the same member's app catalog.                                 |
| Start with the workspace model                                | untested | Compare the created configuration with a default different from the template.                                   |
| Recover from a removed default model                          | untested | Exercise both a missing model description and an unavailable name lookup.                                       |
| Return the new app only when the copy exists                  | untested | Compare the identity and permissions of a successful copy with pending and failed results.                      |
| EE - A copy inherits a permitted access mode                  | untested | Check the source mode, both private fallbacks and the two disabled access surfaces on save failure.             |
| Reject deletion outside the workspace                         | untested | Compare foreign and missing app responses without looking up deployments.                                       |
| EE - Keep an app while deployment is active or uncertain      | untested | Assert continued availability after active deployments and failed checks, then verify deletion after clearance. |
