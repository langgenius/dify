---
name: test-app
description: 'Test a published Dify app through the public Service API: run acceptance cases, read failed runs and workflow logs, and suggest fixes. Works on Dify Cloud and self-hosted, with an app API key. Use when the user runs /dify:test-app, or asks to test, evaluate, debug or regression-check a published Dify app, or says a published app refuses a run or a visitor (access_denied, 403, "not allowed", a private web app on Dify Enterprise): read this skill before answering or changing the app''s access.'
argument-hint: '[key alias] [cases file]'
---

# Test a published Dify app

**In Codex**, read [`../setup/references/codex.md`](../setup/references/codex.md) first: it says how to find the plugin folder and what differs. In Claude Code, skip it.

Talk to the user in the language of their latest request, from the first reply to the last: questions, tables, summaries, status lines and error reports. These instructions and the command output are in English; that is not a reason to switch. Nor is a refused or blocked command, a permission prompt, or an error message in English: after one, check the language of the user's last message again and answer in it.

The helper is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/dify_api.py"` (standard library only). Every command prints JSON. Below it is written as `dify_api`. On Windows use the Python command the `setup` skill found (`py -3` where `python3` is missing), here and in the commands you give the user.

**If the sign-in stops working partway** (`auth_expired`, `not_logged_in` or HTTP 401 from difyctl), stop. Do not retry with another account, token or workspace, and do not report it as a network or permission problem. Tell the user their Dify sign-in has expired, run the `setup` skill to sign in again to the same server, then continue from the step that failed. A `401` from `dify_api` means the saved API key was revoked or belongs to another server: say so and have the user save a new one, as below. A `403` or `access_denied` is a permission, plan or access setting: report it as it is.

If difyctl is signed in to the user's server (see the `setup` skill), prefer its own run and test commands instead: they also reach drafts. This skill is for published apps reachable by API key, for example someone else's app or a server you are not signed in to.

## 0. The app refuses with `access_denied` (Dify Enterprise)

When a published app answers `access_denied` with `user_not_allowed_for_private_app`, to `difyctl run`, the API or the web app, no key and no test cases are needed: it is the app's web app access setting, not a sign-in or role problem. Read it with `difyctl describe webapp_access --app-id <app_id> --json` and explain:

- `private`: only the people and groups on the app's list may open it. A new app can start with an empty list, so even the owner is refused. The list is edited only in the Dify console, not with difyctl.
- `private_all`: every member of the **Dify server**, not only this workspace. Say so in those words. Warn before the user picks it that difyctl cannot set an app back to `private` (`webapp_access_mode_console_only`); only the console can.
- `sso_verified` and `public` open the app wider still; mention them only if the user asks for people outside the server's members.

Never change the setting without the user's pick.

## 1. Key

Check `dify_api key list` for the intended API base and workspace. A saved alias may point to a different server. For Dify Cloud the API base is `https://api.dify.ai/v1`. For a self-hosted server use its configured service endpoint. Use a separate alias for each target. Preserve existing aliases. A manually entered workspace ID records the user's selection and cannot prove the key's scope.

For each `dify_api app` command below append `--expect-base-url <api-base>` and, when the workspace is known, `--expect-workspace-id <id>`. Pass `--workspace-id <id>` when saving the key. For a legacy unbound alias, confirm the target before reuse. If the workspace cannot be verified, use a fresh alias bound to the intended workspace before writing. Never fall back to a different server because its key is available.

Run `dify_api key list`. If no alias fits, ask the user to create a key for the app (in Dify: open `<server>/app/<app_id>/access-point` (Dify 1.20 and later; on older servers `<server>/app/<app_id>/overview`), where the **Service API** card has the **API Key** button. Write the link out with the real server and app id (Dify Cloud: `https://cloud.dify.ai`); do not guess other paths such as `/develop`, which return 404) and save it **in their own terminal**, so the key never enters the chat:

```bash
python3 "<plugin root>/scripts/dify_api.py" key set <alias>                 # Dify Cloud
python3 "<plugin root>/scripts/dify_api.py" key set <alias> --base-url https://<host>/v1   # self-hosted
```

The command checks the key with the server before saving it. If the server refuses it, nothing is saved and the terminal says `Not saved`: ask the user to copy the whole key again (and check the server address), then run it again. Check with `dify_api key list` after they say it is done.

Print the expanded path for them (`echo "${CLAUDE_PLUGIN_ROOT}"`). It has to be a terminal window of their own: the command asks for the key with hidden input, which Claude Code's `!` prompt cannot do. Never ask them to paste a key into the chat; if they do, do not repeat it, and suggest they rotate it.

## 2. Learn the app

`dify_api app info <alias>` gives the mode and the input form. Chat apps (`chat`, `advanced-chat`, `agent-chat`) need `--query`; workflows take `--inputs`.

## 3. Cases

Use the acceptance cases from the app's `spec.md` when there is one (`dify-apps/<slug>/` or `difyctl/<slug>/`). Otherwise draft 3 to 6 with the user, including one edge case. Write them to `dify-apps/<slug>/cases.json`:

```json
[
  {
    "id": "A1",
    "inputs": { "feedback": "The machine leaks" },
    "expect": { "check": "exact", "output": "sentiment", "value": "负面" }
  },
  {
    "id": "A2",
    "query": "How long is the refund window?",
    "expect": { "check": "contains", "value": ["30"] }
  },
  {
    "id": "A3",
    "inputs": { "feedback": "ok I guess" },
    "expect": { "check": "judged", "rubric": "neutral, summary under 50 chars" }
  }
]
```

`output` names a workflow output field; chat apps check the answer text. `judged` cases come back as `needs_judgement`: grade them yourself against the rubric and show your reasoning.

## 4. Run

```bash
dify_api app test <alias> dify-apps/<slug>/cases.json
```

Report a table: case, verdict, and one line on why. Keep token and time figures if the user cares about cost or speed.

## 5. Debug failures

- Workflow: `dify_api app run-detail <alias> <workflow_run_id>` for status, outputs and error; `dify_api app logs <alias> --status failed` for recent failures from any caller.
- Chat: look at `answer`, `error` and `retriever_resources` (which documents the knowledge base returned).
- Find the cause: prompt, missing input, model error, empty retrieval, wrong branch. Propose the smallest fix. If the app was built from a DSL in this folder, change the file, check it with `scripts/validate_dsl.py`, and re-import with difyctl, then run the cases again.

Never change or publish the user's app without their yes.
