# Remember across messages

## Contents

- [Conversation variables](#conversation-variables): only in a Chatflow.
- [Change a variable](#change-a-variable)
- [A pattern that works](#a-pattern-that-works)

## Conversation variables

They are in `app.yaml` under `workflow`:

```yaml
conversation_variables:
  - { name: destination, value_type: string, value: unknown, description: Where the trip goes }
```

- `value` is what a new conversation starts with.
- Read one as `{{#conversation.destination#}}`, or `[conversation, destination]` in a selector.
- Keep the `name`: a running conversation finds what it remembers by the variable's id, and the server finds the id by the name. Renaming one loses what it held.

## Change a variable

```yaml
- id: remember
  data:
    type: assigner
    version: '2'
    title: Remember
    items:
      - variable_selector: [conversation, destination]
        operation: over-write
        input_type: variable
        value: [new_destination, output]
```

With `input_type: variable`, `value` is a selector. With `input_type: constant`, use `operation: set` and write the value itself. Other operations are `clear`, `append`, `extend`, `+=` and `-=`. Later steps of the same run see the new value.

## A pattern that works

1. A `parameter-extractor` reads only what this message states or changes.
2. A `template-transform` for each variable keeps the old value when nothing new came: `{{ new if new else old }}`.
3. The assigner writes the result.

Test it with several messages in one conversation, passing the first answer's `conversation_id`, and with a second conversation that must know nothing.
