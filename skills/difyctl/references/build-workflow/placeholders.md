# Placeholders in text

## Contents

- [Two kinds](#two-kinds)
- [Values in a Workflow or Chatflow](#values-in-a-workflow-or-chatflow)
- [System variables](#system-variables)
- [Special places](#special-places)
- [Mentions in an Agent's system prompt](#mentions-in-an-agents-system-prompt)
- [Mentions in an Agent step's task](#mentions-in-an-agent-steps-task)

## Two kinds

- `{{#…#}}` puts a **value** of the run into a step's text.
- `[§…§]` **names something the Agent has**, such as a skill, so it knows what you mean.

Copy the characters exactly. Any other form stays plain text.

## Values in a Workflow or Chatflow

| Write                       | Gives                                                          | In a selector            |
| --------------------------- | -------------------------------------------------------------- | ------------------------ |
| `{{#<node_id>.<output>#}}`  | a step's [output](steps/fields.md#what-each-step-gives)        | `[<node_id>, <output>]`  |
| `{{#start.<variable>#}}`    | an input of the app, when the start step's id is `start`       | `[start, <variable>]`    |
| `{{#<iteration_id>.item#}}` | the current item, inside an iteration; `index` is its position | `[<iteration_id>, item]` |
| `{{#env.<NAME>#}}`          | an environment variable, also a secret one                     | `[env, <NAME>]`          |
| `{{#conversation.<name>#}}` | a conversation variable; Chatflow only                         | `[conversation, <name>]` |
| `{{#sys.<name>#}}`          | a system variable                                              | `[sys, <name>]`          |

## System variables

| Name                                                                  | In       | Gives                                 |
| --------------------------------------------------------------------- | -------- | ------------------------------------- |
| `sys.query`                                                           | Chatflow | the user's message                    |
| `sys.conversation_id`, `sys.dialogue_count`                           | Chatflow | the conversation, and its turn        |
| `sys.timestamp`                                                       | Workflow | when the run started                  |
| `sys.files`                                                           | both     | files sent with the run               |
| `sys.user_id`, `sys.app_id`, `sys.workflow_id`, `sys.workflow_run_id` | both     | ids of the user, app, version and run |

## Special places

| Write                  | Only in                                                                                                  |
| ---------------------- | -------------------------------------------------------------------------------------------------------- |
| `{{#context#}}`        | an LLM step's prompt: what its `context` found                                                           |
| `{{ <name> }}`         | a `template-transform` step, or an LLM prompt with `edition_type: jinja2`: a name from its own variables |
| `{{#$output.<name>#}}` | a human-input step's `form_content`: where the form shows that input                                     |
| `{{#url#}}`            | the message a human-input step sends: the link to the form, exactly once                                 |

## Mentions in an Agent's system prompt

In `soul.prompt.system_prompt`. The thing must also be in the Agent's settings. A mention alone adds nothing.

| Write                                | Names                                                                       |
| ------------------------------------ | --------------------------------------------------------------------------- |
| `[§skill:<name>§]`                   | an own or shared skill                                                      |
| `[§file:<name>§]`                    | a file in `config_files`                                                    |
| `[§tool:<provider_id>/<tool_name>§]` | a tool in `dify_tools`; `<provider_id>/*` when its entry has no `tool_name` |
| `[§cli_tool:<name>§]`                | a command-line tool                                                         |
| `[§knowledge:<id>§]`                 | an entry of `knowledge.sets`, by its `id`                                   |
| `[§human:<id>§]`                     | a person. The folder leaves out people's ids: keep it as exported           |
| `[§agent:<id>§]`                     | another Agent it may call, chosen in the console only: keep it as exported  |

An export can add a label, as in `[§knowledge:returns:Returns§]`. It is only there to read. A mention of something missing reaches the model as its plain label or id.

## Mentions in an Agent step's task

In `agent_task`. Use `{{#…#}}` for values.

| Write               | Names                                                      |
| ------------------- | ---------------------------------------------------------- |
| `[§output:<name>§]` | one of the step's own `agent_declared_outputs`, to fill in |
| `[§human:<id>§]`    | a person: keep it as exported                              |
