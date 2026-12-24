# Variables and bindings

A link determines execution order. A binding determines which value a consumer receives.
Check that the producer runs on the consumer's path and the selected output exists.

- Workflow: reuse the existing Start or convert its placeholder in place. For example,
  `{"kind":"input","id":"123","fields":[{"name":"query","type":"string"}]}`.
  Substitute the canvas ID, link Start to the consumer and bind `source=123, output=query`.
- Chatflow: the current message is `source=sys, output=query`. It needs no node or link.
- `fields` declares outputs. `inputs` binds incoming values by name. Start and code expose
  named fields; tools expose `text` and `json`; LLMs expose `text` and optionally `structured_output`.
  For an upstream planning LLM declaring a string field `query`, bind the search tool with
  `{"name":"query","source":"plan","output":"structured_output.query"}`.
- Example: connect search `s` to LLM `l` and give `l` the input
  `{"name":"results","source":"s","output":"text"}`. An LLM prompt may reference `{{results}}`
  or `{{#s.text#}}` inline. Unmentioned inputs are appended. Keep literal input values plain.
- Native config uses selectors like `["alias","output"]` and inline references `{{#alias.output#}}`.
  Preserve nested paths when changing a reference.
- Link the last producer to `end` for named Workflow outputs or `answer` for a Chatflow reply.
  Bind the final values explicitly. Check scope before referencing a container child.

`find_references` reports visible selectors, including assignment targets. To change a read,
use `replace_variable_reference` with consumer `id`, `old` and `new` pairs of `[node, output]`.
Inside `apply_edits`, put these pairs in `config`. The new producer must be available along
the resulting path. Assignment destinations and nested selectors require a native node update.

To declare a new variable without overwriting existing ones, call `add_variable` (or include
`kind="add_variable"` inside `apply_edits`):
- Loop variable (`scope="loop"`, `id=<loop ID or alias>`): supports scalar, object, and array
  types with `value_source="constant"` or `value_source="variable"` (`value=[node, output]`).
  Read it as `["<loop>", "<name>"]`.
- Conversation variable (`scope="conversation"`, Chatflow only): supports scalar, object, and
  array types with a constant default. Read/assign it as `["conversation", "<name>"]`.
- Environment variable (`scope="environment"`): supports `string` and `number` only with a
  constant value. Secret environment variables cannot be created. Read it as `["env", "<name>"]`.
