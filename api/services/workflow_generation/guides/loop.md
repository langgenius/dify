# Loops and collected results

Use a loop for repeated work with state. Define initial loop variables, a bounded count and
the stopping condition. Children read the loop variable by its label. Place `loop-end` only
inside the loop. Inspect the existing entry path before adding a step.

For example, a decision can send `true` to search and then to an assigner that appends
`search.text` to the loop's `reports` array. The `false` branch exits. A downstream summary
reads `loop.reports`. Linking entry directly to search would bypass the decision.

When a scope diagnostic identifies an isolated tool and a unique matching append assignment,
check whether the author wants the accumulated results. If so, link the internal source to the
tool with the correct branch handle, `parent` set to the loop ID and
`config={"collect_via":"<assigner id>"}`. Also link the tool to that assigner in the same repair.
The editor can then update exact downstream prompt references to the collected variable.
Preserve unrelated prompt text. If single versus collected results is unclear, clarify first.
