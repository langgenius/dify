# Steps and connections

## Contents

- [Example](#example)
- [Fields](#fields)
- [What each step gives](#what-each-step-gives)
- [Branches](#branches)
- [Logic without code](#logic-without-code)
- [Tool step](#tool-step)
- [Choose the account of a step](#choose-the-account-of-a-step)

## Example

They are under `workflow.graph` in `app.yaml`. This Workflow runs as it is written here, once the model is one of yours:

```yaml
nodes:
  - id: start
    data:
      {
        type: start,
        title: Start,
        variables: [{ variable: ticket, label: Ticket, type: paragraph, required: true }],
      }
  - id: is_refund
    data:
      type: if-else
      title: Is it a refund?
      cases:
        - case_id: refund
          logical_operator: and
          conditions:
            [{ variable_selector: [start, ticket], comparison_operator: contains, value: refund }]
  - id: reply
    data:
      type: llm
      title: Reply
      model:
        { provider: langgenius/openai/openai, name: <model>, mode: chat, completion_params: {} }
      prompt_template: [{ role: user, text: 'Reply briefly to: {{#start.ticket#}}' }]
  - id: fixed
    data:
      {
        type: template-transform,
        title: Fixed text,
        template: We will get back to you,
        variables: [],
      }
  - id: joined
    data:
      {
        type: variable-aggregator,
        title: Joined,
        output_type: string,
        variables: [[reply, text], [fixed, output]],
      }
  - id: end
    data:
      { type: end, title: End, outputs: [{ variable: reply, value_selector: [joined, output] }] }
edges:
  - { source: start, target: is_refund }
  - { source: is_refund, sourceHandle: refund, target: reply }
  - { source: is_refund, sourceHandle: 'false', target: fixed }
  - { source: reply, target: joined }
  - { source: fixed, target: joined }
  - { source: joined, target: end }
```

A new Workflow is empty. A new Chatflow is `start` → `llm` (no model yet) → `answer` (`{{#llm.text#}}`). In a Chatflow the user's message is `{{#sys.query#}}`, or `[sys, query]` in a selector, and each branch can end in its own `answer` step.

## Fields

- `difyctl describe node_type --node-type <type>` gives a step type's fields and its `version`. Follow its `schema`, not the names in `default_config`. A field it calls required can still be left out when it has a default: the check says what is really missing.
- Read another step's output as `{{#<node_id>.<var>#}}` in text, and `[<node_id>, <var>]` in a selector.
- An LLM step's `model` is the `node_model` of a row from `difyctl get model --model-type llm`, as the plan names it.
- Write `reasoning_format: separated` on a new LLM step. Without it, a model that thinks first puts its thinking into `text`, and your users see it.
- To get structured output from an LLM step, write `structured_output_enabled: true` next to `structured_output`. The schema calls it `structured_output_switch_on`; the server accepts both, but the console reads only `structured_output_enabled`.
- A knowledge-retrieval step starts from a row's `node_data` in `difyctl get dataset --for-workflow`. Add `query_variable_selector`, the text to search for. An export writes the ids in `dataset_ids` in another form; both mean the same.
- For an LLM step to use what a knowledge-retrieval step found, write `context: { enabled: true, variable_selector: [<node_id>, result] }` and put `{{#context#}}` in its prompt.
- `contains` in an if-else is case sensitive. Write its `value` as a text, also for a number: `'200'`.
- If-else cases are tried in order, and the first that matches wins.
- End output names must be unique across all End steps.
- Don't use `datasource` or `knowledge-index` steps. They belong to knowledge pipelines.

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

## Branches

An edge from a step with branches needs `sourceHandle`:

- if-else: the case's `case_id`, or `'false'` for else;
- question classifier: the class's `id`;
- human input: the `user_actions` id, or `__timeout`;
- a step with `error_strategy: fail-branch`: `fail-branch` for the failure.

Give every branch an edge, including `'false'` and `__timeout`.

A question classifier takes a `model` like an LLM step, `query_variable_selector: [start, ticket]` and `classes: [{ id: billing, name: Questions about a bill }]`. The `id` can be a word: it is the `sourceHandle`, and `class_id` in the outputs, which is the short name to return when the app reports the kind.

The classifier also reports `succeeded` when the model's answer was useless; it can then fall on the first class. In a test, read which class it chose.

## Logic without code

People change these steps on the canvas without reading code. Look here before you write a `code` step:

| Job                                                     | Step                                                                 |
| ------------------------------------------------------- | -------------------------------------------------------------------- |
| Choose a path by a value                                | `if-else`, with several conditions or cases                          |
| Choose a path by meaning                                | `question-classifier`                                                |
| Join, format or shorten text; a sum or count to show    | `template-transform` (Jinja2: `if`, `for`, `length`, `sum`, `round`) |
| Get fields out of free text                             | `parameter-extractor`, or an `llm` step with structured output       |
| Filter, sort or cut a list; its first or last item      | `list-operator`                                                      |
| Bring branches back together                            | `variable-aggregator`                                                |
| Do the same for every item                              | `iteration`                                                          |
| Repeat until something is true                          | `loop`                                                               |
| Remember, count or add up across messages or loop turns | `assigner` on a conversation or loop variable                        |
| Read a file's text                                      | `document-extractor`                                                 |

A template's output is always text. To branch on something an if-else can't test, such as the length of a text, let the template answer a word, and test that word with `is`:

```yaml
template: '{% if text | length > 200 %}long{% else %}ok{% endif %}'
variables: [{ variable: text, value_selector: [start, ticket] }]
```

`code` is right when a later step needs a real number, list or object that no step above gives, for example from the JSON text in an HTTP `body`, and for work on dates, signatures or encodings. Keep it to that one job: leave choices, wording and calls to other services to other steps.

## Tool step

```bash
difyctl describe tool --provider <provider> --name <tool> --json
```

- Copy the answer's `step` into the step's `data`. Fill every `null`; where your value reads a variable, change its `type` too. Keep the inputs you need and leave out the rest.
- Every value is `{type, value}`: `{type: constant, value: 5}`, `{type: mixed, value: "{{#node_id.var#}}"}`, or `{type: variable, value: [node_id, var]}`.
- **Read the tool's output in a test, not only the status.** Some tools return their own error, such as a refused API key, as normal text. The step then says `succeeded`, its `fail-branch` never runs, and the release check says ready.

## Choose the account of a step

A tool step uses the workspace's default credential. A plugin trigger step has no subscription until you choose one. To choose, after the step is imported:

```bash
difyctl set console_app credential --app-id <app_id> --node-id <step id> --credential-id <id from describe tool_provider>
difyctl set console_app subscription --app-id <app_id> --node-id <step id> --subscription-id <id from get trigger_provider subscription>
```

- Ask the human when there is more than one. A later import keeps the choice.
- A tool inside an Agent's settings, or a step where each user connects their own account, is set up by a person in Dify.
