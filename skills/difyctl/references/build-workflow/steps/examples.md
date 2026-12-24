# Examples of common steps

## Contents

- [How to use them](#how-to-use-them)
- [Read, extract and filter](#read-extract-and-filter)
- [Call an address or run code](#call-an-address-or-run-code)

## How to use them

Each example is a whole new step: the server fills in the rest. Copy one, and change its ids and values. The first page has [start, if-else, llm, template-transform, variable-aggregator and end](../steps.md#example); an `answer` step needs only `answer: '{{#reply.text#}}'`.

## Read, extract and filter

```yaml
- id: read_file
  data:
    type: document-extractor
    title: Read the file
    variable_selector: [start, contract]
- id: details
  data:
    type: parameter-extractor
    title: Get the order number
    model: { provider: <provider>, name: <model>, mode: chat, completion_params: {} }
    query: [start, ticket]
    instruction: Take the number as the customer wrote it.
    reasoning_mode: prompt
    parameters:
      - { name: order_number, type: string, description: The order number, required: true }
- id: urgent
  data:
    type: list-operator
    title: The first five urgent ones
    variable: [each, output]
    filter_by:
      enabled: true
      conditions: [{ comparison_operator: contains, value: urgent }]
    order_by: { enabled: false }
    limit: { enabled: true, size: 5 }
```

- A `document-extractor` given a list of files gives a list of texts.
- In a `list-operator`, a condition on a list of files also needs `key`, such as `type` or `size`. `order_by` takes `value: asc` or `desc`.

## Call an address or run code

```yaml
- id: send_order
  data:
    type: http-request
    title: Send the order
    method: post
    url: https://api.example.com/orders
    headers: 'Content-Type: application/json'
    body:
      type: json
      data: [{ type: text, value: '{"id": "{{#details.order_number#}}"}' }]
    retry_config: { retry_enabled: false }
- id: parse
  data:
    type: code
    title: Read the JSON answer
    variables: [{ variable: body, value_selector: [send_order, body] }]
    code: |
      import json

      def main(body: str) -> dict:
          return {"items": json.loads(body)["items"]}
    outputs: { items: { type: 'array[object]' } }
```

- `headers` and `params` are texts with one `name: value` on each line.
- A `form-data` body has one entry in `data` for each field: `{ type: text, key: name, value: Ana }`.
- `code` is Python; write `code_language: javascript` for JavaScript. `main` returns exactly the names in `outputs`.
