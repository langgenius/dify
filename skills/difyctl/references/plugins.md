# Plugins, tools and models

## Contents

- [Find tools, models and knowledge bases](#find-tools-models-and-knowledge-bases)
- [Missing plugins in an app](#missing-plugins-in-an-app)
- [Find and install](#find-and-install)
- [Remove](#remove)
- [`plugins/credentials.md`](plugins/credentials.md): a model or tool needs a key or an account.

## Find tools, models and knowledge bases

1. `difyctl get tool --query <service>` lists tools the workspace can use: built-in and plugin tools, workflows published as tools, API tools and MCP tools. Each row has `configured` (a key is saved; it may still be refused); `--brief` keeps the list short. `difyctl describe tool --provider <provider> --name <tool>` then gives one tool's inputs, outputs and a ready step.
2. `difyctl get model --model-type llm` lists models across providers (`--provider <id>` for one). Use one whose `status` is `active`. Paste the row's `node_model` as the LLM node's `model` block; don't build it by hand.
3. For knowledge bases: `difyctl get dataset --query <words>`. For a workflow, add `--for-workflow`: each row then has the `node_data` a knowledge-retrieval node needs. An Agent needs only the `id`. To make a new one, see [`create dataset`](operations/create-dataset.md).
4. Nothing fits: `difyctl get marketplace plugin --query <service> --category tool` (or `--category model`).
5. When building an app, rank the options by the tool rule in [build-workflow.md](build-workflow.md).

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

## Remove

Only when the human asks: `delete.plugin`. Removing a plugin breaks apps that use it; say so first. Uninstalling also deletes the plugin's saved credentials.
