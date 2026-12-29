# CLI Operation Output

## Purpose

Define how the `difyctl` CLI separates program results from diagnostics, renders each catalog response kind, folds server-sent event streams into a single result object, and reports failures with stable machine-readable fields and exit codes. How a request is built is owned by [CLI Operation Input](../cli-operation-input/spec.md). Operations, events and field values in this document are synthetic.

## Requirements

### Requirement: Separate program results from diagnostics

The CLI SHALL write program results to stdout and diagnostics to stderr, printing structured results and stream events as JSON and rendering help and errors as terminal text or piped JSON unless mode is forced.

#### Scenario: Channel and mode rules

- **GIVEN** any invocation
- **THEN** operation responses, command results and streamed events go to stdout while errors, notices and deprecation warnings go to stderr; help documents are program output on stdout; object and list results print as JSON indented two spaces; help and error output are human-readable text on a terminal and JSON in a pipe, detected per channel; `--json` or `DIFY_OUTPUT=json` forces JSON on both; `--json` takes precedence over `DIFY_OUTPUT`, which can also force `text`

#### Scenario: Broken pipe and verbose

- **GIVEN** a reader that closes stdout early, or a failure after `--verbose`
- **WHEN** the run ends
- **THEN** a broken pipe ends the run successfully rather than as a failure, and `--verbose` — a global flag on every command — keeps the raw server response inside error envelopes that default output omits

### Requirement: Render responses by catalog kind

The CLI SHALL dispatch rendering on the catalog `kind` alone, printing object-like kinds as JSON, text raw, and file downloads to disk with a JSON receipt.

#### Scenario: Object, list and text rendering

- **GIVEN** operations of kind `object`, `list` and `text`
- **THEN** `object` and `list` print the parsed response body re-serialized with two-space indentation, `text` prints the raw response bytes unmodified, and a kind the CLI does not know renders as `object` with a notice naming the unknown kind

#### Scenario: Download receipt

- **GIVEN** operation `export.widget_bundle` of kind `file` answering bytes with `Content-Type: application/zip` and no disposition header
- **WHEN** the user runs it without `--output`
- **THEN** the bytes land in `./export.widget_bundle.zip` — created only if absent — and stdout prints a receipt `{"path": "…/export.widget_bundle.zip", "size": <bytes>, "content_type": "application/zip"}`, with `content_type` absent when the server sent none

#### Scenario: Download filename rules

- **GIVEN** any file response
- **THEN** the saved name comes from `Content-Disposition` — extended `filename*` first, then quoted or bare `filename` — reduced to its final path segment so a server name can never escape the folder, with control characters invalidating an extended name; the fallback name is `<dotted op id>.<extension>` with the extension mapped from the content type (`json`, `yaml`, `csv`, `txt`, `zip`, `pdf`, else `bin`); a server-picked name never overwrites an existing file, while an explicit `--output` path may replace one

#### Scenario: Existing file is protected

- **GIVEN** a file already at the server-picked target path
- **WHEN** the command runs without `--output`
- **THEN** the CLI reports that the path exists and does not overwrite it, hints at `--output <path>`, and exits 2

#### Scenario: Unpack a downloaded folder

- **GIVEN** an operation of kind `file` answering `application/zip`
- **WHEN** the user runs it with `--into <folder>`
- **THEN** the zip is unpacked into that folder, created if absent, and stdout prints `{"path": "<folder>", "files": <count>}`

#### Scenario: Unpacking never overwrites or half-writes

- **GIVEN** `--into` names a folder that holds anything, the download is not a zip, or `--output` is passed too
- **THEN** the CLI writes nothing and exits 2
- **AND** a zip that cannot be read, holds a path outside the folder or cannot be written whole exits 1, leaving the folder with none of its files

### Requirement: Render and fold event streams

For `sse` operations the CLI SHALL either print each event as one JSON line with `--stream` or fold the stream into one result object, deriving event names from the SSE `event:` line or the data's `event` field. An explicit SSE `event:` line takes precedence over the JSON data's `event` field.

#### Scenario: Streaming output

- **GIVEN** an sse operation run with `--stream`
- **THEN** every event prints as one JSON line as it arrives with embedded newlines flattened; `--only <event>` keeps only the named event types, is repeatable, and requires `--stream`

#### Scenario: Folded result shape

- **GIVEN** any sse operation run without `--stream`
- **THEN** the events fold into `{status, text, outputs?, total_tokens?, message_id?, conversation_id?, run_id?, error?, hints}` with `status` one of `ended`, `incomplete`, `suspended`, `failed`

```json
{
  "status": "ended",
  "text": { "answer": "Hello!" },
  "message_id": "msg-1",
  "conversation_id": "conv-1",
  "run_id": "run-1",
  "hints": []
}
```

#### Scenario: Folded chat completion

- **GIVEN** a stream of `message` events answering `Hello` then `!`, followed by `message_end` carrying ids and hints
- **WHEN** the user runs without `--stream`
- **THEN** stdout prints one object with `status` `ended`, `text.answer` `Hello!` — `message` and `agent_message` append while `message_replace` replaces — plus the ids and message hints, and the exit code is 0

#### Scenario: Workflow finish and failure

- **GIVEN** a stream ending in `workflow_finished`
- **WHEN** the fold finishes
- **THEN** `outputs` and `total_tokens` are recorded, any event's `workflow_run_id` becomes `run_id`, workflow status `failed` or `stopped` — or an `error` event — marks the run `failed` with `error` `{message, code?}` and exit code 1, while success ends the run with exit code 0 — and `suspended` and `incomplete` folds also exit 0; `text_chunk` events accumulate per-source text under `text.by_source` keyed by `from_variable_selector` joined with `.`, a key kept only when the run ends `incomplete`

#### Scenario: Suspended form and resolution

- **GIVEN** a stream with `human_input_required` for form `f-1` carrying submission hints, then `human_input_form_filled` for `f-1`, then a successful finish
- **WHEN** the stream folds
- **THEN** the requirement suspends the run with hints keyed by `form_id` — a repeat for the same form replaces them, resolution by `human_input_form_filled` or `human_input_form_timeout` removes only the matching form and returns the run to `incomplete` when none remain — and the final status is `ended` with the form hints absent, since final `hints` always include message-sourced hints but form hints only while suspended

#### Scenario: Unknown events and early end

- **GIVEN** a stream containing an event name the fold table does not know, which then dies mid-stream
- **WHEN** the fold finishes
- **THEN** unknown events have no event-specific effect on the fold but can supply `workflow_run_id`; they are printed in streaming mode when selected. An interrupted stream with no terminal or suspension state reports an `incomplete` folded result and an early-end notice rather than failing as a network error

### Requirement: Report failures with stable machine fields

A CLI error SHALL print one error envelope to stderr in JSON mode (or its human-readable rendering in text mode) with a stable machine `code`, preserving the server's canonical error body under `server` when a server error is present, and SHALL exit with a stable code.

#### Scenario: Envelope shape and codes

- **GIVEN** any failure
- **THEN** stderr carries `{"error": {code, message, hint?, details?, schema?, http_status?, method?, url?, raw_response?, server?}}` where `code` is one of `not_logged_in`, `auth_expired`, `access_denied`, `usage_invalid_flag`, `usage_missing_arg`, `input_invalid`, `config_invalid_key`, `config_invalid_value`, `catalog_unavailable`, `unknown_op`, `network_connection`, `rate_limited`, `server_error`, `keyring_unavailable`, `skill_missing`, `unknown`, and a server's canonical error body is preserved under `server` with its `code`, `message`, `hint`, `hints` and `details`, its hints rendering as actionable next lines naming the operation to run

#### Scenario: Exit code mapping

- **GIVEN** failures of each class
- **THEN** exit codes are stable: 0 success, 1 generic error, 2 usage or input error, 4 not logged in or forbidden, 6 catalog unavailable or unknown operation, 7 rate limited — letting a wrapper distinguish retry-later from hard failure

#### Scenario: HTTP failure mapping

- **GIVEN** an operation request the server rejects
- **WHEN** the error prints
- **THEN** 401 maps to `auth_expired` with a login hint, 403 to `access_denied` with a permission fallback hint when the server sent none, 429 to `rate_limited`, any other status to `server_error`; the envelope carries `http_status`, `method` and `url`; network failures report `network_connection` naming method and URL; the raw server response is dropped from the JSON form unless `--verbose`, and bearer tokens are redacted wherever it appears

```json
{
  "error": {
    "code": "server_error",
    "message": "The widget does not exist.",
    "http_status": 404,
    "method": "GET",
    "url": "https://dify.example.com/openapi/v1/widgets/w-1",
    "server": { "code": "not_found", "message": "The widget does not exist.", "status": 404 }
  }
}
```

#### Scenario: Exit code for a validation rejection

- **GIVEN** input missing a required field
- **WHEN** the command fails local validation
- **THEN** the envelope `code` is `input_invalid`, details carry the violations, and the exit code is 2
