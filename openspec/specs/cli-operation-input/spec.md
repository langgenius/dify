# CLI Operation Input

## Purpose

Define how the `difyctl` CLI assembles the input of a catalog operation from `--input` JSON sources and typed flags, validates it locally before any request is sent, encodes it as an HTTP request according to the catalog's `bind` table, and encodes local files and folders as multipart parts. How operations are discovered is owned by [CLI Command Discovery](../cli-command-discovery/spec.md); how responses render is owned by [CLI Operation Output](../cli-operation-output/spec.md). Operations and fields in this document are synthetic.

## Requirements

### Requirement: Build input from flags and JSON sources

The CLI SHALL accept operation input as a `--input` JSON object and as per-field flags, merging them shallowly with flags winning, then filling the workspace pin only for declared, absent fields.

#### Scenario: Input sources

- **GIVEN** operation `run.widget_record`
- **THEN** `--input` accepts an inline JSON object, `@file` to read one from a file, or `@-` to read one from stdin; a leading byte-order mark is ignored in each source; a non-object or unparsable document fails with `input_invalid` naming the source

#### Scenario: Merge precedence

- **GIVEN** operation `run.widget_record` declaring fields `query`, `limit` and `workspace_id`, with workspace `ws-1` pinned
- **WHEN** the user passes `--input '{"query": "a", "limit": 1}'` and `--limit 5`
- **THEN** the assembled input is `{"query": "a", "limit": 5, "workspace_id": "ws-1"}` — the flag wins over the `--input` object, and the pin fills only a field the schema declares and the input lacks; a typed `--workspace-id ws-other` always wins over the pin

#### Scenario: Flag typing

- **GIVEN** fields of various schema shapes typed as kebab-case flags (`--workspace-id` for `workspace_id`)
- **THEN** values coerce by shape: integer/number fields become numbers when the text parses as finite; booleans take only the literals `true`/`false`, with bare `--flag` meaning true and `--flag=false` meaning false; object, map, union and typed-list fields parse as JSON; everything else stays the raw string; and a list of scalar items is repeatable as one flag per item, accumulating in order

#### Scenario: Non-scalar file reference

- **GIVEN** field `inputs` typed as an object and file `vars.json` containing `{"seed": 1}`
- **WHEN** the user passes `--inputs @vars.json`
- **THEN** the assembled `inputs` is the parsed object `{"seed": 1}` — `@file` and `@-` resolve only on fields the schema declares as non-scalar, scalar fields keep the `@…` text literally, and an unreadable or non-JSON reference fails with `input_invalid` before any request

#### Scenario: Reserved field names

- **GIVEN** an operation field named `input`, `stream`, `only`, `output`, `verbose`, `json` or `help`
- **THEN** it cannot be typed as a flag and is passed through `--input` instead

### Requirement: Validate input without sending an operation

Before an operation request is sent, the CLI SHALL validate the assembled input against the operation's catalog input schema, rejecting failures with `input_invalid` and exit code 2, and SHALL NOT apply schema defaults, mutate the input or check string formats.

#### Scenario: Missing required field fails locally

- **GIVEN** operation `run.widget_record` requiring `app_id`
- **WHEN** the user runs it without `app_id`
- **THEN** the error message is `invalid input for "run widget_record"` with a hint pointing at the command's help, one detail per violation in the server's 422 detail shape — `type` (the validation keyword, such as `required`), `loc` (path segments) and `msg`, plus `field` naming the flag as typed, here `--app-id` — all violations are collected rather than stopping at the first, no HTTP request for the operation is sent, and the exit code is 2

#### Scenario: Unknown keys and formats

- **GIVEN** the same operation
- **WHEN** the user passes an extra field the schema does not declare, or a string violating a format
- **THEN** string formats are not checked locally; extra keys are passed through when the schema permits them, but a schema that forbids additional properties rejects them — format enforcement and final judgment belong to the server

#### Scenario: JSON pointer decoding

- **GIVEN** a schema with properties named `a/b` or `~1`
- **WHEN** validation reports violations inside them
- **THEN** `loc` carries the original property names with JSON Pointer escapes decoded, including empty-string keys

### Requirement: Encode the catalog bindings as an HTTP request

The CLI SHALL place every input key into path, query, body or file parts exactly as the operation's `bind` table directs, failing on an unsupported bind value before any byte of the request exists.

#### Scenario: GET with repeated query parameters

- **GIVEN** operation `get.widget_record` (GET) with bind `{widget_id: path, tags: query}` and input `{"widget_id": "w 1", "tags": ["a", "b"]}`
- **WHEN** the request is encoded
- **THEN** `{widget_id}` in the path is replaced by the percent-encoded `w%201`, the URL carries `tags=a` and `tags=b` as separate parameters — scalar values and each repeated array element are stringified before URL encoding, arrays repeat as one parameter per item, null or undefined values are omitted — and no body is sent

#### Scenario: Placement rules

- **GIVEN** any operation input
- **THEN** path values substitute `{field}` placeholders percent-encoded, query values URL-encode as parameters, body values form the JSON body with undefined entries omitted, a key missing from `bind` falls back to query for GET/DELETE and to body otherwise, and the body is `application/json` unless file values force multipart — a bodyless method sends no body when no body keys exist

#### Scenario: Validation failure means no request

- **GIVEN** input that fails local validation or a bind value outside `path`/`query`/`body`/`file`
- **WHEN** the command runs
- **THEN** the failure is reported before dispatch and zero HTTP requests for the operation are sent

### Requirement: Encode local files and folders

A non-null value on a file-bound key SHALL produce a `multipart/form-data` request: body fields as JSON-text parts, file parts named exactly `field`, `field[]`, `field[key]` or `field[key][]`, with folder expansion for directory values.

#### Scenario: Object-of-files encoding

- **GIVEN** input `{"files": {"doc": "./report.pdf", "pages": ["1.png", "2.png"]}}` for file-bound field `files`
- **WHEN** the request is encoded
- **THEN** the multipart body has parts `files[doc]` (report.pdf), `files[pages][]` twice (1.png, 2.png), and every non-file body field as a JSON-text part under its own name; file values are path strings, arrays of paths, or objects mapping names to paths or arrays, and null or absent file fields are omitted entirely

#### Scenario: Folder expansion skips junk

- **GIVEN** a folder `bundle/` containing `spec/main.md`, `.DS_Store` and `__MACOSX/spec/x`
- **WHEN** the folder is passed as the whole value of file field `bundle`
- **THEN** exactly one file part is sent, named `bundle[spec/main.md]` with the file's bytes and base name — expansion walks regular files recursively in sorted order, skipping `.DS_Store`, `Thumbs.db`, `desktop.ini` and anything under `__MACOSX`

#### Scenario: Folder and file errors

- **GIVEN** a folder containing a symlink, no files, or a relative path containing `[` or `]` — or a folder passed where a single file belongs — or an unreadable file path
- **WHEN** the request is encoded
- **THEN** encoding fails with `input_invalid` before the request is sent

#### Scenario: End-to-end replay from catalog to HTTP

- **GIVEN** catalog operation `import.widget_bundle` (POST `/openapi/v1/workspaces/{workspace_id}/bundles`, kind `object`) with input properties `workspace_id` (bind `path`), `bundle` (bind `file`) and `label` (bind `body`), and a user pinned to workspace `ws-1`
- **WHEN** the user runs `difyctl import widget_bundle --bundle ./pkg.zip --label demo`
- **THEN** the CLI validates `{"bundle": "./pkg.zip", "label": "demo", "workspace_id": "ws-1"}` locally, then sends `POST /openapi/v1/workspaces/ws-1/bundles` as multipart with file part `bundle` carrying pkg.zip and JSON-text part `label` of `"demo"`; had validation failed, no request would have been sent
