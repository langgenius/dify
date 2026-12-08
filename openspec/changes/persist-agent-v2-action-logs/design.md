## Context

The existing live projector already distinguishes calls by run and call identifier. Buffered modes also need final snapshots.

## Decisions

Keep the original agent metadata object and add a bounded action list. Recompute the available space across retries so earlier large outputs can give way to later failures. Measure JSON in UTF-8 after credential filtering. Apply the count cap independently of tool execution quotas. Hide the new history in non-debugger finish and retry events.

## Risks and trade-offs

Free text can contain unrecognized secrets. Restrict history to existing trace permissions and redact known credential patterns. Very small budgets may omit entire calls. Lowering a limit affects new executions only.
