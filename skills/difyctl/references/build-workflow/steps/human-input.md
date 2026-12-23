# Ask a person in the middle of a run

## Contents

- [Example](#example)
- [Who gets it](#who-gets-it)
- [Test it](#test-it)

## Example

```yaml
- id: approve_booking
  data:
    type: human-input
    version: '2'
    title: Approve the booking
    recipients_spec: [{ type: initiator }]
    message_template: { subject: Approve a booking, body: 'Please decide: {{#url#}}' }
    debug_mode: { enabled: false, channels: [] }
    form_content: "Destination: {{#start.destination#}}\n\n{{#$output.note#}}"
    inputs: [{ type: paragraph, output_variable_name: note }]
    user_actions:
      - { id: approve, title: Approve, button_style: primary }
      - { id: reject, title: Reject, button_style: default }
    timeout: 1
    timeout_unit: day
```

- `{{#$output.note#}}` puts the field in the form. Later steps read it as `[approve_booking, note]`.
- Each action's `id` is a `sourceHandle`, and so is `__timeout`. Connect them all.
- Always write `version: '2'`.
- `timeout_unit` is `hour` or `day`, so a timeout can't be tested quickly. Tell the human that it was not tested.

## Who gets it

The plan must say who; ask the human. Every type can send messages to real people: `initiator` too, when the person who runs the app has a Dify account.

| `type`                   | Who                                                            |
| ------------------------ | -------------------------------------------------------------- |
| `initiator`              | the person who runs the app                                    |
| `onetime_email`          | the address in `email`                                         |
| `dynamic_email`          | the address that `selector` gives, such as `[start, approver]` |
| `contact`                | one contact, by `contact_id`; a person picks it in Dify        |
| `all_workspace_contacts` | every member of the workspace                                  |

An app that a trigger starts has no `initiator`.

## Test it

The step can't be tested alone. Run the whole draft: it pauses, and the answer's `hints` give the call that sends the form. Do it once for each action. After publishing, do it again on the live app, since the checks don't see whether the form reaches anyone.
