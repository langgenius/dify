# Dify through MCP tools

Read this when the tools `dify_find`, `dify_read`, `dify_write` and `dify_destructive` are available.

The server sent its usage rules when the tools connected, in its instructions and in each tool's description. Follow them. They match the server's version, so this page does not repeat them.

The fifth tool, `dify_skill`, says how to update this skill. Call it when these pages and the server disagree.

## Contents

- [What the server does not tell you](#what-the-server-does-not-tell-you): login, reach, hints, errors, runs.
- [`mcp/files.md`](mcp/files.md): an operation takes a local file or returns one.
- [`mcp/build.md`](mcp/build.md): follow the build pages with these tools.

## What the server does not tell you

- **Login.** The host holds the token. You cannot log in, log out or switch server. When the server refuses the login, the host reports the Dify connection as unauthorized instead of returning a tool result. Ask the human to reconnect Dify in the host with a new token.
- **Reach.** An operation that `dify_find` does not find by its exact id is not available to this login. A personal token acts as its owner, within the workspaces and apps chosen for it. Find apps with `get.console_app`: it needs no workspace and lists every app the login may use, except standalone Agents: `get.roster_agent` finds those. The workspace list shows the login's workspaces and may be empty; app operations still work. Workspace access is needed for plugins, model providers and tool credentials. A workspace token can list and run apps, and cannot answer a human-input pause. When the task needs more, ask the human to reconnect with a personal access token.
- **Hints.** A hint this login cannot call is removed from the result. When a paused run has no form hint, call `wait.job` once more. If it is still paused with no form hint, this login cannot answer the form: tell the human what the note says.
- **Errors.** `forbidden` (its message may say `personal_access_token_not_supported`): this login may not do that; tell the human and do not retry. `private_app_access_denied`: the app's web access is private and leaves this login out. The hint names the operation that changes it: ask the human whether to let this login in, then call it. A draft test needs no web access. `too_many_requests`: wait the seconds in the "Retry after" line, or a minute when there is none. `job_not_found`: the job expired (after a day by default) or is another login's; run again. A result above the server's limit (40,000 characters by default) comes back cut, followed by a note. The operation ran, and a repeat is cut too. Narrow the request with `limit`, a filter, or a more specific operation. For a long run, call `get.run.node` with `brief`, then with `node_id`.
- **Runs.** Run or test an app with the operation `dify_find` shows for it. Except for a test of one node, it answers a job, which may come back before the run ends. Keep calling `wait.job`, with the same `app_id` and the answer's `id` as `job_id`, until the status is `succeeded`, `failed` or `stopped`, or `paused` (see Hints). One call waits at most 10 seconds, its default. Do not call the run again: that runs the app twice. A run with the same `idempotency_key` returns the same job, also when it failed (for example as not confirmed): to run again, use a new key. Basic chat, basic agent and completion apps cannot be run over MCP yet, and their run operations are not listed: tell the human to run them with difyctl or in Dify. Workflows, Chatflows and standalone Agents can.
