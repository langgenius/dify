# App MCP Server

## Purpose

Define the observable contract for exposing a Dify application as an MCP server: per-app MCP server configuration and server-code rotation, public MCP endpoint admission and opaque not-found handling, MCP protocol version negotiation and JSON-RPC dispatch, caller end-user and Enterprise SSO identity resolution, and app schema projection and execution. Connecting to external MCP providers is owned by [MCP Client](../mcp-client/spec.md); Knowledge Agent MCP and OpenAPI `/openapi/v1/mcp` are out of scope. Note: protocol errors raised after initial request parsing (such as unsupported notification methods or unavailable backing workflows) currently bypass the JSON-RPC error formatter (code-alignment TODO tracked separately).

## Requirements

### Requirement: Configure per-app MCP servers and rotate server codes

Reading an app's MCP server configuration SHALL require app layout view permission (returning an empty object when unconfigured); creating, updating, and rotating server codes SHALL require owner, admin, or editor (or the app-edit RBAC permission). Each visible app SHALL allow at most one server (conflict on duplicate), starting `active` with a unique 16-character server code, mirroring app `name`, inheriting app `description` when omitted, and preserving `status` when omitted on update.

#### Scenario: Read-only member can inspect while only editors and above can mutate or rotate

- **GIVEN** RBAC is disabled and an app exists in the workspace
- **WHEN** a `normal` member reads the app's MCP server versus creating one or rotating its server code
- **THEN** reading succeeds while creation and server-code rotation are rejected as forbidden

#### Scenario: Creating a duplicate MCP server returns conflict

- **GIVEN** an app that already has an MCP server record
- **WHEN** an editor attempts to create another MCP server for that app
- **THEN** creation is rejected as a conflict and the existing server code remains unchanged

### Requirement: Admit public MCP requests with opaque lookup and revalidated identity

The public App MCP endpoint SHALL admit requests only when the server code resolves to an `active` server (`normal` and `inactive` servers SHALL NOT serve calls) whose backing app matches in the same workspace, revalidating identity in the execution transaction. Any missing, inactive, or mismatched identity SHALL return an identical uncached not-found JSON-RPC `-32600` (`Server Not Found`) error with bounded request ID extraction (64 KiB body, depth 64).

#### Scenario: Inactive, missing, or rotated server code returns uniform opaque not-found error

- **GIVEN** an app MCP server whose status is `inactive` or `normal`, an unknown server code, or a previous server code after rotation
- **WHEN** a client sends a JSON-RPC request (even with malformed or oversized JSON) to the public App MCP endpoint
- **THEN** every case returns an uncached not-found response with `{"error":{"code":-32600,"message":"Server Not Found"},"id":...,"jsonrpc":"2.0"}` without leaking status or existence

### Requirement: Negotiate MCP protocol versions and dispatch JSON-RPC messages

The App MCP server SHALL support `initialize`, `ping`, `tools/list`, `tools/call`, and `notifications/initialized`. `initialize` SHALL negotiate `2024-11-05`, `2025-03-26`, or `2025-06-18` (defaulting to `2025-06-18`). Post-initialize requests SHALL default omitted `MCP-Protocol-Version` headers to `2025-03-26` and reject unsupported headers (`-32600`). `notifications/initialized` SHALL return accepted; parse errors SHALL fail (`-32601`/`-32602`) if `id` is present or return accepted otherwise.

#### Scenario: Protocol version negotiation and unsupported header rejection

- **GIVEN** an active App MCP server
- **WHEN** a client sends `initialize` requesting `"2024-11-05"` or `"2099-01-01"`, and later sends `tools/list` with header `MCP-Protocol-Version: 2099-01-01`
- **THEN** `initialize` negotiates `"2024-11-05"` or falls back to `"2025-06-18"` respectively
- **AND** `tools/list` with unsupported header `2099-01-01` fails with JSON-RPC error `-32600` (`Unsupported MCP-Protocol-Version: 2099-01-01`)

### Requirement: Preserve request IDs in responses

Responses to valid requests SHALL preserve the request ID's value and string or integer type.

#### Scenario: Responses preserve request IDs

- **GIVEN** an active App MCP server
- **WHEN** a client sends requests with IDs `"001"`, `"1"`, and integer `1`
- **THEN** success and error responses echo each ID with its original value and type

### Requirement: Resolve server-scoped end users and Enterprise forwarded SSO identity

On `initialize`, the server SHALL create a server-scoped `MCP` end user (`<clientInfo.name>@<clientInfo.version>`) if absent. On `tools/call`, when Enterprise MCP identity forwarding is enabled and `X-Dify-SSO-Token` is sent, the server SHALL verify the token against the app (rejecting invalid tokens with `-32600`) and run as an email-scoped `MCP` end user; otherwise it SHALL use the server-scoped end user, failing with `-32602` if uninitialized.

#### Scenario: EE - Invalid forwarded SSO token blocks execution while valid token isolates end user

- **GIVEN** an Enterprise deployment with MCP identity forwarding enabled and an active App MCP server
- **WHEN** a client sends `tools/call` with an invalid `X-Dify-SSO-Token`
- **THEN** the request returns JSON-RPC error `-32600` without executing the app
- **AND** when a valid token for `alice@example.com` is sent, execution runs as the app-scoped `MCP` end user for `alice@example.com`

#### Scenario: Calling tools/call before initialize without forwarded identity fails

- **GIVEN** a newly activated App MCP server with no prior `initialize` call and no `X-Dify-SSO-Token` header
- **WHEN** a client sends `tools/call` directly
- **THEN** the call fails with JSON-RPC `-32602` (`End user not found`)

### Requirement: Project app input forms and execute app modes through MCP

`tools/list` SHALL expose one tool named after the app, mapping `user_input_form` variables (excluding file and external-data fields) and prepending required `query` for chat/agent modes (omitted for `completion`/`workflow`). Versions `>= 2025-06-18` SHALL add `title`, `outputSchema`, and `structuredContent`. `tools/call` SHALL stream `agent-chat` (`agent_message` concatenation), return JSON outputs for `workflow` and `answer` otherwise, and map trigger-mode unavailability to `-32600`.

#### Scenario: Tool metadata and structured results depend on the MCP protocol version

- **GIVEN** an active `workflow` App MCP server
- **WHEN** a client calls `tools/list` and `tools/call` under negotiated version `2025-06-18` versus `2024-11-05`
- **THEN** `2025-06-18` includes `title`, `outputSchema`, and `structuredContent` alongside `TextContent` JSON outputs (and omits `query` from `inputSchema`)
- **AND** `2024-11-05` omits `title`, `outputSchema`, and `structuredContent`

#### Scenario: Chat and Agent apps require query and aggregate streaming agent messages

- **GIVEN** an active `agent-chat` App MCP server with an optional text variable `tone`
- **WHEN** a client calls `tools/list` and then `tools/call` with `{"query": "Hi", "tone": "brief"}`
- **THEN** `inputSchema` marks `query` as required and passes `query: "Hi"` with `inputs: {"tone": "brief"}` to app generation
- **AND** streaming `agent_message` events are concatenated into the `TextContent` answer
