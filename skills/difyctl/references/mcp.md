# Dify through MCP tools

Read this when the tools `dify_find`, `dify_read`, `dify_write` and `dify_destructive` are available.

The server sent its usage rules when the tools connected, in its instructions and in each tool's description. Follow them. They match the server's version, so this page does not repeat them.

The fifth tool, `dify_skill`, returns this skill. You already have it, so you do not need to call it.

## What this page adds

- **Login.** The host holds the token. You cannot log in, log out or switch server. When the server refuses the login, the host reports the Dify connection as unauthorized instead of returning a tool result. Ask the human to reconnect Dify in the host with a new token.
- **Reach.** An operation that `dify_find` does not find by its exact id is not available to this login. A personal token acts as its owner, within the workspaces and apps chosen for it. Find apps with `get.console_app`: it needs no workspace and lists every app the login may use, except standalone Agents: `get.roster_agent` finds those. The workspace list shows the login's workspaces and may be empty; app operations still work. Workspace access is needed for plugins, model providers and tool credentials. A workspace token can list and run apps, and cannot answer a human-input pause. When the task needs more, ask the human to reconnect with a personal access token.
- **Hints.** A hint this login cannot call is removed from the result. When a paused run has no form hint, call `wait.job` once more. If it is still paused with no form hint, this login cannot answer the form: tell the human what the note says.
- **Errors.** `forbidden` (its message may say `personal_access_token_not_supported`): this login may not do that; tell the human and do not retry. `private_app_access_denied`: the app's web access is private and leaves this login out. The hint names the operation that changes it: ask the human whether to let this login in, then call it. A draft test needs no web access. `too_many_requests`: wait the seconds in the "Retry after" line, or a minute when there is none. `job_not_found`: the job expired (after a day by default), or belongs to another login; run again. A result above the server's limit (40,000 characters by default) comes back cut, followed by a note. The operation ran: do not call it again to get the rest, which a repeat will not return. Narrow the request with `limit`, a filter, or a more specific operation.
- **Runs.** Run or test an app with the operation `dify_find` shows for it. Except for a test of one node, it answers a job, which may come back before the run ends. Keep calling `wait.job`, with the answer's `id` as `job_id`, until the status is `succeeded`, `failed` or `stopped`, or `paused` (see Hints). One call waits at most 10 seconds, its default. Do not call the run again: that runs the app twice. A run with the same `idempotency_key` returns the same job, also when it failed (for example as not confirmed): to run again, use a new key. Basic chat, basic agent and completion apps cannot be run over MCP yet, and their run operations are not listed: tell the human to run them with difyctl or in Dify. Workflows, Chatflows and standalone Agents can.
- **Files.** You have a shell and the server does not see your disk, so a call that needs a local file answers a command instead of a result. In a file field write where the file is: `{"file": "report.pdf"}`, or `{"folder": "my-app"}` where `dify_find` shows a folder. An operation that returns a file takes `save_as`, a path that does not exist yet. The answer holds `run_this` with one line for `sh` and one for `powershell`. **Nothing has run at that point.** Run the line in your shell within five minutes: it sends the files, runs the operation once and prints its answer, or saves the file.
  - An operation that changes something needs each file's `sha256`. Call it without one and the answer is the line that prints it (`get_sha256`). Put the value beside the path and call again. If the file changed in between, the command is refused and nothing runs; get the value again.
  - Treat the command like a password while it is valid: do not write it to a file, a log or a message.
  - "expired or was used", or no answer at all: an earlier try may have run. Look at the current state first (for example the app's draft version or its runs), then decide.
  - The host must let your shell reach the Dify server. When curl cannot connect, tell the human; do not look for another way in.
  - For an app's file variable the field is `"files": {"<variable name>": {"file": "<path>"}}` on the run or test operation. A URL in `inputs` still works.
  - A file one operation returned cannot go straight into another: save it, then name its path.

## Build

The build pages write difyctl commands. Over these tools, each command is one operation:

- A command's words are the operation's id and its flags are the input: `difyctl get console_app version --app-id <app_id>` is operation `get.console_app.version` with input `{"app_id": "<app_id>"}`. Call it with the tool `dify_find` names for it.
- Pass `workspace_id` wherever an operation takes it. difyctl fills it in for you; these tools do not.
- A local path goes into the file field as in Files. An app's file variable goes under `files`, not `inputs`.
- `--into <folder>` is `save_as` with a zip path that does not exist yet. Put the zip in `tmp/` and unpack it into the new folder yourself.
- To check a folder, pass `{"folder": "<path>"}` and run the answer's command.
- To import a folder, start the same way with `{"folder": "<path>"}`. The first answer has a line under `get_sha256` that zips it and prints two lines: the path of the zip (`folder_zip`) and its `sha256`. Call again with `{"folder_zip": "<path>", "sha256": "<value>"}`; this time run the command in `run_this`. Do both again after every edit, and at the end delete each zip with the temporary folder it was made in.
- Runs and tests have the same names on both sides: `difyctl test console_app workflow` is `test.console_app.workflow`. Each answers a job (see Runs), except a test of one node, which answers its result.
