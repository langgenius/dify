# Tool steps and accounts

## Contents

- [Tool step](#tool-step)
- [Choose the account of a step](#choose-the-account-of-a-step)

## Tool step

```bash
difyctl describe tool --provider <provider> --name <tool> --json
```

- Copy the answer's `step` into the step's `data`. Fill every `null`; where your value reads a variable, change its `type` too. Keep the inputs you need and leave out the rest.
- Every value is `{type, value}`: `{type: constant, value: 5}`, `{type: mixed, value: "{{#node_id.var#}}"}`, or `{type: variable, value: [node_id, var]}`.
- **Read the tool's output in a test, not only the status.** Some tools return their own error, such as a refused API key, as normal text. The step then says `succeeded`, its `fail-branch` never runs, and the release check says ready.

## Choose the account of a step

A tool step uses the workspace's default credential. A plugin trigger step has no subscription until you choose one. To choose, after the step is imported:

```bash
difyctl set console_app credential --app-id <app_id> --node-id <step id> --credential-id <id from describe tool_provider>
difyctl set console_app subscription --app-id <app_id> --node-id <step id> --subscription-id <id from get trigger_provider subscription>
```

- Ask the human when there is more than one. A later import keeps the choice.
- A tool inside an Agent's settings, or a step where each user connects their own account, is set up by a person in Dify.
