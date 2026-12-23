# Fields and outputs of a step

## Contents

- [Any step](#any-step)
- [LLM and knowledge](#llm-and-knowledge)
- [Question classifier and if-else](#question-classifier-and-if-else)
- [What each step gives](#what-each-step-gives)

## Any step

- `difyctl describe node_type --node-type <type>` gives a step type's fields and its `version`. Follow its `schema`, not the names in `default_config`. A field it calls required can still be left out when it has a default: the check says what is really missing.
- Read another step's output as `{{#<node_id>.<var>#}}` in text, and `[<node_id>, <var>]` in a selector. [All placeholders](../placeholders.md).
- End output names must be unique across all End steps.
- Don't use `datasource` or `knowledge-index` steps. They belong to knowledge pipelines.

## LLM and knowledge

- An LLM step's `model` is the `node_model` of a row from `difyctl get model --model-type llm`, as the plan names it.
- Write `reasoning_format: separated` on a new LLM step. Without it, a model that thinks first puts its thinking into `text`, and your users see it.
- To get structured output from an LLM step, write `structured_output_enabled: true` next to `structured_output`. The schema calls it `structured_output_switch_on`; the server accepts both, but the console reads only `structured_output_enabled`.
- A knowledge-retrieval step starts from a row's `node_data` in `difyctl get dataset --for-workflow`. Add `query_variable_selector`, the text to search for. An export writes the ids in `dataset_ids` in another form; both mean the same.
- For an LLM step to use what a knowledge-retrieval step found, write `context: { enabled: true, variable_selector: [<node_id>, result] }` and put `{{#context#}}` in its prompt.

## Question classifier and if-else

- A classifier takes a `model` like an LLM step, `query_variable_selector: [start, ticket]` and `classes: [{ id: billing, name: Questions about a bill }]`. The `id` can be a word: it is the `sourceHandle`, and `class_id` in the outputs.
- A classifier also reports `succeeded` when the model's answer was useless; it can then fall on the first class. In a test, read which class it chose.
- If-else cases are tried in order, and the first that matches wins. `contains` is case sensitive. Write a `value` as a text, also for a number: `'200'`.

## What each step gives

| Type                                                     | Outputs                                   |
| -------------------------------------------------------- | ----------------------------------------- |
| `start`                                                  | its variables                             |
| `llm`, `agent`, `document-extractor`                     | `text`                                    |
| `template-transform`, `variable-aggregator`, `iteration` | `output`                                  |
| `code`                                                   | the names in its `outputs`                |
| `question-classifier`                                    | `class_name`, `class_id`                  |
| `knowledge-retrieval`                                    | `result`                                  |
| `http-request`                                           | `body`, `status_code`, `headers`, `files` |
| `list-operator`                                          | `result`, `first_record`, `last_record`   |
| `tool`                                                   | `outputs` in `difyctl describe tool`      |
