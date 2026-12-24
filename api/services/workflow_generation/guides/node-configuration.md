# Node configuration

For additional `available_types` use `node`, a fresh alias and the exact `node_type`.
Inspect `describe_node_type` for editable native fields. Exclude graph metadata, IDs, version,
internal fields and credentials. Use `update` with the existing ID and type for partial changes.
Objects merge recursively; arrays replace the entire field. Preserve unrelated references.

## Models and plugins

For LLM, question-classifier and parameter-extractor, change parameters via
`config.model.completion_params`. Example: `{"kind":"update","id":"123","node_type":"llm","config":{"model":{"completion_params":{"temperature":0.3}}}}`.
For explicit choices use exact `provider` and `name` from `list_models` with `mode=chat`.
Match capabilities and ask about unavailable choices. Preserve message IDs and other messages
when editing `config.prompt_template`. Declare only scalar LLM structured output fields.

Search installed tools first (including workflow tools), then official or partner marketplace
plugins by public name; reserve `http-request` and `code` for cases where no tool or plugin fits.
Never silently substitute `http-request`, `code` or prompt text for a missing tool, credential or
knowledge base—ask via `final_result` (`clarification`) instead. Copy `provider_name` into
`provider` and `tool_name` into `tool`. Bind exact string parameters with `form=llm` to a literal
or a source and output. Leave other settings for manual editing. Placement can precede authorization
and installation. Only use `install` with `id=plugin_id` for explicit installation requests.

## Python

Use complete Python 3 with `def main(...)` returning a dictionary. Match `inputs` to arguments
and `fields` to every return key and type. Edit `config.code` in place. Omit `config.outputs`
unless replacing the full output schema. Never execute code.

For example, to rank search results by entropy, consume search `json`, handle nested results or
flat rows, compute Shannon entropy of each item's text, sort descending and slice the top K in
`main`. Return `array[object]` for records. No branch is needed.
