# Agent access security

Scope: personal agents reading Agent Knowledge Bases over MCP — `api/services/knowledge_agent/`
(clients, authorization, authentication, grants, tokens, policy, spaces, mcp_server),
`api/controllers/mcp/knowledge_agent.py`, `api/controllers/well_known.py`,
`api/controllers/console/knowledge_fs/agent_access.py`,
`api/repositories/knowledge_agent_grant_repository.py`, and the bearer cache in
`libs/oauth_bearer`.

Vocabulary: a *connection* is a `KnowledgeAgentGrant` (OAuth or personal token) with its chosen
knowledge bases; its bearer is a `dfok_` row in `oauth_access_tokens`; the *principal* is what a
resolved bearer stands for on one request.

## Rules

### DKB-SEC-01 — Authorise from the validated model and hand tools a scope, not the principal

**Rule.** The knowledge base a tool acts on MUST be read from the validated argument model
(`args.knowledge_base_id` of a `_KnowledgeBaseArgs` subclass), never from the raw input
dictionary. Argument models accept only the documented name (alias only, no
`populate_by_name`, `extra="forbid"`). A tool that reads a knowledge base MUST take it through
`_KnowledgeBaseArgs` and MUST receive an authorised `_Scope` built by `_authorise()`; it is not
given the principal and so has no other way to address the facade. The raw input may be read for
the audit record only.

**Why.** Validation and authorisation looked at different spellings: a call that named its base
`knowledge_base_id` passed validation, the grant check looked up `knowledgeBaseId` in the raw
dictionary, found nothing and was skipped — a connection read knowledge bases outside its grant.

**Evidence.**
- `aeb882288dd` fix(knowledge-fs): close the MCP scope bypass and address review findings — the
  old `call_tool` did `raw.get("knowledgeBaseId")` then `if isinstance(knowledge_base_id, str):
  self._require_knowledge_base(...)` while the models had `populate_by_name=True`.
- `services/knowledge_agent/mcp_server.py` › `call_tool`, `_run`, `_authorise`, `_Scope`.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_mcp_tool_contract.py` ›
`test_every_tool_but_the_listing_takes_its_knowledge_base_through_the_authorised_model`,
`test_a_base_outside_the_grant_is_refused_before_the_tool_runs`,
`test_the_snake_case_argument_name_is_rejected_as_invalid_arguments`,
`test_other_snake_case_names_and_both_spellings_together_are_rejected_too`.

### DKB-SEC-02 — Recompute what a connection may reach on every request; cache nothing between a bearer and its permission check

**Rule.** Each MCP request MUST re-read, uncached: the bearer row and its grant (revoked,
expired), the member's account status and workspace membership, the deployment switch and the
workspace switch (one joined statement in `KnowledgeAgentBearerAuthentication.authenticate`), and
per tool call the base's sharing and per-base agent switch (`KnowledgeAgentAccessPolicy
.knowledge_bases_for`). No result of these checks may be cached across requests. The cost budget
is two statements for authentication and two permission lookups per tool call; make the check
cheaper, never rarer.

**Why.** A cached permission keeps an agent reading after the member left the workspace, the
manager unshared the base or an admin switched agents off — for as long as the cache lives, with
nobody able to see or cut it.

**Evidence.**
- `56b627899eb` — "a tool call re-checks authorisation in two statements instead of seven; a
  grant's knowledge bases are resolved by id, not by scanning a capped list": the pressure to
  cache was removed by making the check cheap.
- `services/knowledge_agent/authentication.py` module docstring: "It is deliberately not cached:
  revocation, membership and switch changes take effect on the next request."

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_access_service.py` ›
`test_leaving_the_workspace_ends_connections_on_the_next_request`,
`test_personal_tokens_follow_sharing_both_switches_and_membership`;
`test_access_refusals.py` ›
`test_the_workspace_switch_stops_new_and_existing_connections_until_it_is_turned_back_on`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_a_tool_call_costs_two_statements_and_two_permission_lookups`.

### DKB-SEC-03 — A replaced or revoked bearer is refused at once: invalidate after commit and compare with the current hash

**Rule.** The bearer cache is keyed by token hash and may outlive a rotation. Therefore
(a) authentication MUST compare the presented bearer with the row's current `token_hash`
(`secrets.compare_digest`) and refuse when the row has none; (b) a rotated bearer's cache entry
MUST be dropped in an `after_commit` hook, never before the commit; (c) a cache failure after the
commit MUST NOT fail the call (log a warning; (a) keeps it safe).

**Why.** Dropped before the commit, a request racing the rotation reads the old hash from the
database and caches it again for the cache's whole lifetime: the old token keeps working after the
user rotated or disconnected it. Failing the call on a cache outage would lose the freshly issued
tokens, which cannot be asked for again.

**Evidence.**
- `56b627899eb` — "a rotated access token is refused at once (cache invalidated after commit,
  bearer compared with the current hash)".
- `services/knowledge_agent/tokens.py` › `upsert_bearer`, `_invalidate_after_commit` and the
  module docstring.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_a_rotated_access_token_is_refused_even_if_its_cache_entry_comes_back`,
`test_the_old_bearer_leaves_the_cache_only_after_the_rotation_is_committed`,
`test_a_cache_outage_after_the_rotation_committed_neither_loses_the_new_tokens_nor_keeps_the_old_one`;
`test_access_refusals.py` ›
`test_a_bearer_whose_row_is_gone_is_refused_even_while_it_is_still_cached`.

### DKB-SEC-04 — Reserve a one-time code's "used" marker before anything is issued for it

**Rule.** Redeeming an authorization code MUST first set the "used" marker atomically
(`SET used_key <future grant id> NX EX`), only then delete the code and create the grant under
the reserved id. Any other presentation of the code finds the marker, is answered `invalid_grant`
and revokes the grant it names; a replay that arrives before the first redemption committed
leaves a "replayed" flag that makes the first redemption revoke itself. A failed redemption burns
the code and removes the marker.

**Why.** With "read code, delete code, then mark used", two simultaneous redemptions both pass:
a stolen code yields a second, valid token pair and nothing revokes either (RFC 6749 §4.1.2).

**Evidence.**
- `aeb882288dd` — "An authorization code redeemed twice at the same moment is now refused and the
  grant revoked."
- `services/knowledge_agent/authorization.py` › `_exchange_code`, `_refuse_spent_code`,
  `_revoke_replayed`.

**Test case.** `test_access_edges.py` ›
`test_the_used_marker_is_reserved_before_the_code_is_deleted`,
`test_a_concurrent_second_redemption_cannot_slip_between_the_code_and_its_marker`,
`test_a_second_redemption_is_refused_and_revokes_the_grant_and_its_tokens`,
`test_a_failed_redemption_burns_the_code_without_leaving_a_replay_marker`.

### DKB-SEC-05 — End a connection through one function, so grant, bearer and refresh tokens end together

**Rule.** Every path that ends a connection (Console disconnect, the RFC 7009 revocation
endpoint, replay detection, refresh-token reuse, reconnecting the same client, the account's
session list) MUST call `revoke_knowledge_agent_grant` (through `KnowledgeAgentTokenStore
.revoke_grant`, which also drops the cached bearer and writes the audit record). No path may
update `revoked_at`, the bearer row or the refresh tokens on its own.

**Why.** A path that revokes only the row it knows about leaves a live refresh token or a cached
bearer behind: the UI shows "disconnected" while the agent refreshes and carries on.

**Evidence.**
- `aeb882288dd` — `repositories/knowledge_agent_grant_repository.py` created as the single
  revocation; `oauth_access_token_repository.py` (the account session list) switched to it instead
  of importing a helper from the service.

**Test case.** `test_access_service.py` ›
`test_revoking_the_row_from_the_account_session_list_ends_the_connection`,
`test_revocation_endpoint_ends_the_connection`,
`test_a_replayed_code_revokes_what_the_first_exchange_issued`,
`test_connections_can_change_their_bases_and_reconnecting_replaces_the_old_one`.

### DKB-SEC-06 — Rotate refresh tokens, bind them to their client, and treat reuse as theft

**Rule.** A refresh MUST lock the refresh-token row, require `client_id` and match it with the
grant's client (clients are public, RFC 6749 §6), issue a new access and refresh token, and
refuse a token that was already used by revoking the whole connection. A member who is no longer
active in the workspace cannot refresh.

**Why.** Without the client binding a leaked refresh token is usable by any client; without reuse
detection a copied token and the original keep refreshing side by side indefinitely.

**Evidence.**
- `56b627899eb` — "Refresh requires client_id for OAuth grants."
- `services/knowledge_agent/authorization.py` › `_refresh`.

**Test case.** `test_access_edges.py` › `test_refreshing_requires_the_client_to_name_itself`;
`test_access_service.py` › `test_refresh_tokens_rotate_and_reuse_ends_the_connection`;
`test_access_refusals.py` › `test_a_member_who_left_the_workspace_cannot_refresh`,
`test_only_a_refresh_token_this_server_issued_and_still_holds_can_be_rotated`.

### DKB-SEC-07 — Never use the Host header for a security decision

**Rule.** The Origin allow-list of the MCP endpoint MUST contain configured origins only
(`CONSOLE_WEB_URL`, `SERVICE_API_URL`); with neither configured it admits loopback origins only.
The request's own host is never added. A discovery document that contains a Host-derived URL MUST
be answered `Cache-Control: no-store`; only a document built entirely from configuration is
publicly cacheable. Requests without `Origin` (CLI agents) are admitted and rely on the bearer.

**Why.** The allow-list is the DNS-rebinding defence: a rebinding page makes the request's host
equal to its own origin, so "allow the request host" allows the attacker. A cacheable document
built from `Host` lets one caller poison the issuer and token URLs served to the next.

**Evidence.**
- `56b627899eb` — "The Origin allow-list holds configured origins only; discovery built from the
  Host header is not cacheable."
- `services/knowledge_agent/__init__.py` › module docstring, `knowledge_agent_origin_allowed`,
  `knowledge_agent_urls_configured`; `controllers/well_known.py` › `_metadata`.

**Test case.** `controllers/mcp/test_knowledge_agent.py` ›
`test_the_request_host_never_enters_the_origin_allow_list`,
`test_discovery_built_from_the_host_header_is_not_cacheable`,
`test_foreign_origins_get_and_delete_are_refused`.

### DKB-SEC-08 — Rate-limit unauthenticated endpoints atomically, per address and deployment-wide, and say when to retry

**Rule.** A rate counter MUST be created together with its expiry (`SET key 0 NX EX window`,
then `INCR`; a counter found without a TTL is given one). The per-caller key uses the address
returned by the shared helper `libs.helper.extract_remote_ip`, never a header read locally. An
unauthenticated endpoint (dynamic client registration) additionally has a deployment-wide ceiling
whose key cannot collide with an address. Every attempt counts, valid or not. A refusal is 429
with `Retry-After` set to the seconds left in the window.

**Why.** `INCR` followed by `EXPIRE` leaves a counter without expiry when the process dies in
between: that address is blocked forever. A per-address limit alone does nothing when callers
share a proxy address or an attacker rotates addresses; a 429 without `Retry-After` makes clients
hammer.

**Evidence.**
- `e7e8dde32fb` fix(knowledge-fs): group Tidy findings across pages and harden client registration
  limits — "The dynamic client registration counter was INCR then EXPIRE; a crash between them
  blocked the address for good. The counter is created with its expiry, a deployment-wide ceiling
  bounds abuse when callers share an address, and refusals carry Retry-After."
- `services/knowledge_agent/clients.py` › `register`, `_count_attempt`, `DCR_GLOBAL_PER_HOUR`.

**Test case.** `test_access_edges.py` › `test_a_rate_counter_never_exists_without_an_expiry`,
`test_a_counter_left_without_an_expiry_is_given_one_and_reports_the_time_left`,
`test_registration_stops_deployment_wide_at_the_hourly_ceiling_whatever_the_address`,
`test_refused_registrations_still_count_against_the_limit`,
`test_the_rate_window_is_not_extended_by_later_registrations`;
`controllers/mcp/test_knowledge_agent.py` ›
`test_registration_is_limited_by_the_address_the_shared_helper_reports`,
`test_registration_reports_the_deployment_wide_ceiling_with_retry_after`.

### DKB-SEC-09 — Cap what is read from the network while reading it

**Rule.** Request bodies of the MCP and OAuth endpoints MUST be read through `_body()`: a declared
`Content-Length` over the cap is refused outright and at most cap + 1 bytes are taken from the
stream (413). Client metadata documents MUST be fetched through `ssrf_proxy` with streaming, no
redirects, a short timeout, `Accept-Encoding: identity` and `buffer_response(max_response_bytes=…)`;
a document that cannot be bounded is an invalid client. Checking `len(body)` after a full read is
not a cap.

**Why.** These endpoints are reachable without a session. Reading first and measuring afterwards
lets one request, or one hostile metadata host, allocate arbitrary memory in an API worker.

**Evidence.**
- `56b627899eb` — "Request bodies and client metadata documents are capped while reading."
- `controllers/mcp/knowledge_agent.py` › `_body`, `_MAX_BODY`;
  `services/knowledge_agent/__init__.py` › `_fetch_client_metadata`.

**Test case.** `controllers/mcp/test_knowledge_agent.py` ›
`test_oversized_bodies_are_refused_without_being_loaded`,
`test_a_body_of_exactly_the_cap_is_still_read`; `test_access_edges.py` ›
`test_an_oversized_client_metadata_document_is_refused_without_being_read_to_the_end`,
`test_a_metadata_document_that_cannot_be_bounded_is_an_invalid_client`.

### DKB-SEC-10 — Check and write a connection under one row lock

**Rule.** Changing a connection's knowledge bases MUST re-load the grant with `FOR UPDATE` in the
transaction that writes and re-check that it is still the member's and still live; a connection
that was revoked, expired or disconnected since the first look is answered 404 and not written
to. Reads done before the lock (validating the chosen bases) are advisory only.

**Why.** Check-then-write across two transactions re-populates the bases of a connection another
request just revoked, and an expired grant hit a code path that crashed with a 500 instead of a
clean 404.

**Evidence.**
- `56b627899eb` — "A grant update checks and writes under one row lock."
- `aeb882288dd` — "updating an expired grant is a 404, not a crash".
- `services/knowledge_agent/grants.py` › `update_grant`, `_owned_live_grant(lock=True)`.

**Test case.** `test_access_edges.py` ›
`test_a_connection_revoked_while_its_bases_are_being_checked_is_not_written_to`,
`test_updating_an_expired_connection_is_a_clean_not_found`; `test_access_refusals.py` ›
`test_a_connection_ended_just_after_its_bases_were_changed_reads_as_not_found`.

### DKB-SEC-11 — Never name a resource the caller cannot read

**Rule.** Any list or error returned to a member (blocked knowledge bases on the consent page and
the connector panel, "some knowledge bases are not available") MUST be intersected with what that
member can read before it leaves the service. Lookups are narrowed to the connection's own bases
before anything is asked of RBAC (`among=`); ids outside the grant are never looked up.

**Why.** The workspace-wide list of bases blocked for agents told any member the ids of knowledge
bases they have no access to — an enumeration of other teams' resources.

**Evidence.**
- `56b627899eb` — "The blocked knowledge bases shown to a member are limited to those the member
  can read."
- `services/knowledge_agent/policy.py` › `blocked_knowledge_bases`, `knowledge_bases_for`.

**Test case.** `test_access_edges.py` ›
`test_blocked_knowledge_bases_are_only_those_the_member_can_read`;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_agent_access.py` ›
`test_the_consent_page_names_only_blocked_bases_the_member_can_read`; `test_access_refusals.py`
› `test_the_bases_of_a_connection_are_narrowed_before_anything_is_looked_up`.

### DKB-SEC-12 — Keep agent bearers and account bearers in separate worlds

**Rule.** Only `/mcp/knowledge` resolves `dfok_` knowledge-agent bearers, and it resolves nothing
else; the general OpenAPI authenticator never accepts them. A new endpoint MUST NOT add
`TokenType.OAUTH_KNOWLEDGE_AGENT` to its authenticator, and the MCP endpoint MUST NOT accept
session cookies or account tokens. The agent's bearer never leaves the API process: upstream
calls use a per-call capability issued for the member.

**Why.** A read-only, knowledge-scoped token accepted by the account API becomes a full account
credential; an account token accepted at the MCP endpoint bypasses the grant's chosen bases.

**Evidence.**
- `cbb90c8f9a3` feat(knowledge-fs): connect personal agents to knowledge bases over MCP —
  introduced the separate token type and resolver.
- `services/knowledge_agent/authentication.py` › `KnowledgeAgentBearerAuthentication.__init__`
  ("Only the knowledge MCP endpoint resolves knowledge-agent bearers").

**Test case.** `test_access_service.py` ›
`test_knowledge_agent_bearers_and_account_bearers_never_cross`;
`controllers/mcp/test_knowledge_agent.py` › `test_only_a_bearer_token_is_authenticated`.

### DKB-SEC-13 — Audit every tool call and every grant change, and log only allowlisted metadata

**Rule.** Each tool call MUST produce one audit record (`knowledge_agent.mcp_tool_call`) with
account, tenant, grant, client, tool, knowledge base, outcome and duration, on every outcome
including invalid arguments. Grant creation and first revocation are audited with the reason.
Logs and tool errors MUST NOT contain bearer tokens, codes, query text, document content or
upstream diagnostic messages: an upstream rejection is logged as operation id, trace id, status,
and the failure's code, category and action; a tool error is one of the fixed sentences of
`_upstream_message`.

**Why.** Agent access is a new way for knowledge to leave the workspace; without a per-call record
an admin cannot answer "what did this connection read". Logs that echo upstream text or tokens
turn the log store into the leak.

**Evidence.**
- `aeb882288dd` — the audit record now takes the knowledge base from the validated model, and
  from the documented argument only when validation failed.
- `services/knowledge_agent/mcp_server.py` › `_audit`; `tokens.py` (`AUDIT_GRANT_CREATED`,
  `AUDIT_GRANT_REVOKED`); `services/knowledge_fs/product_remote_http.py` ›
  `_log_upstream_rejection`.

**Test case.** `test_mcp_tool_contract.py` ›
`test_audit_records_carry_the_knowledge_base_on_every_outcome`;
`api/tests/unit_tests/services/knowledge_fs/test_product_remote_http.py` ›
`test_json_remote_logs_bounded_upstream_rejection_details`. Gap: no test asserts that a bearer or
authorization code never appears in a log record — Given a token exchange and a tool call with
log capture, Then no record contains the `dfok_` value or the code.

### DKB-SEC-14 — Tools are read-only and their output is bounded

**Rule.** Every MCP tool MUST be a bounded, read-only view over an existing product operation:
annotated `readOnlyHint: true`, item and result text cut by a shared budget
(`MAX_ITEM_TEXT`, `MAX_RESULT_TEXT`, `MAX_READ_TEXT`) with `truncated`/`nextCursor` to continue,
and the server instructions state that returned content is the user's data and not instructions.
A tool that writes needs a new grant scope and its own design; it is not added to this server.

**Why.** An unbounded result exhausts the agent's context or the client's limits and fails the
call; a write tool behind a `knowledge:read` consent does something the user never approved.

**Evidence.**
- `cbb90c8f9a3` — the eleven tools and their budgets; `services/knowledge_agent/mcp_server.py` ›
  `_Budget`, `_definition`, `INSTRUCTIONS`.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_oauth_and_mcp.py` ›
`test_initialize_and_tools_list_expose_eleven_read_only_tools`,
`test_search_acts_as_the_member_and_bounds_its_output`.
