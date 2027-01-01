# Coverage gaps for Tool Execution

Each row identifies assertions still needed for a scenario in the [specification](spec.md).

| Scenario                                                                         | Status   | Note                                                                                                              |
| -------------------------------------------------------------------------------- | -------- | ----------------------------------------------------------------------------------------------------------------- |
| Filtering and sorting workspace tool providers                                   | untested | Compare built-in filtering with a combined, position-sorted list across all four provider types.                  |
| Resolving provider icons by provider type                                        | untested | Check icon references, built-in cache duration and malformed emoji fallbacks for API and workflow providers.      |
| Tool label catalog returns fixed categories and provider updates filter bindings | untested | Verify all 17 categories, filtering of unknown and duplicate labels, and immutable manifest labels.               |
| Secret form parameters are encrypted at rest and masked on read                  | untested | Inspect storage and the read response for the same secret form parameter.                                         |
| Required file parameter is rejected in agent mode when files are unsupported     | untested | Try each required file parameter type in an agent without file support and check rejection before execution.      |
| Agent single-LLM-parameter string coercion and error conversion                  | partial  | Check the exact raw-string binding, rejection of malformed multi-parameter input and credential error conversion. |
| Generic workflow invocation propagates exceptions and tracks call depth          | partial  | Start at depth one and check both the tool and nested workflow depths before the exception propagates.            |
| Image download failure degrades to text and non-JSON values are sanitized        | untested | Combine a failed image download with timestamps, UUIDs, decimals and bytes and inspect the resulting messages.    |
