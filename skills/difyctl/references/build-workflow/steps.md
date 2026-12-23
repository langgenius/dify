# Steps and connections

## Contents

- [Example](#example)
- [Branches](#branches)
- [`steps/fields.md`](steps/fields.md): the fields and outputs of a step type.
- [`steps/logic.md`](steps/logic.md): which step does a job without code. Read it before you write a `code` step.
- [`steps/tool.md`](steps/tool.md): add a tool step, or choose the account a step uses.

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

## Branches

An edge from a step with branches needs `sourceHandle`:

- if-else: the case's `case_id`, or `'false'` for else;
- question classifier: the class's `id`;
- human input: the `user_actions` id, or `__timeout`;
- a step with `error_strategy: fail-branch`: `fail-branch` for the failure.

Give every branch an edge, including `'false'` and `__timeout`.
