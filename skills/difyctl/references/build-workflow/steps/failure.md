# When a step can fail

## Contents

- [Choose what happens](#choose-what-happens)
- [Retries](#retries)
- [A step that succeeds without doing its work](#a-step-that-succeeds-without-doing-its-work)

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

## A step that succeeds without doing its work

`succeeded` only means that the step ended. Any step that acts outside the app can answer a refusal as normal text: a wrong key, a missing right, a limit reached. Its `fail-branch` and `default-value` then never run, and the release check still says `ready`.

- In the test, do the exact action the app will do, and read what the step answered. A key that may read may still not write.
- When the next steps depend on the action, check for proof that it was done, such as the id or link that only a success returns, with an if/else step. Send everything else to the failure path. Don't look for error words: the next refusal is worded differently.
- An Agent can also report an action that its tool refused. Look at the tool's answer, not at what the Agent says about it.
