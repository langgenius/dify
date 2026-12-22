# Plugins, models and credentials

## Find tools, models and knowledge bases

1. `difyctl get tool --query <service>` lists tools the workspace can use: built-in and plugin tools, workflows published as tools, API tools and MCP tools. Each row has `configured` and a ready `node_data`.
2. `difyctl get model --model-type llm` lists models across providers (`--provider <id>` for one). Use one whose `status` is `active`. Paste the row's `node_model` as the LLM node's `model` block; don't build it by hand.
3. For knowledge bases: `difyctl get knowledge_base --query <words>`. A knowledge-retrieval node needs a row's `node_data`.
4. Nothing fits: `difyctl get marketplace plugin --query <service> --category tool` (or `--category model`).
5. When building an app, rank the options by the tool rule in [build-workflow.md](build-workflow.md).

## Missing plugins after an import

1. `difyctl check console_app dependency --app-id <app_id>` lists what the app needs and lacks. Its hint is a ready `install.plugin` call with every missing marketplace plugin.
2. A plugin from a package file: install it as in Install a package file below. Plugins from GitHub can't be installed with difyctl; tell the human to install them in the console.

## Find and install

1. `difyctl get marketplace plugin --query <words>` searches the marketplace. Each hit has `identifier` (the versioned id to install) and `installed`. The best match is not always first: for a model provider, look for the official `langgenius/<provider>`.
2. Confirm with the human before installing. Then `difyctl install plugin --identifiers <identifier>`.
3. Install finishes in the background. Run the `describe.plugin.task` hint until `status` is `success` or `failed`. On `failed`, show the human each plugin's `message`. If `all_installed` is true there is no task; follow the provider hint.
4. On success the hint names the provider to set up: `describe.model_provider` or `describe.tool_provider`.

`get.plugin` lists installed plugins; `provides` gives their provider ids.

## Install a package file

For a `.difypkg` file the human gives you, also on a server without the marketplace: `difyctl install plugin --package <file>`. The server checks it as the console does: signature, install permission setting, size limit. Then follow steps 3 and 4 above.

## Credentials

Over MCP tools these steps fail for a plugin's provider: see Plugin providers in [`mcp.md`](mcp.md).

1. `difyctl describe model_provider --provider <id>` (or `describe tool_provider`) shows `credential_form` and the saved `credentials` (names only).
2. Never ask for a value in the chat, invent one, print one, or write one into the working folder. The human enters the values in the Dify console: `<server>/integrations/model-provider` for models, `<server>/integrations/tools/built-in` for tools. If a plugin for your agent has its own hidden-input script for this, use that instead. Then run step 1 again to confirm they are saved.
3. When the human already keeps the values in an environment variable or a file they name, you can pass them without showing them: `difyctl create model_provider credential --provider <id> --credentials @-` (for tools, `difyctl create tool_provider credential --provider <id> --credentials @-`), then write the JSON object to stdin.
4. Rejected (model 422, tool 400): nothing saved; show the message and ask the human to correct the value.
5. Model providers only: if a credential is already active, the hint offers `set` to replace it. `active: false` with no hint means the model has saved credentials but none in use: ask the human to pick one in the console.
6. A tool provider whose `credential_types` lacks `api-key` uses OAuth. Ask the human to authorize it in the console.

Self-hosted or OpenAI-compatible models: `create model credential` with `--provider <id>`, `--model`, `--model-type` and `--credentials @-`.

## Remove

Only when the human asks: `delete.plugin`. Removing a plugin breaks apps that use it; say so first. Uninstalling also deletes the plugin's saved credentials.
