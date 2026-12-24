# When a step can fail

## Contents

- [Choose what happens](#choose-what-happens)
- [Retries](#retries)

## Choose what happens

A failure ends the run, unless an LLM, HTTP, tool or code step has an `error_strategy`.

- `fail-branch`: add a second edge with `sourceHandle: fail-branch`; the normal edge needs no `sourceHandle`. Both may lead to the same step, where the outputs of the failed step are empty.
- `default-value`: the run goes on with the values you give:

  ```yaml
  error_strategy: default-value
  default_value: [{ key: text, type: string, value: No answer }]
  ```

Test it once with something that really fails, such as an address that does not exist.

## Retries

An HTTP step first tries again, 3 times by default. `retry_config: { retry_enabled: false }` stops that; then also set an `error_strategy`, or an answer such as 500 counts as a success. Turn it off when calling twice does harm, such as sending an order.
