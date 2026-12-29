# Credentials

## Contents

- [Set up a provider](#set-up-a-provider)
- [Self-hosted models](#self-hosted-models)

## Set up a provider

1. `difyctl describe model_provider --provider <id>` (or `describe tool_provider`) shows `credential_form` and the saved `credentials` (names only).
2. Never ask for a value in the chat, invent one, print one, or write one into the working folder. The human enters the values in the Dify console: page `/integrations/model-provider` for models, `/integrations/tools/built-in` for tools. The console can have another address than this server, so don't make a link from the server's address: name the page. If a plugin for your agent has its own hidden-input script for this, use that instead. Then run step 1 again to confirm they are saved.
3. When the human already keeps the values in an environment variable or a file they name, you can pass them without showing them: `difyctl create model_provider credential --provider <id> --credentials @-` (for tools, `difyctl create tool_provider credential --provider <id> --credentials @-`), then write the JSON object to stdin.
4. Rejected (model 422, tool 400): nothing saved; show the message and ask the human to correct the value.
5. Model providers only: if a credential is already active, the hint offers `set` to replace it. `active: false` with no hint means the model has saved credentials but none in use: ask the human to pick one in the console.
6. A tool provider whose `credential_types` lacks `api-key` uses OAuth. Ask the human to authorize it in the console.

## Self-hosted models

For self-hosted or OpenAI-compatible models, use `create model credential` with `--provider <id>`, `--model`, `--model-type` and `--credentials @-`.
