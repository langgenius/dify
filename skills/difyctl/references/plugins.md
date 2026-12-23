# Plugins, models and credentials

## Find tools, models and knowledge bases

1. `difyctl get tool --query <service>` lists tools the workspace can use: built-in and plugin tools, workflows published as tools, API tools and MCP tools. Each row has `configured` (a key is saved; it may still be refused); `--brief` keeps the list short. `difyctl describe tool --provider <provider> --name <tool>` then gives one tool's inputs, outputs and a ready step.
2. `difyctl get model --model-type llm` lists models across providers (`--provider <id>` for one). Use one whose `status` is `active`. Paste the row's `node_model` as the LLM node's `model` block; don't build it by hand.
3. For knowledge bases: `difyctl get dataset --query <words>`. For a workflow, add `--for-workflow`: each row then has the `node_data` a knowledge-retrieval node needs. An Agent needs only the `id`. To make a new one, see [below](#make-a-knowledge-base).
4. Nothing fits: `difyctl get marketplace plugin --query <service> --category tool` (or `--category model`).
5. When building an app, rank the options by the tool rule in [build-workflow.md](build-workflow.md).

## Make a knowledge base

Do this when the plan says so. A knowledge base belongs to the workspace, not to one app.

```bash
difyctl create dataset --name "<name>" --indexing-technique <economy or high_quality> --json
difyctl create dataset_document --dataset-id <id> --name <name>.txt --text "<text>" --json
difyctl get dataset_document --dataset-id <id> --json
```

- `high_quality` finds text by meaning. It needs a default embedding model in the workspace, also when you name a model yourself; without one the server answers `Default model not found`. Only a person sets it, in Dify. `economy` finds text by keywords and needs no model. It can miss words that are in the text, and the step still says `succeeded` with an empty `result`: test it with several wordings. Ask the human which one.
- Indexing goes on in the background. Wait until the document's `display_status` is `available`.
- Then `difyctl get dataset --query <name> --for-workflow` has its `node_data`.

## Missing plugins in an app

1. Check or import the app's folder. A `plugin_missing` issue names the step or Agent and the plugin it lacks. The hint is a ready `install.plugin` call with every missing marketplace plugin.
2. The marketplace doesn't have it: ask the human for its `.difypkg` file or its GitHub release, then install it as [below](#find-and-install).

## Find and install

1. `difyctl get marketplace plugin --query <words>` searches the marketplace. Each hit has `identifier` (the versioned id to install) and `installed`. The best match is not always first: for a model provider, look for the official `langgenius/<provider>`.
2. Confirm with the human before installing. Then `difyctl install plugin --identifiers <identifier>`.
   - From a file: `difyctl install plugin package --package ./<name>.difypkg`.
   - From a public GitHub release: `difyctl install plugin github --repo <owner/name> --version <tag> --package <file>.difypkg`. The server downloads it.
   - The server may refuse a plugin that is not signed, or that is not from the marketplace. Tell the human; an admin sets that rule.
3. Install finishes in the background. Run the `describe.plugin.task` hint until `status` is `success` or `failed`. On `failed`, show the human each plugin's `message`. If `all_installed` is true there is no task; follow the provider hint.
4. On success the hint names the provider to set up: `describe.model_provider` or `describe.tool_provider`.

`get.plugin` lists installed plugins; `provides` gives their provider ids.

## Credentials

1. `difyctl describe model_provider --provider <id>` (or `describe tool_provider`) shows `credential_form` and the saved `credentials` (names only).
2. Never ask for a value in the chat, invent one, print one, or write one into the working folder. The human enters the values in the Dify console: `<server>/integrations/model-provider` for models, `<server>/integrations/tools/built-in` for tools. If a plugin for your agent has its own hidden-input script for this, use that instead. Then run step 1 again to confirm they are saved.
3. When the human already keeps the values in an environment variable or a file they name, you can pass them without showing them: `difyctl create model_provider credential --provider <id> --credentials @-` (for tools, `difyctl create tool_provider credential --provider <id> --credentials @-`), then write the JSON object to stdin.
4. Rejected (model 422, tool 400): nothing saved; show the message and ask the human to correct the value.
5. Model providers only: if a credential is already active, the hint offers `set` to replace it. `active: false` with no hint means the model has saved credentials but none in use: ask the human to pick one in the console.
6. A tool provider whose `credential_types` lacks `api-key` uses OAuth. Ask the human to authorize it in the console.

Self-hosted or OpenAI-compatible models: `create model credential` with `--provider <id>`, `--model`, `--model-type` and `--credentials @-`.

## Remove

Only when the human asks: `delete.plugin`. Removing a plugin breaks apps that use it; say so first. Uninstalling also deletes the plugin's saved credentials.
