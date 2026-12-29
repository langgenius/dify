# Knowledge Agent Connections

## Purpose

Agent connections let a workspace member give their own agents (Claude Code, Codex, or any MCP client) read access to Agent Knowledge Bases they can already read, through an MCP server that acts as that member. The capability guarantees that a connection can never read more than the member can read at the moment of each request, that workspace admins and knowledge base managers can switch agent access off at their level, and that the MCP server offers no way to change anything. It does not cover how knowledge bases are shared or where their "Personal agents" setting is edited ([knowledge-spaces](../knowledge-spaces/spec.md)), what the knowledge service finds for a search, an exact-text search or a read before the MCP server bounds and formats it (`knowledge-fs: openspec/specs/retrieval/spec.md`; see also [knowledge-retrieval](../knowledge-retrieval/spec.md) and [knowledge-documents](../knowledge-documents/spec.md)), or how Tidy findings arise ([knowledge-tidy](../knowledge-tidy/spec.md)).

## Requirements

### Requirement: Offer connection setup from the MCP Connector panel

The knowledge base list SHALL offer an "MCP Connector" panel that shows the server URL of the MCP endpoint, copyable commands that add the server to Claude Code and to Codex, the member's own connections, and "Create personal token". When the deployment does not offer agent connections the panel SHALL say so and show nothing else. A failed load SHALL show an error with a Retry button.

#### Scenario: Open the panel

- **WHEN** a member opens "MCP Connector" in a workspace where agent connections are available
- **THEN** the panel shows the server URL, the Claude Code and Codex commands containing that URL, and "My connections" listing the member's authorized agents and personal tokens

#### Scenario: No connections yet

- **WHEN** the member has no live connection in the workspace
- **THEN** "My connections" reads "No connected agents or personal tokens."

#### Scenario: Deployment switch off

- **WHEN** a member opens the panel on a deployment where agent connections are disabled
- **THEN** the panel reads "Agent connections aren't available on this deployment." and offers no commands, connections or token creation

#### Scenario: Workspace switch off

- **WHEN** a member opens the panel in a workspace whose admins turned agent connections off
- **THEN** a notice that an admin turned agent connections off is shown and "Create personal token" is disabled

### Requirement: Connect an agent by browser authorization

An agent that starts the OAuth authorization flow SHALL bring the member to a consent page in the web app, after sign-in when needed, where the member chooses the knowledge bases. Allowing SHALL send the browser back to the agent with a one-time code for exactly the chosen knowledge bases; cancelling SHALL send it back with `error=access_denied` and grant nothing. Once a decision is sent, neither button SHALL be usable again.

#### Scenario: Approve chosen knowledge bases

- **GIVEN** a signed-in member opened a valid authorization request
- **WHEN** the member ticks two knowledge bases and presses "Allow"
- **THEN** the browser is redirected to the agent's redirect address with a code, and the resulting connection can read those two knowledge bases only

#### Scenario: Deny

- **WHEN** the member presses "Cancel"
- **THEN** the browser is redirected to the agent with `error=access_denied` and no code, and no connection is created

#### Scenario: Not signed in

- **WHEN** the consent page is opened without a session
- **THEN** the member is asked to sign in through a sign-in link that returns to the same authorization request after sign-in

#### Scenario: Invalid or expired request

- **WHEN** the authorization request names an unknown client, an unregistered redirect address, or lacks a PKCE S256 challenge
- **THEN** the page shows "This connection request can't be used" with the error code instead of the consent form, and offers no Allow button

#### Scenario: Double submit

- **WHEN** the member presses "Allow" and the redirect has not completed yet
- **THEN** both buttons are disabled and no second decision can be sent

#### Scenario: What the consent page says

- **WHEN** a signed-in member opens a valid authorization request
- **THEN** the page names the agent, states that it wants to use Dify Knowledge as the member, and shows the workspace and a choice of knowledge bases
- **AND** it says what the agent may do: "Search and read the knowledge bases you choose, as you"

#### Scenario: Nothing chosen yet

- **WHEN** no knowledge base is chosen on the consent page
- **THEN** "Allow" is disabled until at least one knowledge base is chosen

### Requirement: Name the agent and the workspace honestly on the consent page

When the agent's redirect address is on the member's own device (a loopback address), the consent page SHALL name the agent and "this device" and SHALL NOT show the loopback address or port; otherwise it SHALL show the host the browser will return to. A member who belongs to more than one workspace SHALL be able to pick the workspace on the consent page, and the connection SHALL belong to the workspace shown when the member allows.

#### Scenario: Local agent

- **GIVEN** an agent whose redirect address is `http://127.0.0.1:{port}/callback`
- **WHEN** the consent page is shown
- **THEN** the return is described as "you'll return to {agent} on this device" and no address or port appears

#### Scenario: Hosted agent

- **GIVEN** an agent whose redirect address is on `agent.example.com`
- **WHEN** the consent page is shown
- **THEN** the description says the member will return to `agent.example.com`

#### Scenario: Member of one workspace

- **WHEN** the member belongs to a single workspace
- **THEN** the workspace is shown as text, without a selector

#### Scenario: Pick another workspace

- **GIVEN** a member who belongs to more than one workspace
- **WHEN** the member picks another workspace on the consent page
- **THEN** the member's current workspace is switched and the request is reloaded for it

#### Scenario: Workspace changed after the consent page opened

- **GIVEN** a consent page that shows one workspace, and a member who has since switched to another
- **WHEN** the member allows the agent
- **THEN** it is refused with `workspace_changed`, no connection is created, and the page asks the member to reload

### Requirement: Limit what a connection can be given

A connection SHALL cover 1 to 100 knowledge bases the member can currently read with personal agents enabled. The picker SHALL list bases with personal agents disabled but prevent their selection. An invalid selection SHALL be refused with an error naming the offending bases. Turning off the workspace switch SHALL block new connections. A member SHALL have at most 50 agents signed in to the MCP server at once. Personal tokens SHALL NOT count.

#### Scenario: Blocked knowledge base in the picker

- **GIVEN** a knowledge base the member can read has personal agents turned off
- **WHEN** the member opens the picker
- **THEN** that knowledge base is listed, greyed out with the note "Personal agents are turned off for this knowledge base", and cannot be ticked

#### Scenario: A chosen knowledge base became unavailable

- **GIVEN** the member ticked a knowledge base that was unshared before they pressed "Allow"
- **WHEN** the decision is sent
- **THEN** it is refused with `invalid_knowledge_bases` because the choice includes a knowledge base the member cannot read, the page reads "These knowledge bases aren't available to you: {names}", and no code is issued

#### Scenario: More than 100 knowledge bases

- **WHEN** a request chooses 101 knowledge bases, or none
- **THEN** it is refused as invalid and no connection is created or changed

#### Scenario: Workspace switched off during consent

- **GIVEN** the workspace switch is off
- **WHEN** the consent page is shown
- **THEN** the notice that an admin turned agent connections off replaces the picker and "Allow" is disabled, while "Cancel" still returns to the agent

#### Scenario: A chosen knowledge base has personal agents turned off

- **WHEN** a choice includes a knowledge base that has personal agents turned off
- **THEN** it is refused with `knowledge_base_agent_access_blocked`, and the refusal names the offending knowledge bases

#### Scenario: Select all

- **GIVEN** the picker lists knowledge bases of which some have personal agents turned off
- **WHEN** the member presses "Select all"
- **THEN** only the selectable knowledge bases are selected

#### Scenario: New connection while the workspace switch is off

- **WHEN** a member tries to create a connection while the workspace switch is off
- **THEN** it is refused with `agent_access_disabled`

#### Scenario: Too many signed-in agents

- **GIVEN** a member who already has 50 agents signed in to the MCP server
- **WHEN** the member allows another agent
- **THEN** it is refused with `sign_in_limit_reached`, and the page names the limit and links to where signed-in agents are disconnected
- **AND** allowing one of the 50 agents again still works, because it replaces that agent's connection

#### Scenario: Agents approved together at the limit

- **GIVEN** a member with 49 agents signed in, who allowed two more agents before either finished signing in
- **WHEN** both agents redeem their authorization codes
- **THEN** the first is signed in, and the second is refused with `invalid_grant` and stores nothing, so the member never holds more than 50

### Requirement: Replace the earlier connection when the same agent authorizes again

By design, when a member authorizes the same agent client again in the same workspace, the new authorization SHALL replace the earlier connection of that member, agent and workspace: the earlier connection and its tokens stop working when the new one is issued, and only the new one is listed, with the newly chosen knowledge bases. Connections of the same agent in another workspace, connections of other agents, and personal tokens SHALL be unaffected.

#### Scenario: Authorize again with a different choice

- **GIVEN** a member connected an agent to knowledge bases A and B
- **WHEN** the member authorizes the same agent again in the same workspace and chooses only C
- **THEN** one connection for that agent is listed, it can read C only, and the access token issued by the first authorization is rejected as invalid

#### Scenario: Same agent in another workspace

- **GIVEN** a member connected an agent in workspace 1
- **WHEN** the member authorizes the same agent in workspace 2
- **THEN** the connection in workspace 1 keeps working

### Requirement: Create personal access tokens shown once

A member SHALL be able to create a personal token for agents and scripts that cannot sign in through a browser, by giving a name, choosing knowledge bases under the same rules as any connection, and choosing an expiration. The token SHALL be shown exactly once, in a dialog that closes only on an explicit acknowledgment and that also shows how to configure Claude Code and Codex with the token.

#### Scenario: Create with the default lifetime

- **WHEN** a member names a token, ticks one knowledge base and presses "Create token"
- **THEN** a token starting with `dfoa_` is shown once, and "My connections" lists a personal token expiring in 30 days

#### Scenario: Never-expiring token

- **WHEN** a member chooses "Never" as expiration
- **THEN** the connection is listed with expiration "Never" and keeps working until it is deleted

#### Scenario: Custom lifetime left empty

- **WHEN** a member chooses "Custom" and clears the number of days
- **THEN** "Create token" is disabled, so an empty custom lifetime never creates a never-expiring token

#### Scenario: Lifetime out of range

- **WHEN** an API caller asks for a lifetime of 0 or 366 days, or a name longer than 100 characters
- **THEN** the request is refused and no token is created

#### Scenario: Expired token

- **GIVEN** a personal token whose expiration date has passed
- **WHEN** an agent uses it
- **THEN** the request is rejected as an invalid token and the connection is no longer listed

#### Scenario: Name and expiration choices

- **WHEN** a member fills in "Create personal token"
- **THEN** the name is 1 to 100 characters after trimming, and the expiration is 30 days (default), 1 day, 7 days, never, or a custom number of days from 1 to 365

#### Scenario: The token dialog

- **WHEN** a token was created
- **THEN** the dialog showing it cannot be dismissed by clicking outside and closes only with "I've saved this token", and afterwards only the last 4 characters of the token are shown
- **AND** the dialog shows how to configure Claude Code and Codex with the token through the `KNOWLEDGE_MCP_TOKEN` environment variable

### Requirement: Let members review, narrow and end their connections

"My connections" SHALL list the member's live connections in the current workspace, newest first; revoked and expired connections SHALL NOT be listed. The owner, and nobody else, including workspace admins, SHALL be able to change which knowledge bases a connection may read, under the same rules as when creating one. The owner SHALL be able to disconnect an authorized agent or delete a personal token after a confirmation that states access is lost immediately.

#### Scenario: Narrow a connection

- **GIVEN** a connection that can read knowledge bases A and B
- **WHEN** its owner edits it, unticks B and saves
- **THEN** the agent's next request for B is answered as not available while A still works

#### Scenario: Delete a personal token

- **WHEN** the owner deletes a personal token and confirms "Delete personal access token?"
- **THEN** the token is rejected on its next use and disappears from the list

#### Scenario: Someone else's connection

- **WHEN** a member, even a workspace admin, tries to change the knowledge bases of another member's connection
- **THEN** the request is refused with `permission_denied` and the connection is unchanged

#### Scenario: Connection ended while being edited

- **GIVEN** a connection is revoked or expires while its owner has the edit dialog open
- **WHEN** the owner saves
- **THEN** the save answers that the connection was not found and nothing is written

#### Scenario: What a connection shows

- **WHEN** a member opens "My connections"
- **THEN** each connection is listed with its kind (authorized agent or personal token), name, knowledge bases and expiration

#### Scenario: Connection holds knowledge bases it can no longer have

- **GIVEN** a connection holds knowledge bases that are no longer available to the member or have personal agents turned off
- **WHEN** its owner opens the edit dialog and saves
- **THEN** the dialog says so and saving drops those knowledge bases

### Requirement: Give workspace admins a workspace switch and oversight

Workspace owners and admins SHALL see a "Workspace access" section with the switch "Allow members to connect personal agents" (on by default) and a "Member connections" list of other members' live connections, and SHALL be able to disconnect any member's connection after confirmation. Turning the switch off SHALL block agent access across the workspace until it is turned back on. Other members SHALL NOT see this section and SHALL be refused by the API.

#### Scenario: Switch the workspace off and on

- **GIVEN** a member has a working personal token
- **WHEN** an admin turns the workspace switch off
- **THEN** new connections cannot be created and the token's next request, like that of every existing connection, is refused with `agent_access_disabled` (HTTP 403); after the admin turns it back on, the same token works again without reconnecting

#### Scenario: Admin disconnects a member's agent

- **WHEN** an admin disconnects a member's connection and confirms
- **THEN** that connection's next request is rejected as an invalid token

#### Scenario: Non-admin

- **WHEN** a member who is not a workspace owner or admin opens the panel or calls the workspace endpoints
- **THEN** the "Workspace access" section is not shown and the API refuses with `permission_denied`

#### Scenario: Member connections list

- **WHEN** a workspace owner or admin opens "Member connections"
- **THEN** each of the other members' live connections is listed with member, client and last use

### Requirement: Recompute access on every request from four conditions

For every request, the knowledge bases a connection can use SHALL be exactly those that satisfy all of: chosen for the connection; readable by the member right now under the knowledge base's current sharing and roles; personal agents not turned off for that knowledge base; and agent access enabled for the workspace and the deployment. Nothing SHALL be cached between requests. A knowledge base outside this set SHALL behave as if it did not exist for the connection.

#### Scenario: Sharing is withdrawn

- **GIVEN** a connection that can read a knowledge base
- **WHEN** the member loses read permission on that knowledge base
- **THEN** the connection's next tool call for it is answered as not available, without any change to the connection

#### Scenario: Personal agents turned off for one knowledge base

- **GIVEN** a connection with knowledge bases A and B
- **WHEN** a manager turns "Personal agents" off for B
- **THEN** the next `list_knowledge_bases` returns A only, with a note that 1 chosen knowledge base is no longer available

#### Scenario: A knowledge base the member can read but did not choose

- **WHEN** an agent calls a tool with the id of a knowledge base that the member can read but that was not chosen for the connection
- **THEN** the call returns the "not available to this connection" error and nothing is read

#### Scenario: Member leaves the workspace

- **WHEN** the member is removed from the workspace or their account is deactivated
- **THEN** the next request of each of their connections in that workspace is rejected as an invalid token

#### Scenario: Same answer whatever the reason

- **WHEN** a tool call names a knowledge base outside the set, whether or not it exists, and whether it was never chosen, was unshared or was blocked
- **THEN** it is answered with the same "not available to this connection" error in every case, and that knowledge base is absent from `list_knowledge_bases`

#### Scenario: A change applies to the next request

- **WHEN** any of the four conditions changes for a knowledge base
- **THEN** the change applies to the connection's next request, because nothing is cached between requests

#### Scenario: Condition restored

- **GIVEN** a knowledge base left a connection because personal agents were turned off for it or it was unshared, which did not end the connection
- **WHEN** the condition is restored
- **THEN** the knowledge base returns to the connection

### Requirement: Make revocation effective on the next request

Disconnecting or deleting a connection, replacing it, its expiry, an agent revoking its own token, and removing the member SHALL each take effect on the very next request made with that connection's token; no request SHALL succeed on a cached decision. A rejected token SHALL receive HTTP 401 with `invalid_token` and a challenge that tells the agent how to sign in again.

#### Scenario: Revoked personal token

- **GIVEN** a personal token that just listed documents successfully
- **WHEN** its owner deletes it and the agent calls again
- **THEN** the call is answered 401 with `error="invalid_token"` in the `WWW-Authenticate` header and no knowledge data

#### Scenario: Agent revokes its own token

- **WHEN** an agent calls the revocation endpoint with its access token or its refresh token
- **THEN** the whole connection ends, and the endpoint answers 200 whether or not the token was known

### Requirement: Issue short-lived tokens that rotate and end the connection on reuse

Browser authorization SHALL issue a short-lived access token and a longer-lived refresh token. Refresh SHALL replace both tokens and invalidate the old access token. Reusing a refresh token or authorization code SHALL end the connection. The connection SHALL end when its newest refresh token expires. Refresh SHALL fail if the member is no longer active in the workspace.

#### Scenario: Refresh rotates both tokens

- **WHEN** an agent exchanges its refresh token
- **THEN** it receives a new access token and a new refresh token, and the previous access token is rejected from then on

#### Scenario: Refresh token used twice

- **GIVEN** a refresh token that was already exchanged
- **WHEN** it is presented again
- **THEN** the request is refused with `invalid_grant` and every token of the connection stops working

#### Scenario: Authorization code replayed

- **WHEN** an authorization code is redeemed a second time, even concurrently with the first redemption
- **THEN** the second attempt is refused with `invalid_grant` and the connection issued by the first redemption is ended

#### Scenario: Wrong PKCE verifier

- **WHEN** a code is presented with a verifier that does not match its challenge
- **THEN** no token is issued and the code cannot be used again

#### Scenario: Token lifetimes

- **WHEN** browser authorization issues tokens
- **THEN** the access token is valid for 1 hour and the refresh token for 30 days, or for the 1 to 365 days the operator configured

#### Scenario: Authorization code limits

- **WHEN** an authorization code is issued
- **THEN** it is valid for 60 seconds, for one use, and only for the client, redirect address and PKCE verifier it was issued for

#### Scenario: Refresh after leaving the workspace

- **GIVEN** the member is no longer an active member of the workspace
- **WHEN** the agent exchanges its refresh token
- **THEN** the refresh is refused

#### Scenario: Refresh token lapsed unused

- **GIVEN** an authorized agent whose refresh token lapsed unused
- **WHEN** the agent needs access again
- **THEN** it has to authorize again, and the lapsed connection is no longer listed

### Requirement: Accept only safe clients

The authorization server SHALL accept only public clients identified by dynamic registration or an HTTPS metadata document and SHALL require PKCE with S256. Clients SHALL list at least one redirect and limit registration or metadata to 5 KiB. Redirects SHALL use HTTPS except that loopback may use HTTP. Matching SHALL be exact except for loopback ports. Operators MAY disable dynamic registration or restrict metadata hosts. Existing connections SHALL keep working.

#### Scenario: Plain HTTP redirect to a remote host

- **WHEN** a client registers `http://example.com/callback` as a redirect address
- **THEN** registration is refused with `invalid_redirect_uri`

#### Scenario: Loopback port differs

- **GIVEN** a client registered `http://127.0.0.1:3000/callback`
- **WHEN** it starts an authorization with `http://127.0.0.1:51789/callback`
- **THEN** the request is accepted

#### Scenario: Number of redirect addresses

- **WHEN** a client names redirect addresses in its registration or its metadata document
- **THEN** it names at least 1, with no upper count, and is refused when the registration or document is larger than 5 KiB

#### Scenario: Registration turned off

- **GIVEN** the operator turned dynamic registration off
- **WHEN** a client registers, or a client that registered earlier starts a new authorization
- **THEN** it is refused

#### Scenario: Client from a host that is not allowed

- **GIVEN** the operator limited the hosts client metadata documents may come from
- **WHEN** a client on any other host starts an authorization
- **THEN** it is refused with `invalid_client` and its metadata document is not fetched

#### Scenario: Metadata document changes after a client signed in

- **GIVEN** a client whose metadata document was fetched more than a day ago
- **WHEN** it starts an authorization and its metadata host cannot be reached
- **THEN** the copy fetched earlier is used
- **AND** when the host answers with a document that is not valid, the request is refused with `invalid_client` and the earlier copy is not used

### Requirement: Accept only safe requests at the MCP endpoint

The MCP endpoint SHALL refuse requests whose `Origin` header is not an allowed origin of the deployment, SHALL accept requests without an `Origin`, as sent by command-line agents, and SHALL refuse oversized bodies. Knowledge-agent tokens SHALL be accepted only by this MCP endpoint, and this endpoint SHALL accept no other kind of token.

#### Scenario: Browser page from another site

- **WHEN** a request to the MCP endpoint carries an `Origin` that is not a configured origin of the deployment
- **THEN** it is refused with HTTP 403 `forbidden_origin` before any token is examined

#### Scenario: Allowed origins

- **WHEN** a request to the MCP endpoint carries an `Origin` header
- **THEN** it is accepted only when the origin is one of the deployment's configured public origins, or a loopback origin when the deployment has configured none

#### Scenario: Oversized body

- **WHEN** a request body exceeds 1 MiB
- **THEN** it is refused with HTTP 413 without being read in full

#### Scenario: Token of another kind

- **WHEN** a knowledge-agent token is presented to another API or MCP server of the product, or any other token, including one issued for another MCP server, to this MCP endpoint
- **THEN** it is rejected

### Requirement: Rate limit client registration

Dynamic client registration SHALL be limited per caller address and for the whole deployment, counting refused attempts as well. A caller over a limit SHALL receive HTTP 429 with a `Retry-After` header giving the seconds until the window reopens. A dynamically registered client that completes no sign-in for 30 days and has no live connection MAY be forgotten and then has to register again.

#### Scenario: Per-address limit

- **GIVEN** registration is limited to 20 attempts per hour per caller address, refused attempts included
- **WHEN** one address makes a 21st registration attempt within an hour
- **THEN** it is answered 429 `slow_down` with `Retry-After`, and later attempts do not extend the window

#### Scenario: Deployment ceiling

- **GIVEN** registration is limited to 400 attempts per hour for the whole deployment
- **WHEN** registrations from many addresses exceed 400 within an hour
- **THEN** further attempts are answered 429 `temporarily_unavailable` with `Retry-After`

### Requirement: Rate limit each connection's requests

Requests to the MCP endpoint SHALL be limited per access token, counted in one-minute windows shared by all API replicas, by the same deployment setting that limits the product's other bearer-token APIs. A request over the limit SHALL be answered HTTP 429 with a `Retry-After` header and SHALL NOT run a tool. The limit SHALL be counted before the token is checked.

#### Scenario: A connection exceeds its minute budget

- **GIVEN** a connection whose token has made as many requests in the current minute as the deployment allows
- **WHEN** the agent sends another tool call
- **THEN** it is answered 429 with `Retry-After`, no tool runs, and calls succeed again once the window reopens

#### Scenario: One busy connection does not slow another

- **WHEN** one connection is being refused for exceeding its budget
- **THEN** a different connection of the same member, which has its own token, is still served

#### Scenario: Default limit and switching it off

- **WHEN** the operator has not changed the deployment setting
- **THEN** each token is limited to 500 requests per minute
- **AND** when the operator sets it to 0, the limit is turned off

#### Scenario: Revoked or unknown token

- **WHEN** requests arrive with a revoked or unknown token
- **THEN** they are counted before the token is checked, and count against that token value only

### Requirement: Serve a stateless, read-only MCP endpoint

The MCP server SHALL be reachable by `POST` at the server URL shown in the panel and SHALL challenge a request without a bearer token. It SHALL advertise only tools marked read-only, non-destructive and idempotent, and SHALL offer no tool, resource or prompt that creates, changes, uploads, deletes, reindexes or reviews anything. While the deployment switch or the Agent Knowledge Base feature is off, the endpoint SHALL answer 404.

#### Scenario: List tools

- **WHEN** a connected agent sends `tools/list`
- **THEN** it receives exactly 11 tools, each with `readOnlyHint: true` and `destructiveHint: false` and marked idempotent: `list_knowledge_bases`, `search`, `grep`, `browse`, `read_path`, `list_documents`, `get_document`, `get_document_outline`, `read_document`, `read_chunk` and `list_tidy_findings`

#### Scenario: No token

- **WHEN** an MCP client posts without an `Authorization` header
- **THEN** it receives 401 with a `WWW-Authenticate: Bearer` challenge pointing to the discovery document (the resource metadata URL) and naming the `knowledge:read` scope, so that an MCP client can start browser authorization by itself

#### Scenario: Attempt to write

- **WHEN** an agent calls a tool name that is not one of the 11, such as one that would upload or delete
- **THEN** the call is answered with an "Unknown tool" error and nothing is changed

#### Scenario: Unsupported protocol version

- **WHEN** a request other than `initialize` carries an unsupported `MCP-Protocol-Version` header
- **THEN** it is answered 400 with an invalid-request error

#### Scenario: Feature disabled

- **WHEN** the deployment switch for agent connections is off
- **THEN** the MCP endpoint and its discovery document answer 404
- **AND** client registration, which every MCP server of the deployment shares, answers 404 once none of them is on

#### Scenario: Messages, notifications and other methods

- **WHEN** a client posts to the endpoint
- **THEN** each JSON-RPC message is answered with a JSON response and each notification with HTTP 202
- **AND** `GET` and `DELETE` are answered 405

### Requirement: Keep a strict tool argument contract

Every tool except `list_knowledge_bases` SHALL take `knowledgeBaseId`. Argument names SHALL be exactly the advertised camelCase names (`knowledgeBaseId`, `documentId`, `nodeId`, `maxResults`); unknown arguments and snake_case spellings SHALL be rejected. The advertised input schema of each tool SHALL be the same contract that is enforced. Paths SHALL start with `/knowledge`, `/sources` or `/evidence`.

#### Scenario: Snake-case argument

- **WHEN** an agent calls `list_documents` with `knowledge_base_id` instead of `knowledgeBaseId`
- **THEN** the result is an error starting with "Invalid arguments:" that names the offending field, and nothing is read

#### Scenario: Out-of-range limit

- **WHEN** an agent calls `search` with `maxResults: 500`
- **THEN** the result is an "Invalid arguments:" error

#### Scenario: Path outside the readable roots

- **WHEN** an agent calls `browse` with a path that does not start with `/knowledge`, `/sources` or `/evidence`
- **THEN** the result is an "Invalid arguments:" error

#### Scenario: Default search

- **WHEN** an agent calls `search` with only `knowledgeBaseId` and `query`
- **THEN** it receives at most 10 passages, each with `nodeId`, score, document title, revision and link, section path and text, and the mode that was used

#### Scenario: Search arguments

- **WHEN** an agent calls `search`
- **THEN** besides `knowledgeBaseId` it takes `query` (1 to 4,000 characters), optional `mode` (`fast`, `deep` or `research`; omitted means the knowledge base's default) and `maxResults` (1 to 50, default 10)

#### Scenario: Grep, browse and read_path arguments

- **WHEN** an agent calls `grep`, `browse` or `read_path`
- **THEN** `grep` takes `pattern` (literal text, 1 to 1,000 characters), optional `path`, `limit` (1 to 50, default 20) and `cursor`
- **AND** `browse` takes optional `path` (default `/knowledge`), `limit` (1 to 100, default 50) and `cursor`
- **AND** `read_path` takes `path` and optional `cursor`

#### Scenario: Document tool arguments

- **WHEN** an agent calls a document tool
- **THEN** `list_documents` takes optional `limit` (1 to 100, default 50) and `cursor`
- **AND** `get_document` and `get_document_outline` take `documentId`
- **AND** `read_document` takes `documentId`, optional `revision` and `cursor`, and `read_chunk` takes `nodeId`

#### Scenario: Tidy findings arguments

- **WHEN** an agent calls `list_tidy_findings`
- **THEN** it takes optional `kind`, `status` (default `open`) and `cursor`

### Requirement: Bound results and page them

Tool results SHALL be bounded so that one response stays small. Whenever content was cut or more results matched than were returned, the result SHALL carry `truncated: true`. Tools that page SHALL return `nextCursor` when more is available, to be passed back as `cursor`. Results that name a document SHALL include a link to it in the web app, and `list_tidy_findings` SHALL include a link to the review page.

#### Scenario: Long passages

- **WHEN** a search matches passages longer than the per-passage bound
- **THEN** each returned text is cut to the bound, ends with "…", and the result carries `truncated: true`

#### Scenario: More matches than requested

- **WHEN** more passages match than `maxResults`
- **THEN** only `maxResults` are returned and the result carries `truncated: true`

#### Scenario: Reading a long document

- **WHEN** an agent calls `read_document` and the response includes `nextCursor`
- **THEN** calling again with that `cursor` returns the following passages of the same revision

#### Scenario: Document still processing

- **WHEN** an agent calls `read_document` or `get_document_outline` for a document that has no published revision yet
- **THEN** the result is an error saying the document has no readable revision yet and may still be processing

#### Scenario: Search and grep bounds

- **WHEN** `search` or `grep` returns passages
- **THEN** the response carries at most 24,000 characters of passage text in total, with at most 3,000 characters per search passage and 1,000 per grep snippet

#### Scenario: Reading bounds

- **WHEN** an agent reads content
- **THEN** `read_path` and `read_chunk` return at most 20,000 characters
- **AND** `read_document` returns top-level, enabled passages of at most 6,000 characters each within the same 24,000 total

#### Scenario: Outline and Tidy bounds

- **WHEN** an agent calls `get_document_outline` or `list_tidy_findings`
- **THEN** an outline lists at most 400 sections with summaries of at most 600 characters, and a Tidy quote is at most 1,500 characters

#### Scenario: Links back to the web app

- **WHEN** a result names a document, or `list_tidy_findings` returns findings
- **THEN** the result includes a link to the document in the web app, and the findings result a link to the review page

#### Scenario: Continue a partial grep without matches

- **GIVEN** the search stopped before covering the entire requested scope
- **WHEN** `grep` returns an empty page with a continuation cursor
- **THEN** the page is marked as truncated and asks the agent to continue with `nextCursor`

### Requirement: Report the scope of a Tidy scan to an agent

`list_tidy_findings` SHALL report whether Tidy and conflict detection are enabled, counts of pending, scanning, completed and failed documents, and a review link even when there are no findings. The agent SHALL be able to distinguish a disabled check from an incomplete scan or a scan limited to duplicates and similar documents.

#### Scenario: Tidy is off

- **WHEN** an agent lists findings for a knowledge base with Tidy disabled
- **THEN** a note explains that nothing was checked and an empty result cannot rule out duplicates or conflicts
- **AND** managers can follow the review link to enable Tidy

#### Scenario: The scan is still in progress

- **GIVEN** five documents have been checked and the sixth is still being scanned
- **WHEN** the agent reads the current findings
- **THEN** the response reports five of six documents complete and warns that the findings may be incomplete

#### Scenario: A completed scan excludes conflicts

- **GIVEN** all documents have been checked with conflict detection off
- **WHEN** the agent receives no findings
- **THEN** a note explains that the scan covers only duplicates and similar documents
- **AND** an empty completed scan with conflict detection on carries no such warning

### Requirement: Return errors an agent can act on

A failed tool call SHALL be returned as a tool result marked `isError` with a short text the agent can act on, not as a transport failure. Error texts SHALL NOT reveal internal details of the failure. Protocol-level mistakes SHALL use JSON-RPC errors.

#### Scenario: Knowledge service outage

- **WHEN** the knowledge service fails while a tool runs
- **THEN** the agent receives an `isError` result asking to retry shortly, with no stack trace or internal message

#### Scenario: Unknown document

- **WHEN** an agent calls `get_document` with an id that does not exist in the knowledge base
- **THEN** the result is the `isError` text "Not found."

#### Scenario: Malformed body

- **WHEN** the request body is not valid JSON
- **THEN** the endpoint answers 400 with a JSON-RPC parse error

#### Scenario: Error texts

- **WHEN** a knowledge base tool fails
- **THEN** its `isError` text distinguishes a missing resource, insufficient permission, invalid input, a temporarily unavailable knowledge base and a service outage
- **AND** an unavailable knowledge base outside the connection prompts the agent to use `list_knowledge_bases` to find available choices
- **AND** the text excludes internal diagnostics and credentials

#### Scenario: Report a refused field or a public failure

- **WHEN** the service identifies an invalid field such as `nodeId`
- **THEN** the error names the field and asks the agent to change the arguments before trying again
- **AND** when a temporary failure has a public code and message, the agent receives both alongside retry guidance

#### Scenario: A search mode is temporarily unavailable

- **GIVEN** the agent explicitly requests `deep` or `research`
- **WHEN** the service reports temporary unavailability
- **THEN** the result suggests another search in `fast` mode
- **AND** invalid input and a failed `fast` search do not receive that suggestion

#### Scenario: Search rate limits and deadlines

- **WHEN** a `deep` or `research` request is rejected because of a rate limit or a service deadline
- **THEN** the result suggests retrying later or searching in `fast` mode and does not silently rerun the request

#### Scenario: A tool request times out

- **WHEN** the knowledge service fails to answer a tool request in time
- **THEN** the agent is advised to narrow the path, lower the limit or retry shortly, without seeing the upstream connection details

#### Scenario: Conflicts and oversized requests

- **WHEN** the service rejects a request because the knowledge base has changed
- **THEN** the agent is asked to read the current state before retrying
- **AND** a request that is too large instead prompts the agent to request less at once

#### Scenario: Unknown tool or method

- **WHEN** a request names an unknown tool or no tool, or an unknown method
- **THEN** an unknown tool or missing tool name is answered with a JSON-RPC invalid params error and an unknown method with method not found
- **AND** a body that is not one JSON-RPC message is answered 400

### Requirement: Record an audit trail

The system SHALL write an audit record when a connection is created and when it is ended, with the reason it ended, and one audit record for every tool call, successful or not. An argument error SHALL be audited with the knowledge base the caller named only when it was a text value. The time a connection was last used SHALL be shown to workspace admins.

#### Scenario: Successful and failed calls

- **WHEN** an agent makes one tool call that succeeds and one that fails
- **THEN** two audit records exist, one marked ok and one marked failed with its error, each carrying the member, workspace, connection, client name, tool, knowledge base, outcome and duration

#### Scenario: Call refused for a knowledge base outside the connection

- **WHEN** a tool call names a knowledge base the connection cannot use
- **THEN** the refusal is audited with that knowledge base id

#### Scenario: Never used

- **WHEN** an admin views a member's connection that has made no request yet
- **THEN** its last use reads "Not used yet"

#### Scenario: Why a connection ended

- **WHEN** a connection is ended
- **THEN** its audit record gives the reason: disconnected, replaced, authorization code replayed, refresh token reused, or revoked by the client

#### Scenario: Knowledge base argument that is not text

- **WHEN** a tool call fails on its arguments and the `knowledgeBaseId` it named was not a text value
- **THEN** the argument error is audited without a knowledge base

#### Scenario: Last use is updated sparingly

- **WHEN** a connection makes several requests within 5 minutes
- **THEN** its last-used time is updated at most once in those 5 minutes
