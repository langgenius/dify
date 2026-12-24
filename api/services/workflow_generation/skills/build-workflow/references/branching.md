# Decisions and guards

Use `if-else` for a deterministic comparison. Example `cases`:

```json
[{"case_id":"true","logical_operator":"and","conditions":[{"id":"c1","varType":"string","variable_selector":["startId","query"],"comparison_operator":"contains","value":"..."}]}]
```

Link from each `case_id` and use `false` for ELSE. Inspect existing handles before rewiring.
For semantic routing, use `question-classifier` with `query_variable_selector`, `instruction`
and `classes`, e.g. `[{"id":"blocked","name":"malicious"},{"id":"allowed","name":"safe"}]`.
Class IDs are the handles. Omit model identity to use the workspace default.

When inserting a guard, remove the old bypass. Route allowed traffic to the original consumer.
Only for an explicit failure request, use `fail` with a short error `prompt` on the rejected
branch alone. For a normal response use `answer` or `template-transform` followed by `end`.
