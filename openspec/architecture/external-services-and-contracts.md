# External services and contracts

Scope: every boundary where this repository talks to something it does not own or that is
consumed by something else — other services (billing, the plugin daemon, enterprise, knowledge
and agent backends, model providers, MCP servers), the HTTP APIs the backend publishes (including
app-invocation entry points proxied by SaaS components), and the generated clients and schemas
that describe them.

See [API schemas](../../api/controllers/API_SCHEMA_GUIDE.md),
[API contracts](../../api/README.md#api-contracts) and
[billing and SaaS calls](../../api/AGENTS.md#billing-and-saas-calls).
DIFY-SEC-08 covers outbound request security.

## Rules

### DIFY-EXT-01 — Reach another service only through a typed, registered operation

**Rule.** A call to another service MUST go through that service's one client module, as a typed
function per operation that is listed in a reviewed registry (an allow-list of operations with
method, path, permission and size limits, or a client generated from the service's OpenAPI
snapshot). A new upstream endpoint is added by registering the operation and regenerating or
extending the client. Code MUST NOT forward a caller-supplied path, method or body to another
service, hand-write a URL or response type outside the client module, or read the service's URL
and secret settings elsewhere. An operation that is declared but not executable fails before any
credential is issued or I/O happens.

**Why.** A raw pass-through lets a console user reach upstream endpoints nobody reviewed, with a
credential minted for them; a hand-written call has no permission mapping, no size limit, no
contract check and breaks silently when the upstream changes.

**Test case.** `uv run --project api --dev python api/dev/generate_billing_client.py --check`
(CI "Check Billing Client Is Generated From Snapshot"); ruff TID251 in `make lint`;
`api/tests/unit_tests/services/knowledge_fs/test_product_operations.py` ›
`test_unregistered_product_operations_fail_closed`;
`api/tests/unit_tests/dev/test_generate_knowledge_fs_contract.py` ›
`test_raw_console_proxy_registry_is_removed`.

### DIFY-EXT-02 — Work on another service's data is one operation there, not a composition here

**Rule.** An action that changes state owned by another service MUST be a single operation that
the owning service executes. The caller MUST NOT implement it as "read from upstream, transform
locally, write back". If the operation does not exist, it is added to the owning service first,
then registered (DIFY-EXT-01) and pinned (DIFY-EXT-05).

**Why.** A composition on the calling side has no transaction with the owner, sees only what the
public API exposes, and silently works for a subset of cases.

**Test case.** `api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_an_action_is_applied_to_the_finding_in_the_path`. Gap: no structural check; a reviewer
rejects a handler that calls more than one client method to perform one user action on another
service's data.

### DIFY-EXT-03 — Relay an upstream refusal as a validated failure with a stable code

**Rule.** When another service refuses or fails, the API passes on only what a public failure
model validates from the response (code, category, action, parameters, reference) with message
text from its own safe-copy table; it MUST NOT build a user-facing message from `str(exc)`, an
upstream diagnostic or a bare status code, and MUST NOT drop the failure object on the way to the
handler. A refusal the caller can act on carries its reason as a stable machine-readable code, and
the endpoint declares that outcome.

**Why.** Without the structured failure object, callers can only report a generic rejection for a
reason the user could have fixed; with raw upstream text, internal details leak across the API
boundary and free text cannot be translated or reliably tested.

**Test case.** `api/tests/unit_tests/services/knowledge_fs/test_product_remote_http.py` ›
`test_json_remote_replaces_registered_failure_messages_with_safe_bff_copy`;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_resources.py` ›
`test_console_settings_conflict_exposes_documented_failure_details`.

### DIFY-EXT-04 — The schema a client sees is derived from the model that validates

**Rule.** Every schema shown to a client — OpenAPI for an endpoint, the input schema of a tool —
MUST be generated from the Pydantic model that validates that input or serialises that output;
hand-written schema dictionaries, new Flask-RESTX `fields.*` models and `@marshal_with` are not
allowed. The set of advertised operations and the set of handlers are the same set. Each handler
carries a one-line docstring that states its effect and precondition (it becomes the operation
description), binary and multipart bodies are documented as such, and a test enumerates the
routes of a controller so a new route cannot ship undescribed or uncovered.

**Why.** Two descriptions of the same arguments drift: the advertised schema promises names and
ranges that validation does not enforce, clients send calls that fail, and a second accepted
spelling goes unnoticed (DIFY-SEC-02). An undocumented operation is used by guessing.

**Test case.** `uv run --project api --dev python api/dev/lint_response_contracts.py
--fail-on-mismatch` (CI "Run Response Contract Linter");
`api/tests/unit_tests/services/knowledge_agent/test_mcp_tool_contract.py` ›
`test_the_advertised_schema_is_the_one_derived_from_the_arguments_model`,
`test_every_advertised_tool_has_a_handler_and_no_handler_is_unadvertised`;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_the_endpoint_table_covers_every_tidy_route`.

### DIFY-EXT-05 — Generated and pinned artefacts change in the same commit as their source, by their generator

**Rule.** A change to a source of generation MUST include the regenerated output in the same
commit, produced by the generator and never edited by hand: request/response models →
`api/openapi/markdown/*.md` and `packages/contracts/generated/**`; an upstream service's contract
→ its pinned snapshot, provenance and lock (exported from a clean, committed upstream checkout,
with the pinned commit named in the message); the billing OpenAPI snapshot → `api/services/billing_client`;
`pyproject.toml` → `uv.lock`. Wire field
names keep the upstream spelling and are marked as public names for the naming lint rather than
renamed on one side.

**Why.** Consumers type-check against the generated output: stale output compiles against an API
that no longer exists and fails at runtime, and the drift check fails the pull request after
review is done. CI does not clone the other service, so the pin is the only description of the
boundary it can verify.

**Test case.** `uv lock --project api --check` (CI "Check UV lockfile");
`api/dev/generate_billing_client.py --check`; `api/dev/generate_knowledge_fs_contract.py --check`
(`.github/workflows/knowledge-fs-ci.yml`); `.github/workflows/autofix.yml` regenerates the OpenAPI
markdown and contracts. Gap: no blocking job fails when committed `packages/contracts/generated/**`
differs from a fresh generation; autofix pushes the difference instead.

### DIFY-EXT-06 — An optional dependency's outage degrades only its own feature

**Rule.** Failure of a dependency that is not needed for the task at hand (billing, usage
metering, tracing, a marketplace, an optional package that is not installed) MUST NOT fail that
task. The dependent part reports "unavailable" with its own typed error; the rest of the request
proceeds. An outage is never recorded as a negative answer (no entitlement, quota zero, feature
off), and conversely is never read as a grant of something that needs the dependency's
confirmation.

**Why.** One slow or failing side service takes down features that do not need it: a user's own
credentials stop working because a metering service is down, or unrelated endpoints fail because
one usage check failed to load.

**Test case.** `api/tests/unit_tests/core/test_provider_manager.py` ›
`test_billing_outage_preserves_custom_credentials_and_disables_hosting`;
`api/tests/unit_tests/services/test_credit_pool_service.py` ›
`test_billing_outage_does_not_permit_an_unreserved_hosted_call`.

### DIFY-EXT-07 — Outbound calls have a deadline, reuse a pooled client and close what they open

**Rule.** Every outbound call has an explicit timeout, and a group of calls made for one request
shares one deadline; a wait loop stops when its deadline passes. HTTP clients are created once
per process and request class and reused, never per call (DIFY-DATA-14 for what they may not
share). Every response body, stream and fallback connection is closed on all paths — success,
error, cancellation and before switching to a fallback transport.

**Why.** A client built per call pays the TLS setup each time on admission paths; an unclosed
body or a half-open stream leaks a connection until the pool is empty; a loop without a deadline
keeps a worker busy forever.

**Test case.** `api/tests/unit_tests/services/enterprise/test_base.py` ›
`test_concurrent_calls_share_one_client`, `test_error_response_does_not_close_shared_client`;
`api/tests/unit_tests/libs/test_archive_storage.py` ›
`test_get_object_stream_closes_body_when_cancelled`,
`test_download_closes_body_after_incomplete_read`.

### DIFY-EXT-08 — Coordinate backend app-invocation entry-point changes with the SaaS proxy

**Rule.** In SaaS deployments, App Runs and RPM enforcement is implemented by proxying Dify's
backend app-invocation entry points before execution reaches `api/`. Those entry points and the
request/attribution contracts the proxy inspects are a shared cross-service boundary:

| Surface            | Proxied invocation entry points                                                                                                                                                                          | Target-app / workspace attribution contract                                                                                                                                                                                                                                                                                                                                                                                                          |
| ------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Service API        | `POST /v1/completion-messages`, `POST /v1/chat-messages`, `POST /v1/workflows/run`, `POST /v1/workflows/<workflow_id>/run`                                                                               | `Authorization: Bearer` legacy app API key (`api_tokens` with `type = 'app'`) or Resource Access Token / AT (`sk-` via `resource_access_tokens` + `resource_access_tokens_relation` with optional `X-Dify-App-ID` selector or unique app binding, requiring active tenant/app and `enable_api`)                                                                                                                                                      |
| WebApp             | `POST /api/completion-messages`, `POST /api/chat-messages`, `POST /api/workflows/run`, `GET /api/messages/<message_id>/more-like-this`                                                                   | Signed WebApp passport (`<cookie_prefix>passport-<app_code>` via `X-App-Code`, falling back to `X-App-Passport`; HS256 JWT signed with `SECRET_KEY`, `sub = "Web API Passport"`, `app_id` claim)                                                                                                                                                                                                                                                     |
| Console            | `POST /console/api/apps/<app_id>/completion-messages`, `/chat-messages`, `/workflows/draft/run`, `/advanced-chat/workflows/draft/run`                                                                    | Path `<app_id>` (`apps.tenant_id`)                                                                                                                                                                                                                                                                                                                                                                                                                   |
| Installed App      | `POST /console/api/installed-apps/<installed_app_id>/completion-messages`, `/chat-messages`, `/workflows/run`, `GET /console/api/installed-apps/<installed_app_id>/messages/<message_id>/more-like-this` | Path `<installed_app_id>` (`installed_apps.app_id` → `apps.tenant_id`)                                                                                                                                                                                                                                                                                                                                                                               |
| Agent Console      | `POST /console/api/agent/<agent_id>/chat-messages`, `/build-chat/finalize`                                                                                                                               | Path `<agent_id>` (`COALESCE(agents.backing_app_id, agents.app_id)` → `apps.tenant_id`)                                                                                                                                                                                                                                                                                                                                                              |
| OpenAPI            | `POST /openapi/v1/apps/<app_id>/workflow:run`, `/chat:run`, `/advanced-chat:run`, `/completion:run`, `/draft/workflow:run`, `/draft/advanced-chat:run`                                                   | Path `<app_id>` and OpenAPI `Authorization: Bearer` credential: OAuth Access Token (`dfoa_` / `dfoe_` via SHA-256 hash in `oauth_access_tokens`), Personal Access Token / PAT (`dpat_` via `dify.pat.v1` HMAC with `SECRET_KEY` against `personal_access_tokens` + active `accounts`), or Resource Access Token / AT (`sk-` via `resource_access_tokens` + `resource_access_tokens_relation`, selecting the app by path rather than `X-Dify-App-ID`) |
| OpenAPI MCP bridge | `POST /openapi/v1/mcp` JSON-RPC 2.0 `tools/call` on `dify_write` for `run.console_app.workflow`, `run.console_app.advanced_chat`, `test.console_app.workflow`, `test.console_app.advanced_chat`          | `params.arguments.op`, `params.arguments.input.app_id`, JSON-RPC `id`, the same OpenAPI bearer credentials (OAuth AT `dfoa_`/`dfoe_`, PAT `dpat_`, Resource AT `sk-`), and `MCP_MAX_BODY_BYTES` size limit                                                                                                                                                                                                                                           |
| App MCP server     | `POST /mcp/server/<server_code>/mcp` JSON-RPC 2.0 `tools/call`                                                                                                                                           | Path `<server_code>` (`app_mcp_servers.server_code` → `apps.tenant_id`) and top-level JSON-RPC `method` / `id`; handler MUST read and validate the complete HTTP body before dispatching execution                                                                                                                                                                                                                                                   |
| Plugin inner API   | `POST /inner/api/invoke/app`                                                                                                                                                                             | Top-level JSON body `app_id` (within bounded JSON inspection)                                                                                                                                                                                                                                                                                                                                                                                        |

Non-invocation endpoints (management, task stop and event reconnect, file uploads, node-only
debugging, human-input submission, and non-`tools/call` MCP metadata methods) are outside App Runs
and RPM proxy interception; trigger webhooks, plugin trigger callbacks, and schedules are governed
separately.

Any change in `api/` that adds a new app-invocation route or multiplexed execution operation
(including enabling MCP exposure on additional `run.console_app.*` / `test.console_app.*`
operations), removes or alters a listed route's method or path, changes credential prefixes,
bearer header parsing, token/passport verification contracts (`SECRET_KEY`, HS256 `Web API
Passport` claims, `dify.pat.v1` HMAC, OAuth SHA-256 token hashes, `X-Dify-App-ID` selector,
cookie naming), body/JSON-RPC envelopes, `MCP_MAX_BODY_BYTES`, or the backing tables/columns
(`apps`, `tenants`, `accounts`, `api_tokens`, `resource_access_tokens`,
`resource_access_tokens_relation`, `personal_access_tokens`, `oauth_access_tokens`,
`installed_apps`, `agents`, `app_mcp_servers`), starts executing an App MCP request before reading
the complete HTTP body, or alters per-channel CORS, OpenAPI frame-protection headers, or client
handling of proxy-returned HTTP 429/403 and MCP JSON-RPC limit errors MUST be coordinated and
updated together with the corresponding SaaS proxy component(s) before rollout.

**Why.** Because App Runs and RPM checks sit at the proxy boundary rather than inside `api/`, an
uncoordinated new or renamed invocation entry point (or newly MCP-exposed run operation) silently
bypasses or fails enforcement; a changed credential prefix, PAT/AT/OAuth verification format,
passport contract, payload shape, or schema relation breaks workspace attribution; dispatching an
MCP call before full body receipt defeats pre-execution gating; and mismatched CORS or error
handling breaks clients when the proxy rejects a request.

**Test case.** `api/tests/unit_tests/controllers/test_proxied_app_invocation_contracts.py` ›
`test_all_proxied_app_invocation_routes_are_registered`,
`test_no_unreviewed_app_invocation_route_is_added_on_proxied_surfaces`,
`test_openapi_mcp_app_execution_operations_and_envelope_stay_pinned`,
`test_credential_prefixes_and_attribution_contracts_stay_pinned`,
`test_service_api_resource_token_uses_x_dify_app_id_selector_header`,
`test_attribution_schema_tables_and_columns_exist`,
`test_app_mcp_server_rejects_truncated_body_before_dispatch`.

### DIFY-EXT-09 — Preserve the authorised scope and deadline across full-text searches

**Rule.** When Dify serves a KnowledgeFS full-text request it MUST select the backend from
deployment configuration and isolate the index by tenant, knowledge space and index version.
The supplied text format MUST match that version. Each search window MUST stay within its
authorised IDs, limit and remaining deadline. Reject foreign or duplicate matches and
non-finite scores. A native filter may return IDs without scores. A missing index MUST fail
the search. A pending index may signal a bounded retry. Reads and cleanup MUST NOT allocate
a new tenant binding.

**Why.** A broader search can disclose another space's evidence. An empty response for an
unavailable index falsely tells the caller that nothing matched. Restarting the deadline for
each window can keep a search running after its caller has stopped waiting.

**Test case.** `api/tests/unit_tests/services/knowledge_fs/test_text_store.py` ›
`test_scope_isolation_and_missing_search_fails_closed`,
`test_raw_format_must_match_version_on_all_operations`,
`test_unauthorized_duplicate_and_nonfinite_matches_rejected` and
`test_raw_text_only_accepts_authorized_distinct_unscored_matches`.
`api/tests/unit_tests/controllers/inner_api/knowledge_fs/test_texts.py` ›
`test_search_deadline_interrupts_stalled_backend_and_runs_cleanup`,
`test_http_pending_response_preserves_retry_after_header` and
`test_http_cleanup_after_interrupted_first_write_does_not_initialize_database`.

### DIFY-EXT-10 — Authorise tenant storage separately from admitting each write

**Rule.** Dify owns the tenant assignment and write admission for direct KnowledgeFS
access to TiDB. A binding lookup MUST authenticate the caller and the signed request,
reject stale or replayed requests and fail closed when replay protection is unavailable.
Return credentials only for the requested tenant in a sealed, non-cacheable response
bound to the request. Only a write may request allocation. Concurrent first writes MUST
converge on one assignment. A missing SQL endpoint MUST NOT redirect a client to another
database or prevent use of an existing vector endpoint.

Each vector batch MUST pass the tenant's quota check before allocation or writing, even
when KnowledgeFS has cached credentials. An admission-only request MUST describe the batch
and MUST NOT resolve or disclose credentials. Document content, queries, vectors and lists
of authorised IDs stay outside this exchange. KnowledgeFS executes the direct storage
operations. The binding grants no authority over the service's metadata database.

**Why.** Reusing a connection across requests must not bypass quota checks, provision
storage during a read or give one workspace another workspace's data.

**Test case.** `api/tests/unit_tests/controllers/inner_api/knowledge_fs/test_tidb_binding.py` ›
`test_issued_binding_is_authenticated_once_and_bound_to_request`,
`test_nonce_storage_failure_is_not_an_authorization`,
`test_resolver_owner_mismatch_cannot_issue_cross_tenant_credentials`,
`test_admission_only_does_not_resolve_or_disclose_a_binding`,
`test_quota_failure_is_sanitized_and_prevents_allocation` and
`test_missing_cloud_metadata_allows_existing_vector_access`.
`api/tests/unit_tests/services/test_tidb_binding_service.py` ›
`test_read_without_binding_never_allocates` and `test_concurrent_first_writes_create_once`.

### DIFY-EXT-11 — Invalidate affected tenant credentials only after the binding change commits

**Rule.** With `VECTOR_STORE=tidb_on_qdrant`, Dify MUST track inserts, updates and
deletes of TiDB binding instances through the ORM. For each affected tenant, invalidate
credentials once after the outer transaction commits. A reassignment includes both the previous and new tenant. Discard
rolled-back changes, including changes in a rolled-back savepoint. Mark the shared cache
entry stale before notifying subscribers so an older lookup cannot overwrite that marker.
Bulk imports, direct SQL updates and rotations outside the ORM require explicit
invalidation of every affected tenant after commit.

An invalidation failure MUST preserve the committed result and emit a warning without
connection details. Delivery is best effort. KnowledgeFS owns credential expiry, local
cache eviction, retirement of connections using old credentials and the bounded refresh
after a storage authentication failure. See the credential rotation procedure in
`knowledge-fs: docs/tidb-direct.md`.

**Why.** Early invalidation can reload the previous password. Missing either owner on
reassignment can leave a process using credentials for a cluster the tenant no longer owns.

**Test case.** `api/tests/unit_tests/extensions/test_tidb_binding_invalidation.py` ›
`test_each_commit_flushes_affected_tenants_only`, `test_rollbacks_savepoints_and_reuse`
and `test_failed_cache_invalidation_cannot_undo_an_authoritative_commit`.
`api/tests/unit_tests/controllers/inner_api/knowledge_fs/test_tidb_binding.py` ›
`test_fresh_lookup_observes_changed_sql_endpoint`.
