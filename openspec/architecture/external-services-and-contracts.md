# External services and contracts

Use these rules when calling another service, publishing an interface or transferring data.

See [API schemas](../../api/controllers/API_SCHEMA_GUIDE.md),
[API contracts](../../api/README.md#api-contracts) and
[billing and SaaS calls](../../api/AGENTS.md#billing-and-saas-calls).
[DIFY-SEC-08](security-and-authorization.md#dify-sec-08) covers outbound request security.

## Rules

<a name="dify-ext-01"></a>

### DIFY-EXT-01 — Route calls through a typed client with explicit operations

**Rule.** Each integration MUST define its supported operations in one client. Declare the
method, request and response types, permissions, effects and limits for each operation. Bind
the destination and credentials together. Use that binding for connection checks and execution.
Reject unknown operations before sending credentials or opening a connection.

**Why.** Forwarding a caller's arbitrary path can expose unreviewed operations. A check against
a library default can succeed while the configured destination remains unusable.

**Evidence.** [c01cb5d119a] published each operation's effect and paired related operations
with the correct identifiers. [fbb9c1c249b] applied a configured base URL to validation.

**Check.** Configure a non-default endpoint with a path prefix. Capture the check and the
subsequent request at the transport. Verify the final paths and credential binding. An unknown
operation must produce no traffic.

<a name="dify-ext-02"></a>

### DIFY-EXT-02 — Let the service that owns the state apply the change

**Rule.** A change that depends on another service's current state MUST use an operation that
service can validate and apply atomically. Pass the intended effect and any expected revision.
Use the owner's response for assigned values such as identifiers, versions and expiry times.

**Why.** A caller that reads, edits and replaces a remote representation can overwrite a
concurrent update or discard fields the representation omits.

**Evidence.** [d80a16f715c] delegated a version-checked edit to one remote operation.
[1942925eb1a] preserved the expiry returned by the owner instead of a local placeholder.

**Check.** Submit two conflicting edits against one revision. Verify the stale edit receives a
conflict and the winning value survives. Compare the caller's saved state with the owner's
actual response.

<a name="dify-ext-03"></a>

### DIFY-EXT-03 — Preserve failures as validated, machine-readable outcomes

**Rule.** Adapters MUST check transport status and the operation's own success signal. Map
known failures to stable, documented public codes with validated details and approved messages.
Keep a safe fallback for unknown failures. Propagate errors on later pages and within open
streams to every consumer that requires a complete result.

**Why.** A successful handshake can precede a failed operation. A collector that returns the
partial output as complete hides the failure and can replace good data with an incomplete copy.

**Evidence.** [03fe4879a43] made recovery details part of the public error model.
[dae390d119d] propagated streamed failures through a collector that returned text.

**Check.** Deliver valid data followed by a refusal, then repeat with malformed error details.
Verify the code is safe to expose. Both the event reader and the collector must surface the
failure without exposing private diagnostics.

<a name="dify-ext-04"></a>

### DIFY-EXT-04 — Generate public schemas from runtime contracts

**Rule.** Published request and response schemas MUST come from the models that validate input
and serialise output. Include requirements imposed by routing and admission checks. Describe
read and write shapes separately when they differ. Preserve field location, multiplicity,
nullability and the meaning of omission.

**Why.** A generated client may compile while sending values in a location the handler ignores.
A generated default can also change an omitted field into an explicit update.

**Evidence.** [e0c6ca99305] derived query parameters from declared models. [baf775134eb]
included fields required by a guard in the published request variants.

**Check.** Send an omitted field, an explicit null and a valid zero through a generated client.
Compare the wire request, the value the handler accepts and the decoded response with the
published contract. Repeat with a missing field required by a guard.

<a name="dify-ext-05"></a>

### DIFY-EXT-05 — Regenerate derived artefacts with their sources

**Rule.** A source change MUST include its generated outputs and affected dependency locks in
the same commit. Use the declared generator and record the revision of each pinned external
input. Invalidate generation caches when transitive inputs change. Limit cleanup to outputs
owned by that generation step.

**Why.** Hand edits disappear during regeneration. Incremental builds can leave obsolete files
behind or remove the output of another generator sharing the same directory.

**Evidence.** [6157c67cfec] brought generated assets back into agreement with their sources.
[ad90cb91113] prevented individual jobs from clearing a shared output directory.

**Check.** Rename one input, remove another and change a shared dependency. Compare a clean
build in an empty directory with the proposed files. Verify obsolete outputs are absent,
unrelated files survive and a second generation has no diff.

<a name="dify-ext-06"></a>

### DIFY-EXT-06 — Isolate failures of optional dependencies

**Rule.** An operation MUST load only the dependencies it needs. Report optional failures
separately and preserve confirmed work. Distinguish an unavailable lookup from a verified
empty result. If a required check cannot run, stop the dependent action. Propagate cancellation
and loss of authority even during optional work.

**Why.** Loading every integration at startup turns a local outage into a service outage.
Retrying a completed write to recover optional metadata can repeat its effect.

**Evidence.** [949f9306988] deferred an unrelated lookup so cleanup could finish during an
outage. [e11a20ace4a] reported a missing optional package to the operation that needed it.

**Check.** Disable an integration before startup and again after a successful write. Verify
unrelated work still completes, callers needing the integration receive an explicit failure
and the write occurs once.

<a name="dify-ext-07"></a>

### DIFY-EXT-07 — Bound outbound waits and release each response

**Rule.** Finite operations MUST share one deadline across pool waits, connection setup,
reads, pages and retries. Enforce the remaining time during blocked reads. For subscriptions
that permit silence, bound setup and provide cancellation. Reuse compatible connection pools.
Close each response on success, failure, early exit and cancellation. Only the pool owner
closes the shared client.

**Why.** A fresh timeout per page permits an unbounded wait. Abandoned responses exhaust
available connections even when each request completes quickly.

**Evidence.** [61f39edfd35] bounded each additional page by the time remaining.
[64fab8ec0d6] released streaming responses on early termination and cancellation.

**Check.** Use a single-connection pool. Stall the second page until the deadline, then cancel
a separate silent subscription. After each exit, verify another request can immediately acquire
the connection slot.

<a name="dify-ext-08"></a>

### DIFY-EXT-08 — Coordinate backend app-invocation entry-point changes with the SaaS proxy

**Rule.** When a proxy enforces usage limits, the backend and proxy MUST agree on which
requests start work and which workspace incurs the charge. Coordinate changes to routes,
multiplexed operations, credentials, request parsing, attribution and refusal responses before
rollout. Validate the complete request body before dispatching a body-dependent operation.

**Why.** A new entry point can bypass enforcement. A different interpretation of the same
credential can charge the wrong workspace. Starting work before the proxy can refuse it
makes the limit ineffective.

**Evidence.** [09fea62ca9e] recorded the [SaaS invocation contract](#saas-invocation-contract)
and added [checks for route coverage and attribution](../../api/tests/unit_tests/controllers/test_proxied_app_invocation_contracts.py).

**Check.** Compare registered routes and multiplexed operations with the proxy's inventory.
Exercise each credential type and verify that both sides resolve the same app and workspace.
Send a truncated request and a request over the limit. Verify that neither starts execution
and that the client can read the refusal.

<a name="dify-ext-09"></a>

### DIFY-EXT-09 — Preserve the authorised scope and deadline across full-text searches

**Rule.** When a search spans multiple windows, each window MUST stay within the caller's
authorised scope and the original deadline. Validate returned IDs and scores against the
request. Distinguish an unavailable index from a successful search with no matches.

**Why.** A broader search can disclose another space's evidence. An empty response for an
unavailable index falsely tells the caller that nothing matched. Restarting the deadline for
each window can keep a search running after its caller has stopped waiting.

**Evidence.** [75237553065] added [scoped full-text search](#full-text-search) and
checked the remaining time while retrieving results.

**Check.** Search two spaces with overlapping content. Return an out-of-scope ID in a later
window and verify rejection. Stall that window on a second request and confirm the original
deadline ends the search and releases the resources.

<a name="dify-ext-10"></a>

### DIFY-EXT-10 — Authorise tenant storage separately from admitting each write

**Rule.** Resolve storage only for the authenticated tenant. Reads MUST NOT provision
storage. Require fresh admission for every quota-controlled write, including writes on
cached connections. An admission-only request MUST NOT return credentials.

**Why.** Reusing a connection across requests must not bypass quota checks, provision
storage during a read or give one workspace another workspace's data.

**Evidence.** [75237553065] separated [storage assignment and write admission](#tenant-storage-and-write-admission).
[9d9f694cd41] verified that concurrent first writes obtain one assignment.

**Check.** Start two first writes for one tenant and verify a single allocation. Deny the next
batch while the connection is warm. Confirm that nothing is written and that the admission
response contains no credentials. Replay the original lookup and verify rejection.

<a name="dify-ext-11"></a>

### DIFY-EXT-11 — Invalidate affected tenant credentials only after the binding change commits

**Rule.** Invalidate affected credentials after the outer transaction commits. Include
both owners of a reassignment and exclude rolled-back changes. Mark the shared entry stale
before notifying readers. A delivery failure MUST leave the committed change intact.

**Why.** Early invalidation can reload the previous password. Missing either owner on
reassignment can leave a process using credentials for a cluster the tenant no longer owns.

**Evidence.** [75237553065] tied [credential invalidation](#credential-invalidation) to
transaction completion and covered rollback and reassignment.

**Check.** Reassign a binding inside a savepoint and roll it back. Verify no notification.
Commit a reassignment while a lookup is in flight. Verify both owners are invalidated once
and the old result cannot repopulate the cache. Fail delivery and verify the new owner
remains authoritative.

<a name="dify-ext-12"></a>

### DIFY-EXT-12 — Resolve transferred references in the destination before writing

**Rule.** A transfer MUST distinguish bundled objects from references to existing resources.
Validate the format and permissions, then plan the destination identity mapping before
creating dependants. Rewrite only declared references and preserve version pins. On failure,
roll back or compensate only the resources created by that attempt.

**Why.** Source identifiers can refer to unrelated objects in the destination. Processing in
file order breaks forward references, and indiscriminate rollback can delete pre-existing data.

**Evidence.** [dad74d78465] removed source identifiers from exported manifests.
[2fc0a671250] allocated destination identifiers before rewriting references and tracked new
objects for cleanup.

**Check.** Import a bundle with a forward reference and an existing shared resource. Reverse
the file order and compare the resolved references. Inject a failure after the first creation.
Verify the shared object survives and the new object is removed.

<a name="dify-ext-13"></a>

### DIFY-EXT-13 — Decode streamed records independently of network chunks

**Rule.** Stream readers MUST retain incomplete characters, delimiters and records across
reads. Split only at protocol boundaries and preserve payload whitespace. Process data in a
terminal record before signalling completion. Apply backpressure or bound the queue between
reader and consumer.

**Why.** Transport buffering can split a character or combine several records. A parser that
assumes one event per read loses data. An eager reader can buffer the entire stream for a slow
consumer.

**Evidence.** [75b2eac4b9b] decoded lines incrementally across reads. [969572d1537] let the
consumer control when reading continued.

**Check.** Replay a stream containing multibyte text, a split delimiter and a final data record
at every possible byte split. Compare the complete event sequence and payloads. Pause the
consumer and confirm the buffered data stays bounded.

<a name="dify-ext-14"></a>

### DIFY-EXT-14 — Retry only when both the input and the effect are replayable

**Rule.** One layer MUST own retries within the original deadline. Retry a transient failure
only when the input can be reproduced and the operation is idempotent, the receiver deduplicates
the same request identity or the protocol confirms execution never began. Preserve confirmed
steps when resuming partial work.

**Why.** A lost reply can follow a committed write. A second attempt can duplicate the effect,
and nested retry loops multiply the number of sends.

**Evidence.** [0cd3824608d] stopped automatic write retries after transport failures.
[0be453d27b2] stopped replaying a whole batch once the receiver had accepted part of it.

**Check.** Drop the response after a write commits. Compare a receiver with deduplication to
one without it. Verify one effect, the same identity on permitted retries and an
explicit unknown outcome when completion cannot be confirmed.

<a name="dify-ext-15"></a>

### DIFY-EXT-15 — Translate supported versions at the boundary

**Rule.** Readers MUST recognise supported versions or shapes explicitly and convert them to
one validated internal representation. Keep the preferred version separate from the supported
set. Limit compatibility handling to the affected operation. Reject unsupported input before
changing state. Writers honour the negotiated format.

**Why.** Raising a preferred version can strand older clients during rollout. A broad fallback
can interpret malformed data as an empty collection and overwrite valid state.

**Evidence.** [905f6b77829] retained the previous version when the preferred version advanced.
[ba5e7d76fd8] accepted legacy list formats only for the operation that had emitted them.

**Check.** Replay old and current writers' output through each reader that can run during
rollout or rollback. Compare decoded values and verify an unknown version or malformed legacy
record leaves the last valid state intact.

<a name="dify-ext-16"></a>

### DIFY-EXT-16 — Preserve input identity across batch operations

**Rule.** Batch adapters MUST retain each input's key or position before splitting, filtering,
caching or parallel execution. Validate returned keys or positional counts for each request
before caching results. Preserve duplicate positions and missing slots where the contract
requires them. Reassemble output in the promised order.

**Why.** A short reply and an extra result in another batch can cancel out in the total.
Misassigned results can then persist under the wrong cache keys.

**Evidence.** [a1cd043fdc1] restored original positions when combining cache hits and misses.
[8d81c30003c] grouped results by input before combining parallel work.

**Check.** Mix repeated inputs, hits and misses with a short final batch. Finish workers in
reverse order. Compare cold and warm results by position, then return an extra item and
verify the invalid reply never enters the cache.

## SaaS invocation contract

The SaaS proxy enforces App Runs and RPM limits before requests reach `api/`.
[DIFY-EXT-08](#dify-ext-08) applies to the following entry points and attribution fields.

| Surface            | Proxied invocation entry points                                                                                                                                                                          | Target-app / workspace attribution contract                                                                                                                                                                                                                                                                                                                                                                                                          |
| ------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Service API        | `POST /v1/completion-messages`, `POST /v1/chat-messages`, `POST /v1/workflows/run`, `POST /v1/workflows/<workflow_id>/run`                                                                               | `Authorization: Bearer` legacy app API key (`api_tokens` with `type = 'app'`) or Resource Access Token / AT (`sk-` via `resource_access_tokens` + `resource_access_tokens_relation` with optional `X-Dify-App-ID` selector or unique app binding, requiring active tenant/app and `enable_api`)                                                                                                                                                      |
| WebApp             | `POST /api/completion-messages`, `POST /api/chat-messages`, `POST /api/workflows/run`, `GET /api/messages/<message_id>/more-like-this`                                                                   | Signed WebApp passport (`<cookie_prefix>passport-<app_code>` via `X-App-Code`, falling back to `X-App-Passport`; HS256 JWT signed with `SECRET_KEY`, `sub = "Web API Passport"`, `app_id` claim)                                                                                                                                                                                                                                                     |
| Console            | `POST /console/api/apps/<app_id>/completion-messages`, `/chat-messages`, `/workflows/draft/run`, `/advanced-chat/workflows/draft/run`                                                                    | Path `<app_id>` (`apps.tenant_id`)                                                                                                                                                                                                                                                                                                                                                                                                                   |
| Installed App      | `POST /console/api/installed-apps/<installed_app_id>/completion-messages`, `/chat-messages`, `/workflows/run`, `GET /console/api/installed-apps/<installed_app_id>/messages/<message_id>/more-like-this` | Path `<installed_app_id>` (`installed_apps.app_id` → `apps.tenant_id`)                                                                                                                                                                                                                                                                                                                                                                               |
| Agent Console      | `POST /console/api/agent/<agent_id>/chat-messages`, `/build-chat/finalize`                                                                                                                               | Path `<agent_id>` (`COALESCE(agents.backing_app_id, agents.app_id)` → `apps.tenant_id`)                                                                                                                                                                                                                                                                                                                                                              |
| OpenAPI            | `POST /openapi/v1/apps/<app_id>/workflow:run`, `/chat:run`, `/advanced-chat:run`, `/completion:run`, `/draft/workflow:run`, `/draft/advanced-chat:run`                                                   | Path `<app_id>` and OpenAPI `Authorization: Bearer` credential: OAuth Access Token (`dfoa_` / `dfoe_` via SHA-256 hash in `oauth_access_tokens`), Personal Access Token / PAT (`dpat_` via `dify.pat.v1` HMAC with `SECRET_KEY` against `personal_access_tokens` + active `accounts`), or Resource Access Token / AT (`sk-` via `resource_access_tokens` + `resource_access_tokens_relation`, selecting the app by path rather than `X-Dify-App-ID`) |
| OpenAPI MCP bridge | `POST /openapi/v1/mcp` JSON-RPC 2.0 `tools/call` on `dify_write` for `run.console_app.workflow`, `run.console_app.advanced_chat`, `test.console_app.workflow`, `test.console_app.advanced_chat`          | `params.arguments.op`, `params.arguments.input.app_id`, JSON-RPC `id`, the same OpenAPI bearer credentials (OAuth AT `dfoa_`/`dfoe_`, PAT `dpat_`, Resource AT `sk-`), and `MCP_MAX_BODY_BYTES` size limit                                                                                                                                                                                                                                           |
| App MCP server     | `POST /mcp/server/<server_code>/mcp` JSON-RPC 2.0 `tools/call`                                                                                                                                           | Path `<server_code>` (`app_mcp_servers.server_code` → `apps.tenant_id`) and top-level JSON-RPC `method` / `id`. The handler MUST read and validate the complete HTTP body before dispatching execution                                                                                                                                                                                                                                               |
| Plugin inner API   | `POST /inner/api/invoke/app`                                                                                                                                                                             | Top-level JSON body `app_id` (within bounded JSON inspection)                                                                                                                                                                                                                                                                                                                                                                                        |

Non-invocation endpoints (management, task stop and event reconnect, file uploads, node-only
debugging, human-input submission, and non-`tools/call` MCP metadata methods) are outside App Runs
and RPM proxy interception. Trigger webhooks, plugin trigger callbacks, and schedules are governed
separately.

Coordinate updates to `api/` and the corresponding SaaS proxy components before rolling out
any of the following changes.

- Add, remove or change an invocation route, method or multiplexed execution operation.
  This includes exposing additional `run.console_app.*` or `test.console_app.*` operations
  through MCP.
- Change credential prefixes, bearer header parsing, cookie names, the `X-Dify-App-ID`
  selector or token verification. This includes `SECRET_KEY`, HS256 `Web API Passport`
  claims, `dify.pat.v1` HMAC and OAuth SHA-256 token hashes.
- Change body or JSON-RPC envelopes, `MCP_MAX_BODY_BYTES` or when App MCP dispatches work.
  App MCP must read and validate the complete HTTP body before dispatch.
- Change attribution tables or columns in `apps`, `tenants`, `accounts`, `api_tokens`,
  `resource_access_tokens`, `resource_access_tokens_relation`, `personal_access_tokens`,
  `oauth_access_tokens`, `installed_apps`, `agents` or `app_mcp_servers`.
- Change per-channel CORS, OpenAPI frame-protection headers or how clients handle HTTP 429,
  HTTP 403 and MCP JSON-RPC limit errors returned by the proxy.

## KnowledgeFS storage contract

### Full-text search

[DIFY-EXT-09](#dify-ext-09)

When Dify serves a KnowledgeFS full-text request it MUST select the backend from
deployment configuration and isolate the index by tenant, knowledge space and index version.
The supplied text format MUST match that version. Each search window MUST stay within its
authorised IDs, limit and remaining deadline. Reject foreign or duplicate matches and
non-finite scores. A native filter may return IDs without scores. A missing index MUST fail
the search. A pending index may signal a bounded retry. Reads and cleanup MUST NOT allocate
a new tenant binding.

**Test cases.** [test_text_store.py](../../api/tests/unit_tests/services/knowledge_fs/test_text_store.py) ›
`test_scope_isolation_and_missing_search_fails_closed`,
`test_raw_format_must_match_version_on_all_operations`,
`test_unauthorized_duplicate_and_nonfinite_matches_rejected` and
`test_raw_text_only_accepts_authorized_distinct_unscored_matches`.
[test_texts.py](../../api/tests/unit_tests/controllers/inner_api/knowledge_fs/test_texts.py) ›
`test_search_deadline_interrupts_stalled_backend_and_runs_cleanup`,
`test_http_pending_response_preserves_retry_after_header` and
`test_http_cleanup_after_interrupted_first_write_does_not_initialize_database`.

### Tenant storage and write admission

[DIFY-EXT-10](#dify-ext-10)

Dify owns the tenant assignment and write admission for direct KnowledgeFS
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

**Test cases.** [test_tidb_binding.py](../../api/tests/unit_tests/controllers/inner_api/knowledge_fs/test_tidb_binding.py) ›
`test_issued_binding_is_authenticated_once_and_bound_to_request`,
`test_nonce_storage_failure_is_not_an_authorization`,
`test_resolver_owner_mismatch_cannot_issue_cross_tenant_credentials`,
`test_admission_only_does_not_resolve_or_disclose_a_binding`,
`test_quota_failure_is_sanitized_and_prevents_allocation` and
`test_missing_cloud_metadata_allows_existing_vector_access`.
[test_tidb_binding_service.py](../../api/tests/unit_tests/services/test_tidb_binding_service.py) ›
`test_read_without_binding_never_allocates` and `test_concurrent_first_writes_create_once`.

### Credential invalidation

[DIFY-EXT-11](#dify-ext-11)

With `VECTOR_STORE=tidb_on_qdrant`, Dify MUST track inserts, updates and
deletes of TiDB binding instances through the ORM. For each affected tenant, invalidate
credentials once after the outer transaction commits. A reassignment includes both the
previous and new tenant. Discard rolled-back changes, including changes in a rolled-back
savepoint. Mark the shared cache entry stale before notifying subscribers so an older
lookup cannot overwrite that marker.
Bulk imports, direct SQL updates and rotations outside the ORM require explicit
invalidation of every affected tenant after commit.

An invalidation failure MUST preserve the committed result and emit a warning without
connection details. Delivery is best effort. KnowledgeFS owns credential expiry, local
cache eviction, retirement of connections using old credentials and the bounded refresh
after a storage authentication failure. See the credential rotation procedure in
`knowledge-fs: docs/tidb-direct.md`.

**Test cases.** [test_tidb_binding_invalidation.py](../../api/tests/unit_tests/extensions/test_tidb_binding_invalidation.py) ›
`test_each_commit_flushes_affected_tenants_only`, `test_rollbacks_savepoints_and_reuse`
and `test_failed_cache_invalidation_cannot_undo_an_authoritative_commit`.
[test_tidb_binding.py](../../api/tests/unit_tests/controllers/inner_api/knowledge_fs/test_tidb_binding.py) ›
`test_fresh_lookup_observes_changed_sql_endpoint`.

[c01cb5d119a]: https://github.com/langgenius/dify/commit/c01cb5d119a69532df73ec20da8daa18cf44e0fb '2026-10-28'
[fbb9c1c249b]: https://github.com/langgenius/dify/commit/fbb9c1c249b8e3a956a708975c2780a8abf0baa6 '2024-11-14'
[d80a16f715c]: https://github.com/langgenius/dify/commit/d80a16f715c91d0dbeee21fa2c280fcd2a8c726b '2026-11-27'
[1942925eb1a]: https://github.com/langgenius/dify/commit/1942925eb1a541f6fafb50151b63121d5925bf1b '2026-09-04'
[03fe4879a43]: https://github.com/langgenius/dify/commit/03fe4879a432da2c3926985ddef56d36e51df4ba '2026-10-29'
[dae390d119d]: https://github.com/langgenius/dify/commit/dae390d119d2af7f8bd60d64b87d8df45a33477d '2026-10-20'
[e0c6ca99305]: https://github.com/langgenius/dify/commit/e0c6ca9930544d384d85deb0f379d2553ed1ac87 '2026-06-12'
[baf775134eb]: https://github.com/langgenius/dify/commit/baf775134eb68426871116c854cecdf048669948 '2026-06-17'
[6157c67cfec]: https://github.com/langgenius/dify/commit/6157c67cfec80936bf20f798126051962e2daa6a '2025-10-10'
[ad90cb91113]: https://github.com/langgenius/dify/commit/ad90cb911138f6b27af996c87afe34fbb5a4ed16 '2026-09-04'
[949f9306988]: https://github.com/langgenius/dify/commit/949f93069881162e188c282574ac4cadc7db2490 '2026-04-27'
[e11a20ace4a]: https://github.com/langgenius/dify/commit/e11a20ace4ac9614ef9081638183792719f3f9dd '2026-09-23'
[61f39edfd35]: https://github.com/langgenius/dify/commit/61f39edfd35507bcd929c2014cf43f144d20c628 '2026-11-20'
[64fab8ec0d6]: https://github.com/langgenius/dify/commit/64fab8ec0d6ce76d011e59cbd55f57cd0a6519ff '2026-11-19'
[09fea62ca9e]: https://github.com/langgenius/dify/commit/09fea62ca9e09b56f6d914c78f7cce21e22cec1b '2026-12-22'
[75237553065]: https://github.com/langgenius/dify/commit/75237553065ae5e9924c4c69858e8850d7bf4d18 '2026-12-17'
[9d9f694cd41]: https://github.com/langgenius/dify/commit/9d9f694cd41a661554719a4a672ea44dbb6ab98c '2026-12-28'
[0cd3824608d]: https://github.com/langgenius/dify/commit/0cd3824608d5e518e3613b380aa111080b413fa7 '2026-10-06'
[0be453d27b2]: https://github.com/langgenius/dify/commit/0be453d27b22f8495009bd1fd4ae4cd7f39773cd '2026-11-05'
[905f6b77829]: https://github.com/langgenius/dify/commit/905f6b778290e445fa90fa23c95327e4ff98a78c '2026-10-14'
[ba5e7d76fd8]: https://github.com/langgenius/dify/commit/ba5e7d76fd814e0dd6aa18ff8b23ba3523d0fcdd '2026-08-18'
[a1cd043fdc1]: https://github.com/langgenius/dify/commit/a1cd043fdc1f8f9b3ab8d4bf2bd2d32b63c1f874 '2023-12-03'
[8d81c30003c]: https://github.com/langgenius/dify/commit/8d81c30003cb481aa05701b38095d3da15572996 '2026-12-09'
[dad74d78465]: https://github.com/langgenius/dify/commit/dad74d78465ebfeb6c3093e8863474da2bd0b9f7 '2026-10-13'
[2fc0a671250]: https://github.com/langgenius/dify/commit/2fc0a6712505dd160af6e7d6ea7f19e607d2f122 '2026-10-27'
[75b2eac4b9b]: https://github.com/langgenius/dify/commit/75b2eac4b9b3bc7e31154a70afdd21f34994fbed '2026-12-01'
[969572d1537]: https://github.com/langgenius/dify/commit/969572d1537a3f1d066278556f401fe111966d50 '2026-11-24'
