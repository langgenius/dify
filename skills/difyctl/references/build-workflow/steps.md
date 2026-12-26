# Steps and connections

## Contents

- [Workflow or Chatflow](#workflow-or-chatflow): what only one of them has.
- [Example](#example)
- [Branches](#branches)
- [`placeholders.md`](placeholders.md): every `{{#…#}}` and `[§…§]` you can write in a text.
- [`steps/examples.md`](steps/examples.md): short examples of the other common steps.
- [`steps/fields.md`](steps/fields.md): the fields and outputs of a step type.
- [`steps/logic.md`](steps/logic.md): which step does a job without code. Read it before you write a `code` step.
- [`steps/start.md`](steps/start.md): input variables, files, a webhook or a schedule.
- [`steps/repeat.md`](steps/repeat.md): an iteration or a loop.
- [`steps/remember.md`](steps/remember.md): keep values between messages.
- [`steps/human-input.md`](steps/human-input.md): wait for a person's decision.
- [`steps/tool.md`](steps/tool.md): add a tool step, or choose the account a step uses.

## Workflow or Chatflow

`app.mode` in `app.yaml` says which one the app is, and never changes. `difyctl get node_type` lists the types of both. All but these work in either:

|                       | Workflow (`workflow`)                                                 | Chatflow (`advanced-chat`)                                   |
| --------------------- | --------------------------------------------------------------------- | ------------------------------------------------------------ |
| Starts with           | `start`, or `trigger-webhook`, `trigger-schedule` or `trigger-plugin` | `start` only                                                 |
| Ends with             | `end`, with named outputs                                             | `answer`, with the reply; each branch can have its own       |
| The user's message    | none: use the variables of `start`                                    | `{{#sys.query#}}`, or `[sys, query]` in a selector           |
| Kept between messages | nothing                                                               | conversation variables, an LLM step's `memory`               |
| A new app             | empty                                                                 | `start` → `llm` (no model yet) → `answer` (`{{#llm.text#}}`) |

The check refuses a step type of the other kind. It does not notice `sys.query`, `sys.conversation_id`, `sys.dialogue_count` or a conversation variable in a Workflow, or `sys.timestamp` in a Chatflow: they give empty text, so look for them yourself.

## Example

Steps and connections are under `workflow.graph` in `app.yaml`. This Workflow runs as it is written here, once the model is one of yours:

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
      reasoning_format: separated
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

## Branches

An edge from a step with branches needs `sourceHandle`:

- if-else: the case's `case_id`, or `'false'` for else;
- question classifier: the class's `id`;
- human input: the `user_actions` id, or `__timeout`;
- a step with [`error_strategy: fail-branch`](steps/failure.md): `fail-branch` for the failure.

Give every branch an edge, including `'false'` and `__timeout`.
