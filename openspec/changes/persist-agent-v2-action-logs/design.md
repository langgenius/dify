## Context

The existing live projector already distinguishes calls by run and call identifier. Buffered modes also need final snapshots.

## Decisions

Keep the original agent metadata object and add a bounded action list. Recompute the available space across retries so earlier large outputs can give way to later failures. Measure JSON in UTF-8 after credential filtering. Apply the count cap independently of tool execution quotas. Hide the new history in non-debugger finish and retry events.

Record per-call duration as `metadata.elapsed_time`, in seconds rounded to milliseconds, from a monotonic clock read when the API first observes the call to its terminal transition. Backend event timestamps are not used because they are wall-clock values from another process. Calls closed by run termination and calls rejected as `not_executed` are timed the same way, and the viewer decides what to display.

Record `metadata.icon` in the same shape as the Tool node icon: a console URL string for plugin and built-in providers, or an emoji object for API, workflow and MCP providers. The icon is derived while preparing tool layers from the runtime already resolved for the label, keyed by exposed tool name, so no extra provider query runs per call. Icons stored only as uploaded files are omitted because their signed URLs expire before history is reopened.

## Risks and trade-offs

Free text can contain unrecognized secrets. Restrict history to existing trace permissions and redact known credential patterns. Very small budgets may omit entire calls. Lowering a limit affects new executions only.
