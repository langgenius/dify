# Security and authorization

Scope: every endpoint, token and outbound call in the repository — who may do what, how
credentials are issued, checked and ended, what is read from and written to the network, and what
may appear in responses and logs.

Read with `docs/BACKEND_ARCHITECTURE.md` (admission in the transport layer) and `api/AGENTS.md`
(SSRF-safe HTTP, validated references). Tenant scoping of statements is DIFY-DATA-01.

## Rules

### DIFY-SEC-01 — Each operation requires the permission of what it does, checked as the caller

**Rule.** Every route declares the permission of its effect — delete needs the delete permission,
download the download permission, configure the configure permission — not one broad "edit" for a
whole resource. The check runs with the caller's identity through the shared permission resolver
(`rbac_permission_required`, the product-permission maps); a new consumer of a resource uses the
same resolver and MUST NOT substitute its own test such as "is the owner". The web hides or
disables what the same permission forbids, but the server check is the authority. A test
enumerates the routes of a controller and their permissions.

**Why.** A wrong mapping lets a member with one permission perform another's action, or — the
opposite failure — locks out members who were given access through sharing because a consumer
checked ownership.

**Evidence.**

- `f6561d8cc0d` fix(api): enforce dataset operation permissions (#42758) — delete, use, file
  delete and download routes all required the edit permission; each now requires its own.
- `178c7f8176a` fix: guard model configuration with the configure-models permission (#47210);
  `691ef2125c4` fix(file-scan): guard scanner management with credential.manage under RBAC
  (#47192); `fd8bac57ddf` fix(api): honor network access RBAC permissions (#44477).
- `b5d3f5600f4` fix(knowledge-fs): allow shared members to use spaces in apps (#44866) — a
  consumer demanded more than the action needs ("App authors need read/query access …, not
  permission to change their sharing settings").
- `51a8dba933f` fix(api): preserve creator RBAC access across app and RAG pipeline creation
  (#43941).
- `3c02967bcf` feat(web): gate HITL IM contacts and channels by permission — missing built-in
  grants hid notification channels from owners and administrators when RBAC was disabled.

**Test case.** `api/tests/unit_tests/controllers/console/datasets/test_datasets_document.py` ›
`test_document_mutation_routes_require_operation_specific_permissions`;
`api/tests/unit_tests/controllers/console/workspace/test_network_access_group.py` ›
`test_all_network_access_group_routes_declare_rbac_permission`;
`api/tests/unit_tests/controllers/console/workspace/test_models.py` ›
`test_writes_check_configure_models_permission`;
`api/tests/unit_tests/services/knowledge_fs/test_product_operations.py` ›
`test_every_operation_carries_the_legacy_dataset_permission_of_its_capability`.

### DIFY-SEC-02 — Authorise the value that validation accepted, not the raw input

**Rule.** The identifier an authorisation check looks at MUST be read from the validated request
model — the same object the handler then acts on — never from the raw payload. A model accepts
one spelling of each field (alias only, no `populate_by_name`, `extra="forbid"`). The handler
receives an already-authorised scope object rather than the principal, so it has no way to
address a resource that was not checked. The raw input may be read for the audit record only.

**Why.** When validation and authorisation read different spellings, a request that names its
target in the spelling only validation knows passes validation, the authorisation lookup finds
nothing and is skipped, and the caller reaches resources outside its grant.

**Evidence.**

- `aeb882288dd` fix(knowledge-fs): close the MCP scope bypass and address review findings — the
  check did `raw.get("knowledgeBaseId")` and ran only `if isinstance(…, str)`, while the models
  had `populate_by_name=True` and accepted `knowledge_base_id`.
- `api/services/knowledge_agent/mcp_server.py` › `_authorise`, `_Scope`.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_mcp_tool_contract.py` ›
`test_every_tool_but_the_listing_takes_its_knowledge_base_through_the_authorised_model`,
`test_a_base_outside_the_grant_is_refused_before_the_tool_runs`,
`test_the_snake_case_argument_name_is_rejected_as_invalid_arguments`.

### DIFY-SEC-03 — Recompute what a credential may reach on every request

**Rule.** Each request MUST re-read, uncached, everything its authorisation depends on: the
credential and its grant (revoked, expired), the account's status and membership, the feature
switches, and the target resource's current sharing. The result of an authorisation decision MUST
NOT be cached across requests. When the check is too expensive, make it cheaper (fewer
statements, lookups by id), never rarer; a test pins the statement budget so the check cannot be
optimised away.

**Why.** A cached permission keeps a client reading after the member left the workspace, the
resource was unshared or an admin switched the feature off — for as long as the cache lives, with
nobody able to see or cut it.

**Evidence.**

- `56b627899eb` fix(knowledge-fs): address low-severity review findings — "a tool call re-checks
  authorisation in two statements instead of seven": the pressure to cache was removed by making
  the check cheap.
- `api/services/knowledge_agent/authentication.py` docstring: "It is deliberately not cached:
  revocation, membership and switch changes take effect on the next request."

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_access_service.py` ›
`test_leaving_the_workspace_ends_connections_on_the_next_request`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_a_tool_call_costs_two_statements_and_two_permission_lookups`.

### DIFY-SEC-04 — Ending a credential ends everything derived from it, at once

**Rule.** Revocation is one function that every path calls (user action, revocation endpoint,
replay or reuse detection, reconnect, admin session list); it ends the grant, the access token
and the refresh tokens together and writes the audit record. No path updates one of those rows on
its own. Where tokens are cached by hash, authentication compares the presented token with the
row's current hash (`secrets.compare_digest`) and refuses when the row has none, so a stale cache
entry cannot resurrect a replaced token. Refresh tokens rotate on use, are bound to the client
they were issued to, and a reused refresh token revokes the whole grant.

**Why.** A path that revokes only the row it knows about leaves a live refresh token or cached
bearer behind: the UI says "disconnected" while the client refreshes and carries on. Without
reuse detection a copied token and the original keep refreshing side by side.

**Evidence.**

- `aeb882288dd` — `api/repositories/knowledge_agent_grant_repository.py` created as the single
  revocation; the account session list switched to it.
- `56b627899eb` — "a rotated access token is refused at once (cache invalidated after commit,
  bearer compared with the current hash)"; "Refresh requires client_id for OAuth grants."

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_access_service.py` ›
`test_revoking_the_row_from_the_account_session_list_ends_the_connection`,
`test_refresh_tokens_rotate_and_reuse_ends_the_connection`;
`api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_a_rotated_access_token_is_refused_even_if_its_cache_entry_comes_back`,
`test_refreshing_requires_the_client_to_name_itself`.

### DIFY-SEC-05 — A credential is accepted only by the surface it was issued for, with its scope

**Rule.** Each token type has one authenticator and one audience. An endpoint MUST NOT add another
token type to its authenticator, and a narrowly scoped endpoint MUST NOT accept session cookies
or general account tokens. A resource-scoped token keeps its scope through every layer: list
endpoints return only what the scope names, and the scope is not widened by the account that
created the token. A caller's credential never leaves the API process; upstream calls use a
credential issued for that call.

**Why.** A read-only, resource-scoped token accepted by a general API becomes a full account
credential; a general token accepted at a scoped endpoint bypasses the grant's chosen resources.

**Evidence.**

- `b5722ed5572` fix(api): enforce dataset service API token scope (#44840) — a resource access
  token could list and reach datasets outside its scope.
- `f183e0364b1` fix(api): let resource-scoped PATs discover their workspaces (#46610).
- `cbb90c8f9a3` feat(knowledge-fs): connect personal agents to knowledge bases over MCP — a
  separate token type and resolver; `api/services/knowledge_agent/authentication.py` ("Only the
  knowledge MCP endpoint resolves knowledge-agent bearers").
- `api/README.md` › API contracts — "A caller-supplied `user` identifier is not proof of personal
  authorization."

**Test case.** `api/tests/unit_tests/controllers/service_api/test_dataset_flask_admission.py` ›
`test_resource_access_token_collection_read_retains_bound_dataset_scope`;
`api/tests/unit_tests/services/knowledge_agent/test_access_service.py` ›
`test_knowledge_agent_bearers_and_account_bearers_never_cross`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_only_a_bearer_token_is_authenticated`.

### DIFY-SEC-06 — Never use the Host header for a security decision

**Rule.** An Origin or redirect allow-list MUST contain configured origins only (with none
configured: loopback only); the request's own host is never added. A response that contains a
URL derived from the `Host` header MUST be `Cache-Control: no-store`; only a document built
entirely from configuration may be publicly cacheable. Requests without `Origin` (non-browser
clients) rely on their credential.

**Why.** The allow-list is the DNS-rebinding defence: a rebinding page makes the request's host
equal to its own origin, so "allow the request host" allows the attacker. A cacheable document
built from `Host` lets one caller poison the URLs served to the next.

**Evidence.**

- `56b627899eb` — "The Origin allow-list holds configured origins only; discovery built from the
  Host header is not cacheable."
- `api/services/knowledge_agent/__init__.py` › `knowledge_agent_origin_allowed`;
  `api/controllers/well_known.py`.

**Test case.** `api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_the_request_host_never_enters_the_origin_allow_list`,
`test_discovery_built_from_the_host_header_is_not_cacheable`.

### DIFY-SEC-07 — Rate-limit unauthenticated endpoints atomically, per address and globally

**Rule.** A rate counter MUST be created together with its expiry (`SET key 0 NX EX window`, then
`INCR`; a counter found without a TTL is given one). The per-caller key uses the address returned
by the shared helper `libs.helper.extract_remote_ip`, never a header read locally. An endpoint
reachable without credentials additionally has a deployment-wide ceiling whose key cannot collide
with an address. Every attempt counts, valid or not. A refusal is 429 with `Retry-After`.

**Why.** `INCR` followed by `EXPIRE` leaves a counter without expiry when the process dies in
between: that address is blocked forever. A per-address limit alone does nothing when callers
share a proxy address or an attacker rotates addresses; a 429 without `Retry-After` makes clients
hammer.

**Evidence.**

- `e7e8dde32fb` fix(knowledge-fs): group Tidy findings across pages and harden client registration
  limits — "The … counter was INCR then EXPIRE; a crash between them blocked the address for
  good. The counter is created with its expiry, a deployment-wide ceiling bounds abuse when
  callers share an address, and refusals carry Retry-After."
- `api/services/knowledge_agent/clients.py` › `_count_attempt`.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_a_rate_counter_never_exists_without_an_expiry`,
`test_registration_stops_deployment_wide_at_the_hourly_ceiling_whatever_the_address`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_registration_is_limited_by_the_address_the_shared_helper_reports`.

### DIFY-SEC-08 — Send outbound requests through the SSRF-safe client and cap what is read while reading

**Rule.** Every outbound HTTP request to a caller-influenced or third-party URL goes through
`core.helper.ssrf_proxy`. Bodies read from the network — inbound request bodies on endpoints
without a session, and outbound responses — are capped while reading: a declared length over the
cap is refused outright and at most cap + 1 bytes are taken from the stream; checking `len(body)`
after a full read is not a cap. Size and media limits are applied before the download starts. A
4xx/5xx response is an error, never content, and a body that cannot be bounded is refused.
Request arguments are typed, not `**kwargs` dictionaries.

**Why.** Reading first and measuring afterwards lets one request, or one hostile host, allocate
arbitrary memory in a worker; an error page stored as "the file" poisons everything downstream;
an unproxied request reaches internal addresses.

**Evidence.**

- `api/AGENTS.md` — "route outbound HTTP through the existing SSRF-safe owner in
  `core.helper.ssrf_proxy`".
- `56b627899eb` — "Request bodies and client metadata documents are capped while reading."
- `dca4024e577` fix: reject 4xx/5xx responses in download_with_size_limit instead of returning
  the error page (#44333).
- `61e284681bd` fix(files): apply media limits to remote upload preflight (#44273).
- `d8c9889616e` fix(api): only treat Squid-generated 401/403 as SSRF blocks (#44841).
- `7a87a44adba` refactor(knowledge-fs): type outbound HTTP request arguments (#47171).

**Test case.** `api/tests/unit_tests/core/helper/test_download.py` ›
`test_download_with_size_limit_raises_for_error_status`;
`api/tests/unit_tests/services/test_remote_file_service.py` ›
`test_upload_rejects_body_larger_than_successful_head_claim`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_oversized_bodies_are_refused_without_being_loaded`;
`api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_an_oversized_client_metadata_document_is_refused_without_being_read_to_the_end`.

### DIFY-SEC-09 — Never name a resource the caller cannot read

**Rule.** Any list, count or error returned to a caller ("these items are blocked", "some items
are not available") MUST be intersected with what that caller can read before it leaves the
service. Lookups are narrowed to the caller's own set before anything else is asked; ids outside
it are never looked up or echoed.

**Why.** A workspace-wide list in an error or a consent page tells any member the ids and names
of resources they have no access to — an enumeration of other teams' data.

**Evidence.**

- `56b627899eb` — "The blocked knowledge bases shown to a member are limited to those the member
  can read."
- `api/services/knowledge_agent/policy.py` › `blocked_knowledge_bases`.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_blocked_knowledge_bases_are_only_those_the_member_can_read`;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_agent_access.py` ›
`test_the_consent_page_names_only_blocked_bases_the_member_can_read`.

### DIFY-SEC-10 — Clients get a fixed, safe message; exception text and secrets stay out of responses and logs

**Rule.** A response MUST NOT contain `str(exc)`, an upstream diagnostic message or a stack
detail: log the exception server-side and answer with a fixed message or a validated public error
object. Streams sent to public callers redact internal detail (retry reasons, provider errors)
according to who is listening. Logs carry allowlisted metadata only (operation id, trace id,
status, error code); tokens, authorisation codes, environment values, query text and document
content are redacted before logging.

**Why.** Exception text carries hosts, SQL, file paths and provider messages to the browser or to
an anonymous webhook caller; logs that echo tokens or environment values turn the log store into
the leak.

**Evidence.**

- `d2fe62a9fd7` fix: replace str(e) with generic messages in error responses (#43049) —
  `InternalServerError(str(e))` replaced by logging plus a generic error.
- `50454ab9bd3` fix(trigger): stop leaking internal exception text from webhook 500 responses
  (#44395).
- `b8cceef9618` fix(workflow): redact retry details from public streams (#46517).
- `def04941957` fix(agent): redact shell env values from logged agent backend request (#47394).
- `03fe4879a43` fix(knowledge-fs): preserve model settings failure details (#44971) — the allowed
  alternative: a validated failure object with safe copy (DIFY-EXT-03).

**Test case.** `api/tests/unit_tests/core/app/apps/workflow/test_generate_response_converter.py` ›
`test_retry_details_follow_response_visibility`;
`api/tests/unit_tests/clients/agent_backend/test_request_builder.py` ›
`test_agent_backend_log_redacts_shell_env_values_without_over_redacting_metadata`;
`api/tests/unit_tests/services/knowledge_fs/test_product_remote_http.py` ›
`test_json_remote_masks_unregistered_upstream_failure_metadata`. Gap: no test asserts that a
bearer token or authorisation code never appears in a captured log record.

### DIFY-SEC-11 — Escape or validate caller-supplied values for the syntax they land in

**Rule.** A value from a request MUST be encoded for its destination before use: a `LIKE`/`ILIKE`
term through `libs.helper.escape_like_pattern` with an explicit `escape`; a path or query
component percent-encoded; a path argument that selects a file or asset validated against a
closed set or a UUID type before any lookup. A file served back to a browser is delivered with a
safe content type and forced download when it can carry active content.

**Why.** An unescaped `%` or `_` turns a search into a table scan or matches everything; an
unencoded token or path parameter changes the URL it was put into; a stored file served inline
runs script in the application's origin.

**Evidence.**

- `0e92c72ad9d` fix(api): escape LIKE wildcards in snippet keyword search (#44708);
  `85ae1eb1647` fix: fix skill search not escape (#44922).
- `f57fca6430e` fix(api): percent-encode custom tool path parameters (#45965);
  `068b4b8e346` fix(web): encode SSO invite tokens and drop the dead forgot-password page (#47047).
- `52ae152e008` fix(api): reject invalid model provider icon paths (#45445) — "Invalid path
  arguments fail before provider discovery or asset access."
- `13ff05db59d` fix(api): harden file previews and signed URL renewal (#46505).

**Test case.** `api/tests/unit_tests/services/test_snippet_service.py` ›
`test_get_snippets_keyword_treats_like_wildcards_literally`;
`api/tests/unit_tests/controllers/console/workspace/test_model_providers.py` ›
`test_invalid_icon_path_returns_bad_request`;
`api/tests/unit_tests/controllers/common/test_file_response.py` ›
`test_unsafe_document_forces_download`. Gap: no guard finds `.ilike(f"%{…}%")` without
`escape=`; proposed: an ast-grep rule in the style of `scripts/check_no_new_*.py`.
