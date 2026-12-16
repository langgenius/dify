# Dify for Claude Code and Codex

Build, test and publish [Dify](https://dify.ai) apps without leaving Claude Code or Codex.

Connect your Dify workspace (Dify Cloud or self-hosted), describe the app you need in plain words, and the agent builds a working Workflow or Chatflow app in your workspace, runs test cases against it, and publishes it when you say yes.

> Status: beta. The plugin's version follows the Dify release whose difyctl it installs, such as `1.22.0`; `1.22.0+1` is a fix published after that release.

## What you get

| Component                     | What it does                                                                                                                                                                                                  | Works on                                                                      |
| ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- |
| `/dify:setup`                 | Installs the tested `difyctl`, checks your server, signs you in with a browser approval, selects a workspace.                                                                                                 | Cloud, self-hosted 1.20+, or 1.19 with `OPENAPI_ENABLED=true`                 |
| `/dify:new-app <description>` | Description to tested, published app with no trip to the console: spec, build, import, draft tests, then publish, web link and API key on your yes. Without a sign-in, a checked `app.yml` to import by hand. | Same as setup; the `app.yml` works anywhere                                   |
| `/dify:connect-app`           | Turns a published Dify app into a tool Claude Code can call, through the app's built-in MCP server.                                                                                                           | Any Dify, including Cloud                                                     |
| `/dify:logout`                | Signs out of Dify after saying what it affects (the difyctl in your terminal too) and getting your yes.                                                                                                       | Any Dify, including Cloud                                                     |
| `/dify:doctor`                | One health report: difyctl, server, sign-in, workspace, models, and what to fix. Changes nothing, except finishing a sign-in you already approved.                                                            | Any Dify, including Cloud                                                     |
| `difyctl` skill               | Dify's official agent skill for the `difyctl` CLI: every operation the server publishes.                                                                                                                      | Cloud, self-hosted 1.20+ (on by default), or 1.19 with `OPENAPI_ENABLED=true` |

Claude also uses these skills on its own when you mention Dify or ask to build an AI app, chatbot, RAG Q&A or workflow.

## Requirements

- Claude Code or Codex running **on your own computer** (CLI, desktop or IDE extension). In a cloud session (Claude Code on the web, or a cloud session started from the desktop or phone app) the plugin runs in a remote sandbox: it cannot see the difyctl, sign-in or Dify on your computer, so the plugin does not work there. `/dify:setup` and `/dify:doctor` detect it and tell you to switch the session to Local.
- A Dify with the official API: [Dify Cloud](https://cloud.dify.ai) (free sign-up), or a self-hosted / Enterprise server on 1.20 or later ([Docker install](https://docs.dify.ai/getting-started/install-self-hosted)), or 1.19 with `OPENAPI_ENABLED=true`. On an older server `/dify:setup` tells you how to upgrade; until then `/dify:new-app` can still write an `app.yml` for you to import. No Dify yet? `/dify:setup` walks you through getting one.
- Python 3.8 or later. On Windows the plugin uses `py -3` when `python3` is not there. The DSL check reads YAML with PyYAML, or with Ruby when PyYAML is missing (macOS has Ruby); elsewhere install PyYAML (`python3 -m pip install --user pyyaml`).
- macOS (Intel or Apple Silicon), Linux (x64 or ARM64) or Windows x64. `difyctl` is installed for you on first use: one binary in `~/.local/bin`, or `%LOCALAPPDATA%\difyctl\bin` on Windows.

## Install

Inside Claude Code:

```text
/plugin marketplace add langgenius/dify --sparse .claude-plugin
/plugin install dify@dify-plugins
/reload-plugins
```

Or from a shell:

```bash
claude plugin marketplace add langgenius/dify --sparse .claude-plugin
claude plugin install dify@dify-plugins
```

`--sparse` fetches only the marketplace file, not the whole Dify repository. The plugin itself comes from the `agent-plugin-stable` branch, which CI updates after each Dify release, so you never get unreleased work on `main`.

To update later: `claude plugin marketplace update dify-plugins`, then `claude plugin update dify@dify-plugins`. Claude Code does not update plugins from third-party marketplaces on its own unless you turn on auto-update for `dify-plugins` in `/plugin`.

### Codex

```bash
codex plugin marketplace add langgenius/dify --sparse .agents/plugins
codex plugin add dify@dify-plugins
```

Confirm with `codex plugin list`. Codex checks for a new version on its own. Start a new Codex session, then ask "Connect Codex to my Dify workspace", or type `$` and pick the setup skill. Codex asks you to approve commands that reach Dify, because its sandbox blocks network access by default.

#### Codex sandbox

The plugin needs two things the default Codex sandbox blocks: network access, to reach Dify, and write access to difyctl's config folder, where the sign-in is kept. Approving the commands when Codex asks is enough. To stop being asked, or if Codex cannot ask (for example `codex exec`), add this to `~/.codex/config.toml`, with your own home folder written out in full, and start a new session:

```toml
[sandbox_workspace_write]
network_access = true
writable_roots = ["/Users/<you>/.config/difyctl"]
```

If you set `DIFY_CONFIG_DIR`, use that folder instead. The sandbox stays on, but network access then applies to every command Codex runs in `workspace-write` mode, not only to Dify. Installing difyctl writes outside these folders, so Codex still asks for that once. Do not turn the sandbox off for this plugin.

### Let your agent install it

Tell your agent: "Install the Dify plugin by following the For AI agents section of https://raw.githubusercontent.com/langgenius/dify/main/connectors/agent-plugin/README.md".

#### For AI agents

If a user sent you here to install this plugin, follow these steps in order. Talk to the user in their language and keep each message short. Never ask for a password, API key or token in the chat, and do not change anything in the user's Dify workspace while installing.

1. If `CLAUDE_CODE_REMOTE` is `true`, you are in a cloud session, not on the user's computer. Stop and tell the user the plugin does not work there: they should switch to Local in the Claude app, or install it in Claude Code on their own computer.
2. Claude Code: run `claude --version` (if it is missing, point the user to <https://code.claude.com/docs/en/setup> and stop), then the two `claude plugin` commands under **Install** (keep `--sparse`: without it the whole Dify repository is cloned), and check with `claude plugin list` that `dify` is listed and enabled. If it is already installed, run the update commands instead. Codex: run the commands under **Codex**.
3. Do not install difyctl yourself: `/dify:setup` installs the version the plugin is tested with, after asking.
4. Plugins load when the agent starts. Tell the user to run `/reload-plugins` or restart Claude Code (Codex: start a new session), then run `/dify:setup`, and later `/dify:doctor` to check everything is ready and `/dify:new-app <what it should do>` to build an app. If you are running inside Claude Code yourself, you cannot use the new commands until the restart; say so instead of trying them.

## Quick start

```text
/dify:setup
/dify:new-app A support bot that answers questions about our refund policy, in the customer's language
```

1. `/dify:setup` asks for your server (Dify Cloud or your own URL), shows a link and a code, and waits while you approve it in the browser.
2. `/dify:new-app` drafts a spec, asks only what is missing, then builds the app in your workspace and tests it.
3. You review the results and say yes to publish. Claude returns the web app link.

## How it works

The plugin drives [`difyctl`](https://github.com/langgenius/dify/tree/main/cli), Dify's official CLI, through the server's official API (`/openapi/v1`: on for Dify Cloud and by default from Dify 1.20; 1.19 self-hosted servers need `OPENAPI_ENABLED=true`).

- **One tested difyctl.** `/dify:setup` installs the difyctl release the plugin is tested with (written into `scripts/difyctl_release.json` when the plugin is built), downloaded from Dify's GitHub releases and checked against its SHA-256 before it is installed. It never follows "latest" and never runs a downloaded script. A newer difyctl you installed yourself is left alone.
- **Sign-in.** You approve a device code in the browser once. Tokens live in your OS keychain, managed by difyctl. For CI or a headless machine, set `DIFY_SERVER` and `DIFY_TOKEN` in your shell instead and no login is needed; on Dify 1.20+ the token is a personal access token from your Dify **Account** page.
- **Older servers.** If the server has no official API, the plugin says so and how to turn it on or upgrade. It does not sign in to the console behind your back.
- Working files for each app (`spec.md`, `cases.json`, `app.yml`) are kept in `difyctl/<app-slug>/` (or `dify-apps/<app-slug>/` for an offline `app.yml`) in your current folder.
- Nothing is published, deleted or opened to the public without your explicit yes.

## Sign out

Ask Claude to "sign out of Dify", or run `/dify:logout`. It tells you what is affected, waits for your yes, then runs `difyctl logout`, which also signs out the difyctl in your terminal, because they share one sign-in.

## Privacy

The plugin collects no data of its own. `difyctl` and the plugin's scripts talk only to the Dify server you sign in to or configure; that server's privacy policy applies (Dify Cloud: <https://dify.ai/privacy>). difyctl is downloaded from GitHub releases of `langgenius/dify`.

## Development

The source in this folder is not installable on its own: the difyctl skill and the difyctl checksums are added when the plugin is built. Build a local copy from a published Dify release, then try it:

```bash
python3 release/build.py --release-tag 1.22.0 --out /tmp/dify-plugin   # downloads that release's difyctl
claude --plugin-dir /tmp/dify-plugin/connectors/agent-plugin            # try it without installing
claude plugin validate /tmp/dify-plugin/connectors/agent-plugin --profile directory
python3 release/smoke.py --plugin-root /tmp/dify-plugin/connectors/agent-plugin   # what a first /dify:setup does
python3 scripts/check_manifests.py                                      # manifests and marketplaces agree
python3 -m unittest discover -s tests                                   # offline tests, no account or network
```

Run these from `connectors/agent-plugin/`. For every pull request that touches the plugin, its marketplaces or its workflows, CI (`.github/workflows/agent-plugin-checks.yml`) runs the checks and tests, builds the plugin from the newest Dify release, and installs difyctl through it on macOS, Linux and Windows.

### Releasing

Nobody edits versions or checksums by hand. After each Dify release, `cli-release.yml` attaches the difyctl builds and then calls `agent-plugin-release.yml`, which builds the plugin with that release's difyctl and skill, tests it on every platform, and publishes it to the `agent-plugin-stable` branch as version `X.Y.Z`. Both marketplaces install from that branch.

- **Fix:** merge the fix to `main`, then run **Agent plugin release** by hand from `main` (Actions tab). It publishes `main` with the newest release's difyctl as `X.Y.Z+1`, `+2` and so on. Fixes always go on top of the newest release.
- **Roll back:** run it by hand with `rollback_to` set to an earlier published version. It republishes that version's files unchanged under the next `+N`, so apps see it as an update.
- **Check first:** tick `dry_run` to build and test without publishing.

### Testing a release by hand

Test once on each of Dify Cloud, a local Docker community edition and Enterprise (not the "NAEU Customer Demo" workspace). First run `python3 scripts/dify_server.py detect <server>`: `path` should be `difyctl`. On a community edition, also set `OPENAPI_ENABLED=false` in `docker/.env`, run `docker compose up -d` (a plain restart does not reread the file), and check that `path` is `upgrade` and `/dify:setup` explains how to turn it on. Note for every item whether the Dify console had to be opened, the exact error text and roughly how long it took.

| Command             | Try                                                                                                                | Pass when                                                                                                                                          |
| ------------------- | ------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| `/dify:setup`       | sign in as prompted                                                                                                | difyctl installed at the pinned version; ends with your email and workspace; never asked for a password or token in the chat                       |
| `/dify:new-app`     | "A workflow: input customer feedback, output the sentiment (positive / negative / neutral) and a one-line summary" | a spec to confirm first; real models from the workspace; import gives an app id; draft tests per case; asks before publishing; then a web app link |
| `/dify:connect-app` | connect the published app                                                                                          | `claude mcp list` shows `dify-<app name>`; calling it returns the app's answer                                                                     |
| sign-in expiry      | run `difyctl logout` in a terminal, then run `/dify:new-app`                                                       | the agent says the sign-in expired and offers `/dify:setup`, not a network error                                                                   |

Layout:

```text
.claude-plugin/plugin.json        Claude Code plugin manifest
.codex-plugin/plugin.json         Codex plugin manifest
skills/setup/                     /dify:setup
skills/new-app/                   /dify:new-app
skills/connect-app/               /dify:connect-app
skills/doctor/                    /dify:doctor
skills/logout/                    /dify:logout
scripts/                          difyctl install and status, server check, DSL validator, doctor, model status, model key entry
release/                          build, smoke test and publish decision, used by CI (left out of the built plugin)
tests/                            offline tests (left out of the built plugin)
assets/icon.png                   directory icon
```

Added by the build: `skills/difyctl/` (from `difyctl install skills`), `scripts/difyctl_release.json` (the difyctl version and checksums) and the version in both manifests. The marketplaces sit at the repository root: `.claude-plugin/marketplace.json` for Claude Code and `.agents/plugins/marketplace.json` for Codex.

## License

Part of [langgenius/dify](https://github.com/langgenius/dify), under the [Dify Open Source License](https://github.com/langgenius/dify/blob/main/LICENSE).
