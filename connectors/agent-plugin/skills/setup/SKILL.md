---
name: setup
description: "Connect Claude Code or Codex to a Dify workspace (Dify Cloud or self-hosted) through difyctl, Dify's official CLI: installs the tested difyctl, checks the server has the official API, and signs in with a browser approval. Use when the user runs /dify:setup, asks to connect, log in to, or switch Dify accounts (to sign out, use the logout skill), or when any Dify task finds no working connection."
argument-hint: '[server-url]'
---

# Connect to Dify

**In Codex**, read [`references/codex.md`](references/codex.md) first: it says how to find the plugin folder and what differs. In Claude Code, skip it.

Talk to the user in the language of their latest request, from the first reply to the last: questions, tables, summaries, status lines and error reports. These instructions and the command output are in English; that is not a reason to switch. Nor is a refused or blocked command, a permission prompt, or an error message in English: after one, check the language of the user's last message again and answer in it.

Goal: the user is signed in and has a workspace selected, without opening the Dify console.

Keep each message short: what you did, what they need to do. Below, `server` means `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/dify_server.py"` and `difyctl_setup` means `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/difyctl_setup.py"`.

**Python command.** On macOS and Linux it is `python3`. On Windows `python3` is often missing or opens the Microsoft Store: before the first command, run `python3 --version`, and if that fails try `py -3 --version`, then `python --version`. Use the first one that prints Python 3.8 or later in place of `python3` in every command of every Dify skill this session. If none does, ask the user to install Python 3 from <https://www.python.org/downloads/> (tick "Add python.exe to PATH") and open a new Claude Code session.

## 0. Where is this running?

```bash
server where
```

If `remote` is true, stop here. Tell the user in one or two short sentences, in their language, that this plugin does not work in a cloud session, and that they should switch the session's environment to **Local** in the Claude app (or run Claude Code on their own computer) and run `/dify:setup` there. Do not run any other step, install anything, or ask them to sign in.

## 1. Server

If the user passed a URL (`$ARGUMENTS`), use it. Otherwise ask which Dify they use: **Dify Cloud** (`https://cloud.dify.ai`), their own server (the URL they open Dify at), or **none yet**. Never guess a self-hosted URL.

If they have no Dify yet, say so plainly and offer three ways forward, then wait for their pick:

1. **Dify Cloud** (quickest): sign up free at <https://cloud.dify.ai>, with any email or a Google / GitHub account, then come back and continue here with `https://cloud.dify.ai`. New accounts include trial model credits.
2. **Self-host with Docker**: follow <https://docs.dify.ai/getting-started/install-self-hosted> (needs Docker; about 10 minutes): clone `langgenius/dify`, then in `docker/` run `cp .env.example .env` and `docker compose up -d`. They open `http://localhost/install` to create the admin account and add a model provider key, then come back with that URL. Dify 1.20 and later have the official API on by default; on 1.19 add `OPENAPI_ENABLED=true` to `docker/.env` and run `docker compose up -d`.
3. **No account for now**: the `new-app` skill can still write a checked `app.yml` to import later; it cannot test or publish it.

## 2. Detect

```bash
server detect <server>
```

Read `path`:

- `difyctl`: the server has the official API (Dify Cloud; self-hosted and Enterprise 1.20 or later, where it is on by default; 1.19 servers that set `OPENAPI_ENABLED=true`). Go on to **Sign in**.
- `upgrade`: a Dify answered, but without the official API (self-hosted 1.19 or older without `OPENAPI_ENABLED`, or a server that turned it off). The plugin cannot sign in to it. Tell the user in their language what `next` says: upgrade to 1.20 or later, or on 1.19 have the admin add `OPENAPI_ENABLED=true` to `docker/.env` and run `docker compose up -d`, then run `/dify:setup` again. Until then `/dify:new-app` can still write a checked `app.yml` for them to import by hand. Stop here.
- `null`: nothing answered as Dify at that URL. Tell the user what you tried, ask them to check the address (open it in the browser: it should show the Dify sign-in page; for self-hosted, make sure the server or Docker is running), and offer the three options above if they turn out not to have a Dify yet.

## Sign in

1. `difyctl_setup status`. The plugin is tested with one difyctl release, `pinned`. If `installed` is false, or `skill_install_supported` is false, or `version` is older than `pinned`, ask to install, then run `difyctl_setup install` (a Bash timeout of 5 minutes: it downloads about 80 MB). It downloads that release for this computer from Dify's GitHub releases, checks its SHA-256 and installs it to `install_dir` (`~/.local/bin`, or `%LOCALAPPDATA%\difyctl\bin` on Windows). A newer `version` than `pinned` is fine; leave it. After installing, read the result: if `shadowed_by` is set, an older difyctl comes first on PATH; tell the user where it is and let them remove it. If `on_path` is false, call difyctl by its full `path` in every command this session, and give the user the `path_hint` line once. If the download fails, say what failed (no network, a proxy, GitHub blocked) and stop; never install difyctl from anywhere else.

   Do not run `difyctl install skills`: this plugin already ships the same skill as `dify:difyctl`, and a second copy in `~/.claude/skills` would load twice.

2. If `env_server_mismatch` is true, stop. Have the user select the intended environment in their shell. A new login cannot override conflicting environment credentials. If `env_token` from `detect` is true, the user has set `DIFY_SERVER` and `DIFY_TOKEN` in their shell (for CI or a headless machine). difyctl uses them and needs no login: run `difyctl get workspace --json` to confirm (a token has no workspace selected yet, so `describe workspace` cannot answer unless `DIFY_WORKSPACE_ID` is set), then go to item 4 of this list (pick a workspace). Never ask the user to paste a token into the chat; they set it in their own shell before starting Claude Code. On Dify 1.20 or later the token is a personal access token the user creates on their **Account** page in Dify, scoped to the workspaces they want; offer this when the user prefers it to a browser approval, or on a headless machine.

   Otherwise run `difyctl login --resume --json`. If it prints an `email` and its `server` is this server, check that the sign-in still works with `difyctl get workspace --json`: if that lists workspaces, skip to item 4 of this list. If it fails with `auth_expired`, or `server` is a different one, go on to item 3. When `server` is different, first tell the user that signing in here replaces that sign-in, and get a yes.

3. `difyctl login --server <server> --no-browser --no-wait --json`. For a server at an `http://` address (a Dify on the user's own computer or network) add `--insecure`, here and on the `--resume` below; difyctl refuses plain http without it. Pass the printed `verification_uri` through `server device-url <server> <verification_uri>` and give the user its `url` (never the raw one: under Docker the server often prints an internal address such as `http://127.0.0.1:3000/device`) and the `user_code`. If `rewritten` is true, add one line: the server's `CONSOLE_WEB_URL` should be set to the address they open Dify at. Tell them the code works for 15 minutes (`expires_in` is in seconds), then ask them to approve and reply "done", and **end your turn**. Then run `difyctl login --resume --json` once. `status: pending` means not yet approved: say so and end the turn again. `auth_expired` with a message like `code expired before authorization` means the code ran out before they approved it, not that an earlier sign-in expired: say that in one line and run this item again for a new link and code, without asking. Add `--no-keyring` on machines without a lasting keychain (containers, remote boxes).
4. `difyctl get workspace --json`. Reuse the intended workspace when already selected. For a temporary selection pass `DIFY_WORKSPACE_ID=<id>` on each command, including model checks. Only run `difyctl use workspace <id> --json` for a requested persistent change. Verify the id with `difyctl describe workspace --json` before writing. Stop on an ambiguous target or a failed check.

The `difyctl` skill's `references/setup.md` has the details.

## Signing out

Follow the `logout` skill: it says what signing out affects and waits for the user's yes before it runs `difyctl logout`.

Each `DIFY_CONFIG_DIR` holds its own sign-in, shared by every difyctl that uses that folder. A new sign-in replaces the one in the same folder; a sign-in from another folder leaves it alone. For a different workspace, pass `DIFY_WORKSPACE_ID=<id>` on each command instead of signing in again. Older Dify servers keep one difyctl sign-in per account and computer: there, signing in again to the same server, even from a different `DIFY_CONFIG_DIR`, ends the earlier one, which then fails with `auth_expired`.

To switch server or account, sign out and run this skill again.

## 3. Check for a model

Check that the workspace has at least one active LLM, following [`references/models.md`](references/models.md). If it has none, tell the user and help them add one before handing off; do not leave them to find out when the first app fails.

## 4. Confirm and hand off

Tell the user in two or three lines: server, account, workspace, and the next step: "Tell me what app you need, or run `/dify:new-app <what it should do>`." If they already said what to build, go straight to the `new-app` skill.
