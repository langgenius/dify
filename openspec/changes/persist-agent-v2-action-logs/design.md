## Context

The existing live projector already distinguishes calls by run and call identifier. Buffered modes also need final snapshots.

## Decisions

Keep the original agent metadata object and add a bounded action list. Recompute the available space across retries so earlier large outputs can give way to later failures. Measure JSON after credential filtering at its stored size, which escapes non-ASCII text, so Chinese text costs about twice its UTF-8 size. Apply the count cap independently of tool execution quotas. Hide the new history in non-debugger finish and retry events.

Record per-call duration as `metadata.elapsed_time`, in seconds rounded to milliseconds, from a monotonic clock read when the API first observes the call to its terminal transition. Backend event timestamps are not used because they are wall-clock values from another process. Calls closed by run termination and calls rejected as `not_executed` are timed the same way, and the viewer decides what to display.

Record `metadata.icon` in the same shape as the Tool node icon: a console URL string for plugin and built-in providers, or an emoji object for API, workflow and MCP providers. The icon is derived while preparing tool layers from the runtime already resolved for the label, keyed by exposed tool name, so no extra provider query runs per call. Icons stored only as uploaded files are omitted because their signed URLs expire before history is reopened.

Mark cut details with `data.tool_input_truncated` and `data.tool_output_truncated`, written only when true. The 16K field limit keeps its prefix and sets the marker, both live and in history, including when sanitized JSON grows past the limit. The history budget keeps an input or output whole or empties it and sets the marker, because a byte-cut JSON prefix cannot be rendered as JSON; errors are plain text and keep a prefix. Sizing a call reserves its markers so retained calls fit the byte limit with them; text no larger than its marker is always kept, so a marker never costs a call its place. Icons and durations are part of the measured summaries.

## Risks and trade-offs

Free text can contain unrecognized secrets. Restrict history to existing trace permissions and redact known credential patterns. Very small budgets may omit entire calls. When the count cap or the byte limit cannot hold every call, the earliest calls are kept, so the last attempt can be dropped; the default limits make this rare. Lowering a limit affects new executions only.
