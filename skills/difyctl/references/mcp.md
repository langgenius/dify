# Dify through MCP tools

Read this when the tools `dify_find`, `dify_read`, `dify_write` and `dify_destructive` are available.

The server sent its usage rules when the tools connected, in its instructions and in each tool's description. Follow them. They match the server's version, so this page does not repeat them.

## What this page adds

- **Login.** The host holds the token. You cannot log in, log out or switch server. When the server refuses the login, the host reports the Dify connection as unauthorized instead of returning a tool result. Ask the human to reconnect Dify in the host with a new token.
- **Reach.** An operation that `dify_find` does not list is not available to this login. A personal token acts as its owner, within the workspaces and apps chosen for it. Find apps with `get.console_app`: it needs no workspace and lists every app the login may use. The workspace list shows the login's workspaces and may be empty; app operations still work. Workspace access is needed for plugins, model providers and tool credentials. A workspace token can list and run apps, and cannot answer a human-input pause. When the task needs more, ask the human to reconnect with a personal access token.
- **Hints.** A hint this login cannot call is removed from the result. When a paused run has no form hint, call `wait.job` once more. If it is still paused with no form hint, this login cannot answer the form: tell the human what the note says.
- **Errors.** `forbidden` (its message may say `personal_access_token_not_supported`): this login may not do that; tell the human and do not retry. `private_app_access_denied`: the app's web access is private and leaves this login out. The hint names the operation that changes it: ask the human whether to let this login in, then call it. A draft test needs no web access. `too_many_requests`: wait the seconds in the "Retry after" line, or a minute when there is none. `job_not_found`: the job expired (after a day by default), or belongs to another login; run again. A result above the server's limit (40,000 characters by default) comes back cut, followed by a note. The operation ran: do not call it again to get the rest, which a repeat will not return. Narrow the request with `limit`, a filter, or a more specific operation.
- **Runs.** Run or test an app with the operation `dify_find` shows for it. It answers a job, which may come back before the run ends. Keep calling `wait.job` until the status is `succeeded`, `failed` or `stopped`, or `paused` (see Hints). One call waits at most 10 seconds, its default. Do not call the run again: that runs the app twice. A run with the same `idempotency_key` returns the same job, also when it failed (for example as not confirmed): to run again, use a new key. Chat, agent and completion apps cannot be run over MCP yet, and their run operations are not listed. Tell the human to run them with difyctl or in Dify.
- **Files.** Give a file to an app as a URL in `inputs`. Local files are not supported over these tools yet.

## Build

The build pages write difyctl commands. Over these tools, each command is one operation:

- A command's words are the operation's id and its flags are the input: `difyctl get console_app version --app-id <app_id>` is operation `get.console_app.version` with input `{"app_id": "<app_id>"}`. Call it with the tool `dify_find` names for it.
- Pass `workspace_id` wherever an operation takes it. difyctl fills it in for you; these tools do not.
- A local file has no form here: give the app a URL in `inputs` (see Files).
- Runs and tests have the same names on both sides: `difyctl test console_app workflow` is `test.console_app.workflow`. Each answers a job (see Runs).
