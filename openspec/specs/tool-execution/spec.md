# Tool Execution

## Purpose

Define the shared observable contract for Dify's tool subsystem across built-in, plugin, custom API, workflow, and MCP tools: unified provider and tool discovery, tool labels, parameter merging and secret protection, tool invocation and error normalization, and tool output message transformation and text aggregation. Built-in and plugin provider credential CRUD, visibility, 100-credential limits, OAuth client configuration, and credential RBAC/role gates are owned by workspace credential management; file lifecycle, signed tool-file storage/delivery, message-file attribution, and cross-user file access grants are out of scope (to be specified in a dedicated file specification); custom API, workflow-as-tool, and MCP contracts are owned by [Custom API Tools](../custom-api-tools/spec.md), [Workflow Tools](../workflow-tools/spec.md), and [MCP Client](../mcp-client/spec.md). Note: direct runtime lookup for plugin-typed tool references currently skips workspace credential resolution unlike built-in provider lookup (code-alignment TODO tracked separately).

## Requirements

### Requirement: Discover workspace tool providers and built-in tools

Any authenticated workspace member SHALL be able to list workspace tool providers (optionally filtered by `builtin`, `api`, `workflow`, or `mcp`), list built-in/plugin tools, and inspect tools of a specific built-in/plugin provider. Built-in and plugin listings SHALL apply deployment position include/exclude filters and sorting, while built-in provider icons SHALL remain publicly readable without authentication.

#### Scenario: Filtering and sorting workspace tool providers

- **GIVEN** a workspace with configured built-in/plugin, custom API, workflow, and MCP tool providers
- **WHEN** a workspace member lists workspace tool providers filtered by `builtin` or without a category filter
- **THEN** filtering by `builtin` returns only built-in/plugin providers passing position include/exclude filters, whereas omitting the filter aggregates all four categories sorted by position rules

#### Scenario: Resolving provider icons by provider type

- **WHEN** provider listings or icon lookups resolve icons for plugin, built-in, custom API, and workflow providers
- **THEN** plugin providers expose plugin-hosted icon references, built-in providers expose cacheable unauthenticated icon retrieval (default cache max age 3600 seconds), and API/workflow providers return emoji icons falling back to `{"background": "#252525", "content": "😁"}` when malformed

### Requirement: Expose the fixed tool label catalog and bind provider labels

Workspace members SHALL be able to retrieve the fixed catalog of 17 predefined tool categories. Custom API and workflow providers SHALL store mutable label bindings per workspace, discarding unrecognized category names and deduplicating retained labels, whereas built-in and plugin providers SHALL expose immutable labels declared in their provider metadata.

#### Scenario: Tool label catalog returns fixed categories and provider updates filter bindings

- **WHEN** a member lists workspace tool labels or updates labels on a custom API or workflow provider with `["search", "search", "nonexistent"]`
- **THEN** the label catalog returns the 17 predefined categories, and the provider binding stores only `["search"]`
- **AND** built-in and plugin providers read immutable labels from their manifest tags

### Requirement: Merge static and runtime parameters and protect secret inputs

Inspecting a tool SHALL merge static parameters with dynamic runtime parameters by matching `(name, form)`, overriding matching entries and appending new form parameters. Before execution, the runtime SHALL resolve form parameters from workflow variables or defaults, decrypt secret-input form parameters (retaining original values on decryption failure), and exclude non-LLM and file-typed parameters from LLM schemas.

#### Scenario: Secret form parameters are encrypted at rest and masked on read

- **GIVEN** a tool with a form parameter of type secret-input and value `"supersecret123"`
- **WHEN** the configuration is stored for an app or workflow node and later masked for display
- **THEN** the stored value is encrypted per workspace and masking returns `"su**********23"` (or all `*` for values of length 6 or less)
- **AND** when generating the LLM-calling schema for that tool, form parameters and file-typed parameters (`file`, `files`, `system_files`) are excluded

#### Scenario: Required file parameter is rejected in agent mode when files are unsupported

- **GIVEN** a tool declaring a required parameter of type `file`, `files`, or `system_files`
- **WHEN** an agent without file parameter support builds the tool runtime
- **THEN** runtime resolution rejects the configuration with a file-parameter-not-supported error

### Requirement: Coerce agent tool arguments and normalize invocation errors

In agent mode, raw string arguments SHALL bind directly when the tool has exactly one LLM-form parameter and otherwise parse as a JSON object before execution. Agent execution SHALL convert credential, not-found, parameter-validation, and invocation failures into error text with an empty attachment list, whereas generic/workflow invocation SHALL propagate exceptions and advance workflow call depth.

#### Scenario: Agent single-LLM-parameter string coercion and error conversion

- **GIVEN** a tool with exactly one LLM-form parameter `query`
- **WHEN** an agent invokes the tool with raw string `"latest news"`
- **THEN** the argument is bound as `{"query": "latest news"}`
- **AND** if a second LLM-form parameter exists and the caller passes a non-JSON string, argument parsing fails before execution
- **AND** if invocation raises a credential, parameter-validation, or tool-invoke error, agent execution returns the normalized error message and empty attachment list instead of raising

#### Scenario: Generic workflow invocation propagates exceptions and tracks call depth

- **GIVEN** a workflow tool invoked through generic execution at call depth `1`
- **WHEN** the tool executes and raises an invocation failure
- **THEN** call depth advances to `2` for the nested run and the exception propagates to the workflow caller rather than returning an error string

### Requirement: Normalize tool output messages and aggregate agent text

Tool output normalization SHALL convert emitted `image` URLs and `blob` payloads into image or binary links (degrading failed image downloads to error text), sanitize non-JSON Python values in structured JSON outputs, and preserve link outputs. Agent text serialization SHALL skip `variable` and suppressed JSON messages and deduplicate JSON payloads already present in text output.

#### Scenario: Image download failure degrades to text and non-JSON values are sanitized

- **GIVEN** a tool emitting an unreachable `image` URL and a JSON output containing Python timestamps, UUIDs, decimals, or raw bytes
- **WHEN** output message transformation runs
- **THEN** the failed image download degrades to an error text message instead of aborting output processing, and the structured output converts non-JSON values into JSON-safe types

#### Scenario: Deduplicating JSON output and skipping variables in agent serialization

- **GIVEN** an invocation emitting a `variable` message, an identical text and JSON payload `{"a": 1}`, and a JSON message marked `suppress_output`
- **WHEN** agent execution serializes tool outputs into a text response
- **THEN** the `variable`, suppressed JSON, and duplicate JSON payload are omitted from the resulting text string
