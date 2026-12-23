# No model in the workspace

`${CLAUDE_PLUGIN_ROOT}` is not filled in inside this file. It means the plugin folder, the one that holds `skills/` and `scripts/`: use its absolute path, as in the skill that sent you here.

Every Dify app needs at least one active LLM. A new self-hosted server has none, and a Cloud workspace can run out of trial credits. Check before building, and if there is none, tell the user plainly instead of continuing.

## Check

`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/model_status.py"`. It reads every page of `difyctl get model` (a workspace can list dozens of models; one page is not enough) and prints `active_count`. Ready means `active_count` > 0. If `complete` is false, say the check may be incomplete instead of claiming there is no model.

## Tell the user

Say in two or three lines: the workspace has no model set up yet, so apps can't run; Dify needs a model provider and that provider's API key; the key is entered once and stays in their Dify. Then ask which provider they have a key for, and list the common ones: OpenAI, Anthropic, Google Gemini, DeepSeek, Tongyi (Qwen), Zhipu, Moonshot, Azure OpenAI, or a self-hosted / OpenAI-compatible endpoint (Ollama, vLLM). Cloud users who still have trial credits can skip this.

**Never ask for the key in the chat**, and never put it in a file in the working folder.

## Set it up

1. Find and install the provider's plugin, and read its `credential_form`, as the `difyctl` skill's `${CLAUDE_PLUGIN_ROOT}/skills/difyctl/references/plugins.md` says. Show the user the plugin (name, author, `plugin_id`) and install it only on their yes.
2. For the key, use this plugin's script instead of the console. Give the user this command to run **in their own terminal**. It asks for each field without showing what they type and sends it straight to difyctl:

   ```bash
   python3 "<plugin root>/scripts/set_model_key.py" --workspace <workspace id> --provider <provider id> --secret <secret field> [--secret <field>] [--plain <non-secret field>]
   ```

   `--workspace` is the id of the workspace you checked above (the one `difyctl describe workspace --json` showed, or the `DIFY_WORKSPACE_ID` you passed). It is required: the user's terminal does not have the `DIFY_WORKSPACE_ID` you used, so without it the key could go to another workspace. The script shows the workspace id before it asks for the key. Use `--secret` for fields of type `secret-input` and `--plain` for the rest (for example a base URL). Only required fields are needed. Write out the full command with the real plugin path, and on Windows the Python command that works there (`py -3`). Ask them to reply "done".

3. Check again with `model_status.py`. If the key was rejected, the script printed the server's message; ask them to run it again.

## If the script fails

Give the user the page to open: `<server>/integrations/model-provider` (older Dify versions: avatar menu → **Settings** → **Model Provider**). There they install the provider and paste the key. The key never passes through Claude. Ask them to reply "done", then check again.

Then continue where you were.
