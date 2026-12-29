# Running operations

## Contents

- [Flags and inputs](#flags-and-inputs)
- [difyctl-only flags](#difyctl-only-flags)
- [Reading results](#reading-results)
- [Errors and exit codes](#errors-and-exit-codes)

These operations need more than `difyctl help <id>`:

- [`check console_app package`](operations/check-package.md): read its answer, also of an import.
- [`check console_app release`](operations/check-release.md): what it does not see.
- [`set webapp_access`](operations/webapp-access.md): who may open a web app.
- [`get console_app trigger`](operations/trigger.md): an app that a trigger starts.
- [`create dataset`](operations/create-dataset.md): a knowledge base.

## Flags and inputs

`difyctl run console_app workflow --app-id <id> --inputs '{"a":1}'`. Each top-level field of `input` is a flag, dashes for underscores. Scalars take a value; objects, maps and lists of objects take a JSON literal or `@file.json`; lists of scalars repeat the flag. Fields named `input`, `stream`, `only`, `output`, `into`, `verbose`, `json` or `help` have no flag; pass them through `--input`.

`--input '{"a":1}'`, `--input @file.json` or `--input @-` (stdin) sends the whole body; field flags merge over it. A dotted id is a command with the dots as spaces: `run.console_app.workflow` is `difyctl run console_app workflow`.

Run an app with the op for its mode: `run console_app workflow`, `run console_app chat`, `run console_app advanced_chat`, `run console_app completion`. First `difyctl describe console_app --app-id <id> --json` and read `input_schema`; that is the shape of `inputs`. Local files go under `files`, keyed by the app's file variable name (`{"files":{"doc":"./r.pdf"}}` or a list of paths); files for the run itself under `attachments`; URLs straight into `inputs`.

## difyctl-only flags

`--stream` prints each event of a streaming op as one JSON line instead of folding them. `--only <event>` filters streamed events (repeatable). `--output <path>` saves a file-kind response; the default is the current directory under the server's filename, or `<op-id>.<ext>`. The default never replaces an existing file: it exits 2, and you pass `--output` to choose the path (an `--output` path is replaced). `--into <folder>` unpacks a zip response into a new or empty folder instead; it never writes over a folder that holds anything. `--verbose` adds the raw server response to errors. A flag the operation's kind does not support exits 2.

## Reading results

Streaming ops fold to `{status, text, outputs?, total_tokens?, message_id?, conversation_id?, run_id?, error?, hints}`. `text.answer` is the reply; a Workflow has none, so read `outputs`; `text.by_source` appears only while `status` is `incomplete`. `status` is `ended`, `failed` (exit 1), `suspended` (a form is waiting; follow `hints`) or `incomplete` (stream broke early; exit 0, so check `status`). Any response may carry `hints: [{summary, op, input, form?}]`, the server's next steps: next page, confirm step, reply op, form submit. Errors can carry them too, at `error.server.hints`. Fill any `null` in `input` and pass it back with `difyctl <op, dots as spaces> --input '<input>'`.

After `submit.run.form`, run its `get.run.event` hint to follow the run; repeat if it suspends again.

To stop a run that is running or waiting on a form, use its `run_id` from the folded result.

Workflow and advanced-chat runs stop with `difyctl stop run --app-id <app_id> --run-id <run_id>`.
Chat, agent-chat and completion replies stop with `difyctl stop task --app-id <app_id> --task-id <task_id>`, with `task_id` from the stream's events.

## Errors and exit codes

Stderr envelope: `{"error":{"code","message","hint"?,"details"?,"schema"?,"http_status"?,"server"?}}`. `code` is difyctl's (`server_error` for server rejections); the server's code is `error.server.code` (e.g. `dsl_invalid`). `details`: `[{loc,msg}]`.

Exit: 2 bad input caught locally (incl. near-miss command); 1 server rejection or other failure; 4 not logged in (incl. unknown word while logged out), 401, 403 (a domain `error.server.code` such as `webapp_public_access_disabled`, `webapp_access_requires_ee`, `agent_preview_unavailable`, `service_api_disabled` or `plugin_install_forbidden` is not a login problem: read the code and its hint); 6 catalog unavailable or `unknown_op`; 7 rate limited.

PowerShell: use `--input @file.json`, and `$env:VAR='v'; difyctl ...`.
