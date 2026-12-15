---
name: new-app
description: 'Turn a plain-language description into a working, tested Dify app (Workflow or Chatflow) in the user''s workspace, end to end and without opening the Dify console: spec, build, import, draft tests, then publish, web app link and API key on the user''s yes. Works on Dify Cloud and self-hosted. Use when the user runs /dify:new-app, or asks to build, create or prototype an AI app, chatbot, agent, RAG / knowledge-base Q&A, or automation workflow on Dify.'
argument-hint: '<what the app should do>'
---

# Build a new Dify app, end to end

**In Codex**, read [`../setup/references/codex.md`](../setup/references/codex.md) first: it says how to find the plugin folder and what differs. In Claude Code, skip it.

Goal: the user describes what they need and ends up with a Dify app that is built in their workspace, has passed real test cases, and, on their yes, is published with a web link and an API key. The user never has to open the Dify console.

The user's request: $ARGUMENTS

Talk to the user in the language of their latest request, from the first reply to the last: questions, tables, spec and plan summaries, status lines and error reports. These instructions, the `difyctl` skill and the command output are in English; that is not a reason to switch. Nor is a refused or blocked command, a permission prompt, or an error message in English: after one, check the language of the user's last message again and answer in it.

## 0. Connection

Use the connection the `setup` skill made in this session. If there is none yet, run the `setup` skill first, then come back; if the user has no Dify at all, it explains how to get one. Before writing the spec, check that the workspace has an active LLM as in `${CLAUDE_PLUGIN_ROOT}/skills/setup/references/models.md`; if it has none, say so and help the user add one first. Building without a connection gives a worse app, because only a signed-in session can see the workspace's models, plugins and knowledge bases.

If there can be no connection (the server has no official API, `path` is `upgrade` in `detect`, or the user will not sign in), follow **Offline: app.yml only** below.

**If the sign-in stops working partway** (`auth_expired`, `not_logged_in` or HTTP 401 from any command), stop there. Do not retry with another account, token or workspace, and do not report it as a network or permission problem. Tell the user their Dify sign-in has expired, run the `setup` skill to sign in again to the same server, then continue from the step that failed: the spec, plan and files in the app folder are kept. A `403` or `access_denied` is a permission, plan or access setting, not the sign-in: report it as it is (the cases below say how).

**App name:** propose a short English name (for example `feedback-sentiment`) even when the user writes in another language, and put the native-language title in the description. Dify turns the app name into the tool name when the app is later connected through MCP (`/dify:connect-app`), and non-Latin characters become underscores there.

Below, `dify_api` means `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/dify_api.py"`. On Windows use the Python command the `setup` skill found (`py -3` where `python3` is missing).

## Build with difyctl

Follow the `difyctl` skill's `references/build-workflow.md` (spec, plan, build, hand over, each with a human gate). Build the whole app the user asked for, whatever its size: do not cap the number of questions, requirements, acceptance cases, nodes or slices, and do not trim the scope or put parts off unless the user asks. The workflow's rules win over anything here, except the small-app shortcut below.

**Small app, one gate for spec and plan.** When the app is small (one start form, at most about five nodes, and no tool, knowledge base, branch or loop the user has to choose), show the spec and the plan together and ask one yes for both, then build it as one slice. Say that you are doing this. Everything after stays: the checks, the draft tests on every case, and publishing only on the user's yes. If the user changes the design, or the app turns out bigger, go back to separate gates.

**YAML without PyYAML.** `validate_dsl.py` reads YAML with PyYAML or, without it, with Ruby (macOS has it). Do the same when you convert YAML yourself, for example a draft export to JSON: `ruby -ryaml -rjson -e 'puts JSON.pretty_generate(YAML.load(STDIN.read))' < app.yml`. If neither is there, ask before `python3 -m pip install --user pyyaml`.

A Workflow test or run that finishes normally reports `status: ended` (not `succeeded`), and a Workflow has no `answer`: read its `outputs`.

**Check for the console's "Invalid variable" errors too.** difyctl's two checks (`check console_app dsl` and `check console_app release`) and the draft tests do not look for them, so all three can pass while the Dify console lists errors and refuses to publish. Run this on `app.yml` before every import, and on a fresh export of the draft before you ask to publish; fix every error first:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/validate_dsl.py" difyctl/<app-slug>/app.yml
```

Never say the app is ready to publish on `check console_app release` alone. The common cause is structured output: in an LLM node write `structured_output_enabled: true`, not the `structured_output_switch_on` that `difyctl describe node_type` shows. The server accepts both, but the console only reads the first.

If creating the app fails with `access_denied` and the message says the number of apps has reached the limit of the subscription, the workspace is full. It is not a sign-in or role problem, although the hint says permission denied. Stop, tell the user how many apps the workspace has (`total` in `difyctl get console_app --json`) and that difyctl cannot show the plan's limit: a workspace can hold more apps than its plan now allows (the free Sandbox plan allows 5), so deleting one or two may not be enough. Send them to the plan page in Dify to check the limit before they delete anything. Then let them choose: delete an app they no longer need in Dify, upgrade the plan, or use another workspace they belong to. Never delete an app or switch workspace on your own. Keep the spec and plan, and continue from creating the app once there is room.

When you test one node, the key that overrides an input depends on the node type. An LLM node takes the variable reference (`"#start.feedback#"`); a Code node takes its own input variable name (`"text"`); Knowledge Retrieval and Parameter Extractor take `"query"`. With the wrong key the run still says `succeeded` but silently reuses the last draft run's values. So check that the result's inputs show the value you sent before you count the test; if they do not, try the other form. If the result does not show its inputs, send a distinctive value whose effect you can see in the output. If you cannot prove the override worked, call the test inconclusive. Repeat only tests without side effects.

Two Chatflow problems that pass every check and only show up from the second turn (seen on Dify 1.20), so design around them in the plan and always test with at least two turns in one conversation:

- A `number` conversation variable that a node writes an integer to can fail the whole next turn with `not supported value type integer`. Store it as a `string` and convert it in a Code node.
- A Question Classifier can run without the conversation history even with memory on, so a bare answer to a follow-up question ("order B20001") gets the wrong class. Keep what the app is waiting for in a conversation variable and put it in the classifier's instruction.

A tool node can also hide a failure: some plugins catch the error themselves and return it as normal text with status `succeeded`, so the node's failure branch never runs (Tavily Search does this). When the app has a requirement for a failing tool, make the tool fail for real in a draft run (for example with an invalid setting, restored right after) and check what the user would see. A wired failure branch is not proof.

A fix for a server error is still a change to the plan. If it changes a node, a variable or its type, ask before you build it, as `build-workflow.md` says, even when the app's behavior stays the same.

After hand over, on the user's yes to go live: publish and turn on the web app with the operations `difyctl help publish` and `difyctl help web app` find.

**Dify Enterprise only** (`edition` is `ENTERPRISE` in `detect`): right after publishing, before the smoke test, settle who may open the app. A new app can start as `private` with nobody on its list, and then even its owner is refused: `difyctl run` fails with `access_denied` and `user_not_allowed_for_private_app`. That is the app's access setting, not a sign-in or role problem, and the publish itself worked. Read the current setting with `difyctl describe webapp_access --app-id <app_id> --json`, tell the user what it is, and ask who should have access:

- **All members** (everyone on this Dify server, not only this workspace; say so): on their pick, run `difyctl set webapp_access --app-id <app_id> --access-mode private_all --json`. Warn them first that difyctl cannot undo this: going back to `private` is refused (`webapp_access_mode_console_only`) and has to be done in the Dify console.
- **Only me, or specific people or groups**: the app stays `private`, and the list can only be edited in the Dify console, not with difyctl. Give them the app's link and ask them to add themselves, plus anyone else, to the web app's access list, and to say when it is done. Without themselves on the list, the smoke test fails.

Mention `sso_verified` or `public` only if they ask for people outside the workspace. Read the setting again afterwards and report it. Never change it without their pick.

For a published smoke test use `difyctl run console_app <mode>` with the confirmed workspace.

For an API key, look for one with `difyctl help api key`. If it finds one and it would print the key, give the user that command to run in their own terminal, piped into `dify_api key set <app-slug> --base-url <api-base> --stdin`, so the key never reaches the chat (`--stdin` makes it read the key from the pipe; without it the command asks for the key and refuses a pipe). If the catalog has none, say so plainly, then give the user the page to create one: open `<server>/app/<app_id>/access-point` (Dify 1.20 and later; on older servers `<server>/app/<app_id>/overview`), where the **Service API** card has the **API Key** button. Write the link out with the real server and app id (Dify Cloud: `https://cloud.dify.ai`); do not guess other paths such as `/develop`, which return 404. Have them save it in their own terminal with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/dify_api.py" key set <app-slug> --base-url <api-base>`. Never ask for the key in the chat. `<api-base>` is `https://api.dify.ai/v1` for Dify Cloud (not the console's address) and `<server>/v1` for a self-hosted server; add `--workspace-id <id>` so the key stays tied to this workspace. Then test through the API with `dify_api app test <app-slug> <cases.json>`.

## Offline: app.yml only

Without a connection nothing can be imported or tested, so the result is a checked file for the user to import.

1. **Spec.** Restate the request, ask for whatever is missing, one question at a time, and pick Workflow or Chatflow with one line on why. Write `dify-apps/<app-slug>/spec.md` (goal, mode, requirements R1.., acceptance cases that cover every requirement and the edge cases that matter) and `cases.json` (format in the `test-app` skill). Cover the whole request; do not trim the scope unless the user asks. Get a yes.
2. **Build.** Copy the matching template from this skill's `templates/` (`workflow-llm.yml` or `chatflow-llm.yml`) to `dify-apps/<app-slug>/app.yml` and build on it with the node recipes in [`references/dsl-format.md`](references/dsl-format.md). Keep the template's default model and use only node types the reference covers; list anything else (tool, HTTP request, classifier, iteration) as a follow-up. Check it until it prints OK (it needs PyYAML or Ruby, which macOS has; if it reports neither, ask before `python3 -m pip install --user pyyaml`):

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/validate_dsl.py" dify-apps/<app-slug>/app.yml
   ```
3. **Hand over.** Tell the user plainly: import it in Dify (Studio → Create app → Import DSL file), pick a model in each LLM node, then run the cases from `spec.md`. If their server lacked the official API, repeat in one line what `detect` said about upgrading. Offer to finish the job (import, test, publish) once they can sign in.

## Close

Summarize in the user's language: app name, mode, app id, the web link and API alias if made, the test results, and how to change it later ("tell me what to change; I will update the draft, test it, and ask before publishing again"). Offer `/dify:connect-app` to call the app from Claude Code.

Never publish, delete, or change access without the user's explicit yes.
