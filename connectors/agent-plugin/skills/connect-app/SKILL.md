---
name: connect-app
description: 'Use a published Dify app (Workflow, Chatflow or Agent) as a tool inside Claude Code or Codex, through the MCP server Dify gives every app. Works on Dify Cloud and self-hosted. Use when the user runs /dify:connect-app, or wants Claude Code or Codex to call, run or query one of their Dify apps, workflows, agents or knowledge-base Q&A bots.'
argument-hint: '[app name]'
---

# Connect a Dify app to Claude Code

**In Codex**, read [`../setup/references/codex.md`](../setup/references/codex.md) first: it says how to find the plugin folder and what differs. In Claude Code, skip it.

Talk to the user in the language of their latest request, from the first reply to the last: questions, tables, summaries, status lines and error reports. These instructions and the command output are in English; that is not a reason to switch. Nor is a refused or blocked command, a permission prompt, or an error message in English: after one, check the language of the user's last message again and answer in it.

Goal: one of the user's Dify apps becomes a tool Claude can call in this and later sessions. Typical uses: ask the company knowledge-base bot, run a review or extraction workflow on files in the repo, trigger an internal automation.

Every Dify app can be published as an MCP server (streamable HTTP). Its URL looks like `https://<dify-api-host>/mcp/server/<code>/mcp`. The URL itself grants access to the app, so treat it like a password.

## 1. Get the URL

The app's own MCP Server URL is the only way this skill connects an app. Neither difyctl nor the plugin's scripts can read that URL, and you cannot enable the MCP Server card for the user: the user copies it from the Dify console. If the user is not there to do it, or cannot find the card, stop here and tell them the steps below. Do not build a substitute: no script, adapter or local MCP server of your own that calls the app through difyctl, the console or an API key, and no `mcp add` of anything other than the Dify URL. A substitute runs on the user's personal sign-in, breaks when that sign-in ends, and carries a tool description you made up instead of the one the app's owner wrote.

The URL never goes through the chat. If the user pastes one anyway, do not repeat it, use it once for step 2, and suggest they regenerate it on the MCP Server card afterwards, because chat history keeps it.

Tell them how to get one:

1. Open the app in Dify. It must be **published**.
2. Open **Access Point** in the app's left menu (Dify 1.20; on servers without that page, look on the app's **Overview** page) and find the **MCP Server** card (中文界面：「MCP 服务」).
3. Click to enable it. Dify asks for a description of the tool and of each input; write one that says when to use the app. Claude reads it to decide when to call the tool.
4. Copy the **Server URL**. Do not paste it here; step 2 reads it in their terminal.

**Name the tool in English.** Claude Code builds tool names from the app's MCP tool name, and non-Latin characters become underscores: a Chinese app name turns into `mcp__dify-<slug>__________`, which nobody can recognise in permission prompts or allow lists. If the app name is not in English, ask the user to give the app an English name in Dify (the tool name follows it) before enabling the card, and keep the Chinese name in the description.

## 2. Add it to Claude Code

Pick a short server name from the app name: `dify-<app-slug>` (lowercase, hyphens).

Ask where it should be available:

- **All my projects** (default): `--scope user`. The URL stays in the user's own Claude Code settings.
- **This project only, just me**: `--scope local`.
- Do not use `--scope project` unless the user insists: it writes the URL into `.mcp.json`, which is usually committed and would leak access to the app.

Give the user this to run in **their own terminal window** (Terminal, iTerm, PowerShell), with the plugin's real path written out (`echo "${CLAUDE_PLUGIN_ROOT}"` prints it) and, on Windows, `py -3` in place of `python3`. Say plainly that Claude Code's `!` prompt will not work: the command asks for the URL with hidden input, which `!` cannot give it, and it stops with an error there instead of adding anything.

```bash
python3 "<plugin root>/scripts/add_mcp_server.py" dify-<app-slug> --scope user
```

It checks the URL's shape, runs `claude mcp add` and prints only `Added MCP server dify-<app-slug>`: the URL never shows on screen, in the shell history or in the output (`claude mcp add` on its own prints the whole URL, which an agent reading the terminal would then see). In Codex there are no scopes; the server is added for all the user's projects. Give them this instead:

```bash
python3 "<plugin root>/scripts/add_mcp_server.py" dify-<app-slug> --agent codex
```

If they only have the ChatGPT desktop app and `codex` is not found, add `--bin /Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex` (its bundled copy on a Mac).

In Claude Code, swap `--scope user` for `--scope local` if they chose this project only. Wait for them to say it is done.

## 3. Load and test

Tell the user to run `/mcp` (or restart Claude Code) so the new server loads, then check that `dify-<app-slug>` shows as connected. In Codex, they start a new session, and `codex mcp list` shows the server.

Then make one real call with an input that matches the app's purpose, and show the result. The call goes through the new `dify-<app-slug>` tool. If the tool has not loaded in this session, say that the server was added and that the first call needs a new session; do not call the app another way and report that as the test. If the call fails:

- `Server Not Found`: the MCP Server is off, the app is unpublished, or the URL was regenerated. Get a fresh URL from the card.
- Input errors: the tool's input schema comes from the app's start variables (Chatflow also takes `query`). Re-read the tool description and try again.
- The app's own run failed (model or tool error): fix it in the Dify console; the connection is fine.

## 4. Close

Summarize: which app is connected, under what name, in which scope, and one example prompt the user can use, for example "Ask dify-policy-bot what the refund window is for annual plans."

To remove it later: `claude mcp remove dify-<app-slug> --scope <scope>`, or in Codex `codex mcp remove dify-<app-slug>`.
