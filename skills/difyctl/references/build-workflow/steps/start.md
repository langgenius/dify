# How a run starts

## Contents

- [Variables](#variables)
- [Webhook](#webhook)
- [Schedule](#schedule)
- [Testing and running triggers](../../operations/trigger.md)

## Variables

A `start` step lists what the caller fills in. `type` is `text-input`, `paragraph`, `number`, `select` or `checkbox`, or a file:

```yaml
variables:
  - { variable: ticket, label: Ticket, type: paragraph, required: true }
  - variable: policy
    label: Policy
    type: file
    required: true
    allowed_file_types: [document]
    allowed_file_upload_methods: [local_file]
```

`file-list` takes several files. A `document-extractor` step turns a file into text.

The greeting of a Chatflow is `workflow.features.opening_statement`.

## Webhook

```yaml
- id: webhook
  data:
    type: trigger-webhook
    title: Alert call
    method: post
    content_type: application/json
    body:
      - { name: service, type: string, required: true }
      - { name: level, type: number, required: true }
```

Later steps read a field as `{{#webhook.service#}}`, and the whole call as `_webhook_raw`. The caller gets a fixed answer at once, never the result of the run.

## Schedule

```yaml
- id: schedule
  data:
    type: trigger-schedule
    title: Weekdays 08:30
    mode: cron
    cron_expression: 30 8 * * 1-5
    timezone: Europe/Berlin
```

Always write the `timezone`; it is UTC otherwise.
