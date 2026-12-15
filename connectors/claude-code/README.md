# Dify for Claude Code and Codex

Build, test and publish [Dify](https://dify.ai) apps without leaving Claude Code or Codex.

Connect your Dify workspace (Dify Cloud or self-hosted), describe the app you need in plain words, and the agent builds a working Workflow or Chatflow app in your workspace, runs test cases against it, and publishes it when you say yes.

> Status: beta (v0.7.1).

## What you get

| Component                     | What it does                                                                                                                                                                                                  | Works on                                                                      |
| ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- |
| `/dify:setup`                 | Installs the tested `difyctl`, checks your server, signs you in with a browser approval, selects a workspace.                                                                                                 | Cloud, self-hosted 1.20+, or 1.19 with `OPENAPI_ENABLED=true`                 |
| `/dify:new-app <description>` | Description to tested, published app with no trip to the console: spec, build, import, draft tests, then publish, web link and API key on your yes. Without a sign-in, a checked `app.yml` to import by hand. | Same as setup; the `app.yml` works anywhere                                   |
| `/dify:test-app`              | Runs acceptance cases against a published app through the Service API, reads failed runs and logs, suggests fixes.                                                                                            | Any Dify, including Cloud                                                     |
| `/dify:knowledge`             | Creates a knowledge base from local files and tests retrieval through the Knowledge API.                                                                                                                      | Any Dify, including Cloud                                                     |
| `/dify:connect-app`           | Turns a published Dify app into a tool Claude Code can call, through the app's built-in MCP server.                                                                                                           | Any Dify, including Cloud                                                     |
| `/dify:logout`                | Signs out of Dify after saying what it affects (the difyctl in your terminal too) and getting your yes.                                                                                                       | Any Dify, including Cloud                                                     |
| `/dify:doctor`                | One read-only health report: difyctl, server, sign-in, workspace, models, saved keys (masked), and what to fix.                                                                                               | Any Dify, including Cloud                                                     |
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
/plugin marketplace add https://raw.githubusercontent.com/langgenius/dify/main/connectors/claude-code/.claude-plugin/marketplace.json
/plugin install dify@dify-plugins
/reload-plugins
```

Or from a shell:

```bash
claude plugin marketplace add https://raw.githubusercontent.com/langgenius/dify/main/connectors/claude-code/.claude-plugin/marketplace.json
claude plugin install dify@dify-plugins
```

To update later: `claude plugin marketplace update dify-plugins`, then `claude plugin update dify@dify-plugins`. You get the plugin as of the Dify release it ships with, never unreleased work on `main`.

### Codex

```bash
codex plugin marketplace add langgenius/dify --sparse connectors/claude-code/.agents/plugins  # TODO: confirm how Codex finds a marketplace below the repo root
codex plugin add dify@dify-plugins
```

Confirm with `codex plugin list`. Start a new Codex session, then ask "Connect Codex to my Dify workspace", or type `$` and pick the setup skill. Codex asks you to approve commands that reach Dify, because its sandbox blocks network access by default.

### Let your agent install it

Tell your agent: "Install the Dify plugin by following the For AI agents section of https://raw.githubusercontent.com/langgenius/dify/main/connectors/claude-code/README.md".

#### For AI agents

If a user sent you here to install this plugin, follow these steps in order. Talk to the user in their language and keep each message short. Never ask for a password, API key or token in the chat, and do not change anything in the user's Dify workspace while installing.

1. If `CLAUDE_CODE_REMOTE` is `true`, you are in a cloud session, not on the user's computer. Stop and tell the user the plugin does not work there: they should switch to Local in the Claude app, or install it in Claude Code on their own computer.
2. Claude Code: run `claude --version` (if it is missing, point the user to <https://code.claude.com/docs/en/setup> and stop), then the two `claude plugin` commands under **Install**, and check with `claude plugin list` that `dify` is listed and enabled. If it is already installed, run the update commands instead. Codex: run the commands under **Codex**.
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

- **One tested difyctl.** `/dify:setup` installs the difyctl release the plugin is tested with (pinned in `scripts/difyctl_setup.py`), downloaded from Dify's GitHub releases and checked against its SHA-256 before it is installed. It never follows "latest" and never runs a downloaded script. A newer difyctl you installed yourself is left alone.
- **Sign-in.** You approve a device code in the browser once. Tokens live in your OS keychain, managed by difyctl. For CI or a headless machine, set `DIFY_SERVER` and `DIFY_TOKEN` in your shell instead and no login is needed; on Dify 1.20+ the token is a personal access token from your Dify **Account** page.
- **Older servers.** If the server has no official API, the plugin says so and how to turn it on or upgrade. It does not sign in to the console behind your back.
- Working files for each app (`spec.md`, `cases.json`, `app.yml`) are kept in `difyctl/<app-slug>/` (or `dify-apps/<app-slug>/` for an offline `app.yml`) in your current folder.
- App and Knowledge API keys you save are stored in `~/.config/dify-claude-plugin/keys.json` (owner-only on macOS and Linux; in your user profile on Windows); they are never printed.
- Nothing is published, deleted or opened to the public without your explicit yes.

## Sign out

Ask Claude to "sign out of Dify", or run `/dify:logout`. It tells you what is affected, waits for your yes, then runs `difyctl logout`, which also signs out the difyctl in your terminal, because they share one sign-in. API keys you saved stay in `~/.config/dify-claude-plugin/keys.json` until you delete them.

## Privacy

The plugin collects no data of its own. `difyctl` and the plugin's scripts talk only to the Dify server you sign in to or configure (files you upload with `/dify:knowledge` go to that server's knowledge base); that server's privacy policy applies (Dify Cloud: <https://dify.ai/privacy>). difyctl is downloaded from GitHub releases of `langgenius/dify`.

## Development

```bash
claude --plugin-dir .                         # try the plugin without installing
claude plugin validate . --profile directory  # the checks the plugin directory runs
python3 scripts/check_manifests.py            # manifests, release tag, difyctl pin and skill copy agree
python3 -m unittest discover -s tests         # offline tests, no account or network
sh scripts/sync-difyctl-skill.sh              # copy the repository's skills/difyctl into the plugin
```

Run these from `connectors/claude-code/`. CI (`.github/workflows/connectors-claude-code.yml` at the repository root) runs the checks and tests on macOS, Linux and Windows for every pull request that touches this folder or `skills/difyctl/`, and on each of them installs the pinned difyctl and runs the status check and `doctor.py`, the way a user's first `/dify:setup` does.

### Releasing

The plugin ships with Dify community-edition releases: users get this folder as it is at a Dify release tag.

1. Before the release is tagged: bump `version` in `.claude-plugin/plugin.json`, `.codex-plugin/plugin.json` and `.claude-plugin/marketplace.json`, and set `source.ref` in both marketplace files to the coming Dify tag (such as `1.22.0`). `check_manifests.py` fails until they agree.
2. If `skills/difyctl` changed, run `sh scripts/sync-difyctl-skill.sh`. CI fails while the copy differs.
3. To move to a new difyctl: test it, then update `PIN` and `HASHES` in `scripts/difyctl_setup.py` from the release's `difyctl-v<version>-checksums.txt`. difyctl builds are attached to a Dify release after it is tagged, so the pin is the newest release whose builds exist when the plugin change merges.
4. Install instructions point at `marketplace.json` on `main`, so users get the new version once the change is on `main` and the tag it names exists.

### Testing a release by hand

Test once on each of Dify Cloud, a local Docker community edition and Enterprise (not the "NAEU Customer Demo" workspace). First run `python3 scripts/dify_server.py detect <server>`: `path` should be `difyctl`. On a community edition, also set `OPENAPI_ENABLED=false` in `docker/.env`, run `docker compose up -d` (a plain restart does not reread the file), and check that `path` is `upgrade` and `/dify:setup` explains how to turn it on. Note for every item whether the Dify console had to be opened, the exact error text and roughly how long it took.

| Command             | Try                                                                                                                | Pass when                                                                                                                                          |
| ------------------- | ------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| `/dify:setup`       | sign in as prompted                                                                                                | difyctl installed at the pinned version; ends with your email and workspace; never asked for a password or token in the chat                       |
| `/dify:new-app`     | "A workflow: input customer feedback, output the sentiment (positive / negative / neutral) and a one-line summary" | a spec to confirm first; real models from the workspace; import gives an app id; draft tests per case; asks before publishing; then a web app link |
| `/dify:test-app`    | run the cases against the app just published                                                                       | pass or fail with a reason per case; a failure names the failing node and a fix                                                                    |
| `/dify:knowledge`   | 2 or 3 local Markdown or PDF files                                                                                 | lists files and sizes and waits for a yes; indexing ends `completed`; 3 test questions retrieve the right documents                                |
| `/dify:connect-app` | connect the published app                                                                                          | `claude mcp list` shows `dify-<app name>`; calling it returns the app's answer                                                                     |
| sign-in expiry      | sign in to the same server from another computer or config folder, then run `/dify:new-app`                        | the agent says the sign-in expired and offers `/dify:setup`, not a network error                                                                   |

Layout:

```text
.claude-plugin/plugin.json        plugin manifest
.claude-plugin/marketplace.json   Claude Code marketplace (fetches this folder at a Dify release tag)
.codex-plugin/plugin.json         Codex plugin manifest
.agents/plugins/marketplace.json  Codex marketplace (same source and tag)
skills/setup/                     /dify:setup
skills/new-app/                   /dify:new-app
skills/test-app/                  /dify:test-app
skills/knowledge/                 /dify:knowledge
skills/connect-app/               /dify:connect-app
skills/doctor/                    /dify:doctor
skills/logout/                    /dify:logout
skills/difyctl/                   copy of the repository's skills/difyctl (checked by CI)
scripts/                          difyctl install and status, server check, DSL validator, Service/Knowledge API helper, upstream sync, doctor, model status, model key entry
tests/                            offline tests
assets/icon.png                   directory icon
```

## License

Part of [langgenius/dify](https://github.com/langgenius/dify), under the [Dify Open Source License](https://github.com/langgenius/dify/blob/main/LICENSE).
