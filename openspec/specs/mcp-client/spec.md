# MCP Client

## Purpose

Define the observable contract for Dify acting as an MCP client to external MCP providers: workspace MCP provider connection CRUD and permissions, SSE and Streamable HTTP transport negotiation and discovery limits, OAuth 2.1 metadata discovery/DCR/PKCE flows and automatic auth retry, and MCP tool schema conversion, invocation, Enterprise identity forwarding, and output mapping. Shared tool catalog normalization is owned by [Tool Execution](../tool-execution/spec.md); exposing Dify apps as MCP servers is owned by [App MCP Server](../app-mcp-server/spec.md). Note: MCP tool execution currently injects stored OAuth bearer tokens only when custom headers are empty (unlike provider tool refresh, which always injects authorization), upstream `isError` flags on tool results are not automatically converted to tool failures, refreshing a provider's tool list currently mutates state over a read request, and MCP transport connections rely on outbound proxy enforcement without inspecting proxy block markers (code-alignment TODOs tracked separately).

## Requirements

### Requirement: Gate and manage workspace MCP provider connections

Workspace MCP mutations, auth initiation, detail reads, and tool refreshes SHALL require the MCP-management RBAC permission when RBAC is enabled (allowing workspace members when RBAC is disabled), while listing workspace MCP providers SHALL be open with sensitive fields redacted. Creation SHALL require an `http` or `https` server URL, enforce unique workspace name, server identifier, and URL hash, encrypt secrets, and coerce non-`off` identity forwarding to `off` outside Enterprise.

#### Scenario: Duplicate MCP provider name, server identifier, or URL hash is rejected

- **GIVEN** a workspace with an existing MCP provider using name `docs`, identifier `docs-mcp`, and URL `https://mcp.example.com/mcp`
- **WHEN** a member creates another MCP provider reusing any of `docs`, `docs-mcp`, or `https://mcp.example.com/mcp`
- **THEN** creation is rejected as a conflict and no provider is persisted

#### Scenario: Non-Enterprise deployments coerce identity forwarding to off

- **GIVEN** a Community or Cloud deployment
- **WHEN** a member creates or updates an MCP provider with `identity_mode` set to `idp_token`
- **THEN** the stored `identity_mode` is coerced to `off`

### Requirement: Probe changed MCP URLs outside locks and preserve masked secrets

Creating an MCP provider SHALL perform best-effort initial tool discovery outside the persistence transaction. Updating an MCP provider SHALL preserve unchanged masked headers and secrets, skip reconnection when the hidden URL placeholder or identical URL is submitted, and probe changed URLs without holding persistence locks, resetting `authed` to `false` and clearing tools and credentials on an authentication failure (`401`) or failing the update on connection errors.

#### Scenario: URL update probes connection without holding locks and resets auth on 401

- **GIVEN** an authenticated MCP provider with cached tools
- **WHEN** a member updates the server URL to a new endpoint that responds with `401 Unauthorized`
- **THEN** the provider updates to the new URL with `authed: false`, empty tool list, and cleared OAuth credentials
- **AND** submitting the hidden URL placeholder or the identical URL skips remote reconnection and preserves existing tools and credentials

### Requirement: Negotiate MCP transports, validate origins, and bound discovery

MCP clients SHALL interpolate `{{request.headers.<name>}}` placeholders inside active request contexts, select Streamable HTTP for `/mcp` paths, SSE for `/sse` paths, or SSE with Streamable HTTP fallback otherwise, enforce same-origin SSE `endpoint` events (1-second wait), manage Streamable HTTP sessions (`mcp-session-id`, `Last-Event-ID` resumption, and close termination), and reject `tools/list` responses exceeding 10,000 tools, 100 requests, or repeated cursors.

#### Scenario: SSE endpoint event from a different origin is rejected

- **GIVEN** an MCP provider URL `https://mcp.example.com/sse`
- **WHEN** the server emits an SSE `endpoint` event pointing to `https://evil.example.net/messages`
- **THEN** the SSE client rejects the connection for origin mismatch before sending JSON-RPC requests

#### Scenario: Paginated tool discovery stops on cursor loop or 10,000-tool limit

- **GIVEN** an MCP server whose `tools/list` response repeats a previously seen `nextCursor` or continues past 10,000 tools or 100 requests
- **WHEN** the MCP client discovers tools
- **THEN** discovery fails with a connection error rather than looping indefinitely

### Requirement: Authenticate MCP providers via OAuth discovery, PKCE, and single retry

On an HTTP or JSON-RPC `401` authentication failure, explicit authorization or runtime retry (at most once per operation, disabled during identity forwarding) SHALL discover OAuth 2.1 metadata under outbound network policy. `client_credentials` SHALL require pre-configured client credentials, whereas `authorization_code` SHALL run Dynamic Client Registration if unconfigured and PKCE (`S256`) with single-use 5-minute authorization state consumed at the unauthenticated OAuth callback.

#### Scenario: Runtime 401 triggers token refresh and single transparent retry

- **GIVEN** an authenticated MCP provider with a stored `refresh_token` whose `access_token` has expired
- **WHEN** the MCP client invokes a tool and receives an unauthorized response
- **THEN** the client refreshes tokens via the OAuth token endpoint, saves the new tokens, reconnects with the updated bearer header, and retries the tool call once
- **AND** if retry is already exhausted or identity forwarding is active, the authentication error is surfaced immediately

#### Scenario: OAuth callback rejects expired or replayed state

- **GIVEN** an OAuth state token that has expired after 5 minutes or was already consumed by an earlier callback
- **WHEN** the OAuth callback receives that `state`
- **THEN** the callback fails without modifying stored provider tokens

### Requirement: Convert MCP schemas, forward Enterprise identity, and map outputs

MCP parameters SHALL convert object JSON Schemas up to depth 10 (preserving raw schema constraints for `object`, `array`, and multi-type unions whose values bypass single-type casting) and omit `null` or whitespace-only arguments. Enterprise identity forwarding SHALL fail closed without user context and otherwise inject `X-Dify-SSO-Token`. Execution SHALL extract `_meta` usage, parse JSON-shaped `TextContent`, decode media/embedded resources, and map `structuredContent`.

#### Scenario: EE - Enterprise identity forwarding fails closed without user context

- **GIVEN** an Enterprise deployment and an MCP provider configured with `identity_mode: "idp_token"`
- **WHEN** an invocation runs without a user context
- **THEN** tool execution fails before opening a remote MCP connection
- **AND** when invoked with a valid user context, an `X-Dify-SSO-Token` header is issued for the provider URL audience and attached without overwriting custom headers

#### Scenario: MCP TextContent JSON parsing and structuredContent mapping

- **GIVEN** an MCP tool returning `TextContent` containing `'{"status":"ok"}'` and `structuredContent` `{"count": 3}`
- **WHEN** the tool has an output schema defined
- **THEN** the `TextContent` emits a structured JSON output and `structuredContent` emits a variable output for `count`

### Requirement: Preserve MCP resource links in tool observations

Execution SHALL expose resource links as JSON without fetching their URIs or disclosing private metadata.

#### Scenario: MCP resource links in tool results

- **GIVEN** a tool returns a `resource_link` on its own or alongside text
- **WHEN** the caller reads the tool observation
- **THEN** the tool emits a JSON message in content order with the URI, name and public resource metadata, and the observation retains the link and any text
- **AND** the tool does not fetch the link or forward `_meta` and arbitrary extension fields
