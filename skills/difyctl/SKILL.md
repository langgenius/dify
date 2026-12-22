---
name: difyctl
description: 'Operate a Dify server, through the dify_* MCP tools when they are available and through difyctl otherwise: find and run any operation, and build, test, publish and change Workflow and Chatflow apps and Agents. Use when the task involves Dify apps, Dify Agents, a Dify server, the dify_find / dify_read / dify_write tools, or difyctl.'
---

# difyctl

Talk to the user in the language of their latest request, from the first reply to the last, even though this file and the command output are in English.

## Pick one way in

1. When you have tools named `dify_find`, `dify_read` and `dify_write`, read [`references/mcp.md`](references/mcp.md) first. To build or change a Workflow, Chatflow or Agent, then read [`references/build-workflow.md`](references/build-workflow.md). Skip the rest of this file.
2. Otherwise use difyctl and read on.
3. With both available, use difyctl: it reaches every operation and handles files on this machine.
4. Stay on one way for the whole task. Logins and job ids do not carry across.

difyctl talks to a Dify server. Business commands are not built in: the server publishes a catalog of operations, and each one is a command you discover at run time.

Always pass `--json`. Help and errors are text on a terminal and JSON in a pipe; `--json` (or `DIFY_OUTPUT=json`) forces JSON. Results and streams are always JSON.

Commands whose effect is destructive can't be undone and have no confirmation prompt. Check effect in help and confirm with the human first. Also confirm a server operation that shows no effect.

## Finding what the CLI can do

An operation id is dotted, `run.console_app.chat`, and is typed as words: `difyctl run console_app chat`. Ids come from the server and can change, so look them up instead of assuming them.

Four views under `help`, covering local commands and server operations as one tree:

1. `difyctl help --json`: the map. Start here.
2. `difyctl help <namespace> --json`: everything under one namespace (`difyctl help get`). The bare namespace, `difyctl get --json`, prints the same.
3. `difyctl help <words> --json`: search by plain words (`difyctl help upload file`), top 20 entries plus `total`. Widen the words when nothing fits.
4. `difyctl help <id> --json`: one descriptor, dotted or spaced id. For an operation: `input` (JSON Schema), `bind`, `kind`, `effect`, `examples` and `pins` (values difyctl fills in, currently `workspace_id`). `<command> --help` prints the same.

`--all` adds operations the server marks internal or retired; do not build with those. `--full` on the bare `help` prints every descriptor; rarely needed.

Not logged in, or the server unreachable, gives the local commands plus one line on stderr.

## Where to read next

- Read [`references/setup.md`](references/setup.md) to check login, log in or log out, switching server or workspace, or running in a sandbox or CI.
- Read [`references/operations.md`](references/operations.md) before running any operation: flags, inputs, files, results, hints, errors and exit codes.
- Read [`references/build-workflow.md`](references/build-workflow.md) when asked to create, change, test or publish a Workflow, Chatflow or Agent.
- Read [`references/plugins.md`](references/plugins.md) to find tools, models and knowledge bases before building, when a plugin, model, tool or credential is missing, or when the human asks to install or remove a plugin.
- Read [`references/app-mcp.md`](references/app-mcp.md) when the human wants an agent to call one of their published apps as an MCP tool.
- Read [`references/workspace-skills.md`](references/workspace-skills.md) to list, read, create, change, roll back or publish a workspace skill.
