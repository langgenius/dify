---
name: knowledge
description: 'Create and fill a Dify knowledge base from local files (Markdown, text, PDF, Word and more) and test what it retrieves, through Dify''s Knowledge API. Works on Dify Cloud and self-hosted. Use when the user runs /dify:knowledge, or wants to upload docs to Dify, build a RAG knowledge base, or check retrieval quality.'
argument-hint: '[folder or files]'
---

# Build a Dify knowledge base from local files

**In Codex**, read [`../setup/references/codex.md`](../setup/references/codex.md) first: it says how to find the plugin folder and what differs. In Claude Code, skip it.

Talk to the user in the language of their latest request, from the first reply to the last: questions, tables, summaries, status lines and error reports. These instructions and the command output are in English; that is not a reason to switch. Nor is a refused or blocked command, a permission prompt, or an error message in English: after one, check the language of the user's last message again and answer in it.

The helper is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/dify_api.py"`, written below as `dify_api`. On Windows use the Python command the `setup` skill found (`py -3` where `python3` is missing), here and in the commands you give the user.

**If the sign-in stops working partway** (`auth_expired`, `not_logged_in` or HTTP 401 from difyctl), stop. Do not retry with another account, token or workspace, and do not report it as a network or permission problem. Tell the user their Dify sign-in has expired, run the `setup` skill to sign in again to the same server, then continue from the step that failed. A `401` from `dify_api` means the saved API key was revoked or belongs to another server: say so and have the user save a new one, as below. A `403` or `access_denied` is a permission, plan or access setting: report it as it is.

## 1. Key

Check `dify_api key list` for the intended API base and workspace. A saved alias may point to a different server. For Dify Cloud the API base is `https://api.dify.ai/v1`. For a self-hosted server use its configured service endpoint. Use a separate alias for each target. Preserve existing aliases. A manually entered workspace ID records the user's selection and cannot prove the key's scope.

For each `dify_api kb` command below append `--expect-base-url <api-base>` and, when the workspace is known, `--expect-workspace-id <id>`. Pass `--workspace-id <id>` when saving the key. For a legacy unbound alias, confirm the target before reuse. If the workspace cannot be verified, use a fresh alias bound to the intended workspace before writing. Never fall back to a different server because its key is available.

The Knowledge API uses one workspace-wide key (in Dify: open `<server>/datasets`, the Knowledge page, where the **Service API** card has the **API Key** button; write the link out with the real server, `https://cloud.dify.ai` for Dify Cloud. The key starts with `dataset-`). It can read and change every knowledge base in the workspace, so say that first. Have the user create it there and save it in their own terminal, never in the chat:

```bash
python3 "<plugin root>/scripts/dify_api.py" key set <alias>                     # Dify Cloud
python3 "<plugin root>/scripts/dify_api.py" key set <alias> --base-url https://<host>/v1
```

The command checks the key with the server before saving it. If the server refuses it, nothing is saved and the terminal says `Not saved`: ask the user to copy the whole key again (and check the server address), then run it again. Check with `dify_api key list` after they say it is done.

## 2. Pick or create the knowledge base

`dify_api kb list <alias>`. Reuse one if the user names it.

Before creating one, check for an embedding model. New knowledge bases use high-quality (embedding) indexing, and Dify refuses to create one when the workspace has no default embedding model, which is the normal state of a new workspace.

`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/model_status.py" --model-type text-embedding` lists active embedding models (not the default). Without a difyctl sign-in, ask the user which embedding model their workspace uses.

If there is no active embedding model, say so and follow `${CLAUDE_PLUGIN_ROOT}/skills/setup/references/models.md` to add a provider that has one (OpenAI's covers both chat and embeddings). Otherwise pick the first active one (prefer a `text-embedding-3-small`-class model), name it to the user, and pass it explicitly so a missing default does not matter:

```bash
dify_api kb create <alias> --name "<name>" --description "<what is in it>" \
  --embedding-model <model> --embedding-provider <provider>
```

## 3. Upload

Gather the files the user means. Show the list and the total size, and confirm before uploading: this sends their content to the Dify server. Skip secrets, `.env` files and anything that looks private unless they confirm.

```bash
dify_api kb add <alias> <dataset_id> docs/policy.md docs/faq.md docs/handbook.pdf
```

`.txt` and `.md` go up as text, other types as files. Dify's automatic chunking keeps a short file (around 1 KB) as one chunk, so retrieval then matches whole documents. For short FAQ or Markdown files with headings, split at the headings instead: add `--chunk-separator "\n## " --chunk-size 500` (`--chunk-size` is in tokens, 50 to 4000, and the command refuses anything else before uploading; any `--chunk-*` option switches to custom chunking; `--chunk-overlap N` shares N tokens between neighbouring chunks). Then poll each batch until `indexing_status` is `completed` (or `error`), waiting a few seconds between checks:

```bash
dify_api kb status <alias> <dataset_id> <batch>
```

## 4. Test retrieval

Write 3 to 5 questions a real user would ask, and run each:

```bash
dify_api kb retrieve <alias> <dataset_id> --query "<question>" --top-k 4
```

For each, say whether the right document came back and how strong the score is. Weak results usually mean the answer is not in the files, or the chunks are too large: upload again into a new knowledge base with `--chunk-separator`.

**Rate limit.** Dify Cloud plans cap Knowledge API requests per minute. A refusal says `rate limited` (`rate_limited: true`; Dify answers it with HTTP 403 `forbidden`, which looks like a bad key but is not). Wait about a minute and run it again; run the test questions one after another, not in a fast loop.

## 5. Use it

- In a new app: give the dataset id to the `new-app` skill (knowledge-retrieval node).
- In an existing app: add it in the app's knowledge-retrieval node or context settings.

## 6. Clean up (only when the user asks)

For a test, or when the user wants something removed. Every item needs their yes, and says first what goes with it.

- **A knowledge base**: `dify_api kb delete <alias> <dataset_id> --confirm-name "<its exact name>"`. It deletes the documents too, and any app that retrieves from it loses that knowledge. It refuses when the name does not match, so read it from `kb list` first.
- **A saved key on this computer**: `dify_api key remove <alias>`. The key still works in Dify until it is deleted there.
- **The Knowledge API key in Dify**: no command can delete it. Send the user to `<server>/datasets`, the **Service API** card, **API Key**, to delete it.
- **An app** made for the test: difyctl has no delete command for apps. Send the user to the app's page in Dify (`<server>/app/<app_id>/overview`, then the app menu, **Delete**); its API keys, web link and MCP URL stop working with it. Then `dify_api key remove <its alias>`.
- **A model provider** added for the test: `difyctl delete plugin --plugin-id <plugin_id> --json` uninstalls it from the workspace (every app using its models stops working, so check first).
- **The Claude Code connection** from `/dify:connect-app`: `claude mcp remove dify-<app-slug> --scope <scope>`.
