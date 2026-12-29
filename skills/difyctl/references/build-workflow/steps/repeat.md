# Do something for every item, or until it is right

## Contents

- [For every item: iteration](#for-every-item-iteration)
- [Until it is right: loop](#until-it-is-right-loop)

The steps inside have `parentId` with the id of the iteration or loop, and start at its start step. Connect them to each other, never to a step outside.

## For every item: iteration

```yaml
nodes:
  - id: each
    data:
      type: iteration
      title: Each invoice
      start_node_id: each_start
      iterator_selector: [extract, structured_output, invoices]
      output_selector: [line, output]
      error_handle_mode: terminated
  - { id: each_start, parentId: each, data: { type: iteration-start, title: Next } }
  - id: line
    parentId: each
    data:
      type: template-transform
      title: One line
      template: '{{ supplier }}: {{ amount }}'
      variables:
        - { variable: supplier, value_selector: [each, item, supplier] }
        - { variable: amount, value_selector: [each, item, amount] }
edges:
  - { source: extract, target: each }
  - { source: each_start, target: line }
  - { source: each, target: joined }
```

- `iterator_selector` is the list. Inside, `[each, item]` is the current item and `[each, index]` its number, from 0.
- `[each, output]` is the list of what `output_selector` gave for each item. When the steps inside branch, bring the branches together with a `variable-aggregator` and select that.

## Until it is right: loop

```yaml
nodes:
  - id: improve
    data:
      type: loop
      title: Improve the draft
      start_node_id: improve_start
      loop_count: 3
      loop_variables:
        [{ label: draft, var_type: string, value_type: variable, value: [writer, text] }]
      logical_operator: and
      break_conditions:
        [{ variable_selector: [improve, draft], comparison_operator: contains, value: DONE }]
  - { id: improve_start, parentId: improve, data: { type: loop-start, title: Next } }
```

- `loop_count` is the most turns it takes. It stops earlier when the `break_conditions` hold.
- Inside, read a loop variable as `[improve, draft]`, and change it with an [assigner](remember.md#change-a-variable). After the loop, the same selector gives its last value.
