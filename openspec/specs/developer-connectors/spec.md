# Developer Connectors and SDKs

## Purpose

Specify the connection and response contracts an integration author relies on when using QwenWork, WorkBuddy, the agent plugin, Node.js or PHP. Connector availability depends on a reachable Dify platform MCP service.

## Requirements

### Requirement: Connect a client to the platform service

A connector SHALL target the full platform MCP address with bearer authentication. Discovery SHALL expose operations allowed for that credential and keep connection failure distinct from an empty set of authorized apps.

#### Scenario: Configure QwenWork

- **GIVEN** a member has an accessible Dify deployment with platform MCP enabled
- **WHEN** the member configures Streamable HTTP at the host's /openapi/v1/mcp address and supplies a personal bearer credential
- **THEN** the connection can list tools and discover apps within the member's grant
- **AND** a missing or invalid credential fails authentication

#### Scenario: Configure WorkBuddy

- **GIVEN** the user enters the Dify host name and a supported token
- **WHEN** WorkBuddy connects
- **THEN** it addresses the platform MCP service over HTTPS on port 443 and an invalid token prompts reconnection

#### Scenario: A server cannot offer discovery

- **GIVEN** the MCP endpoint is unavailable or the configured address points to a different service
- **WHEN** the client attempts to list tools
- **THEN** discovery fails before invocation and does not establish that the workspace has no apps

#### Scenario: Use a restricted token

- **GIVEN** a workspace credential allows a selected workflow but cannot answer a human-input pause
- **WHEN** the agent starts that workflow and encounters a form
- **THEN** the client can follow the job but must wait for an eligible recipient to answer

### Requirement: Use the CLI release selected by the agent plugin

The agent plugin SHALL select its tested difyctl release for setup and ask before installing it. A plugin revision SHALL retain its selected CLI version independently of the revision suffix.

#### Scenario: A different CLI is already installed

- **GIVEN** the user's existing CLI differs from the plugin's selected version
- **WHEN** the user approves the plugin's setup and completes sign-in
- **THEN** the plugin uses its pinned CLI and reports the signed-in identity and workspace

### Requirement: Expose usable responses to Node.js and PHP callers

Both SDKs SHALL support sending a user file and consuming streaming output. Each SHALL preserve its native response and failure conventions so the caller can distinguish an answer from an error.

#### Scenario: Read Node.js events or collect text

- **GIVEN** the client requests a streamed chat answer
- **WHEN** the caller iterates the response or collects text from an equivalent stream
- **THEN** iteration exposes individual events and text collection returns the accumulated answer

#### Scenario: An error arrives inside a successful stream

- **GIVEN** a Node.js stream starts successfully and later contains an error event
- **WHEN** the caller iterates events or collects the complete text
- **THEN** iteration exposes the error event and text collection rejects with an API error instead of returning partial text as a success

#### Scenario: Read a Node.js request failure

- **GIVEN** the service rejects the request with a body, request identifier and retry information
- **WHEN** the Node.js client surfaces the failure
- **THEN** the error exposes the status code, response body and available request and retry metadata

#### Scenario: Consume PHP streaming and failure responses

- **GIVEN** a PHP caller uses a custom API base directory
- **WHEN** the caller requests streamed chat, completion or workflow output
- **THEN** the client preserves the base directory and returns a readable response before the entire stream finishes
- **AND** a failed HTTP request exposes the service response through the HTTP client's exception when available

#### Scenario: Use an uploaded file

- **GIVEN** a Node.js or PHP caller has a supported file for one end user
- **WHEN** the caller uploads it with the user identity
- **THEN** the upload result supplies a file identifier for a subsequent request by that user
