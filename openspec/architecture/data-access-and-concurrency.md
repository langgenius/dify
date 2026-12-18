# Data access, transactions and concurrency

Scope: every piece of backend code that reads or writes shared state — SQLAlchemy sessions and
statements, Redis keys, Celery tasks and outbox-style commands — and what happens when two
requests, workers or deployments touch the same state.

Read with `docs/BACKEND_SQLALCHEMY.md`, `docs/BACKEND_DATABASE_SCHEMA.md` and the Consistency
section of `docs/BACKEND_ARCHITECTURE.md`.

## Rules

### DIFY-DATA-01 — Every statement on owned data filters by the complete owner chain

**Rule.** A read or write of tenant-owned rows MUST carry the owner predicates (`tenant_id`, and
the parent resource when rows hang under one) in the statement itself; looking a row up by id and
checking ownership afterwards in Python is not allowed. Owner identifiers are explicit arguments
of every port and repository call. A file, upload or other artefact created on behalf of a caller
is stored under that caller's identity, not under whoever happened to run the code.

**Why.** An id-only lookup lets a caller who knows or guesses an id read or change another
workspace's data; an artefact stored under the wrong owner is later invisible to the person it
belongs to or visible to someone else.

**Evidence.**

- `docs/BACKEND_SQLALCHEMY.md` › "Enforce tenant_id scoping on shared-resource queries";
  `docs/BACKEND_ARCHITECTURE.md` › Adapters ("Every statement filters by the complete owner
  chain") and Review checks.
- `99683fe2e89` fix(trigger): store webhook uploads under the trigger end user (#44995).
- `6679e54ceaa` test(file-grants): enforce persisted file ownership boundaries (#46096);
  `9dbb3edf631` test(api): verify segment ownership rejection with unbound session (#45148).

**Test case.** `api/tests/e2e_tests/containers/services/test_webhook_service.py` (uploads are owned
by the trigger's end user). Gap: no static check finds a `select(Model).where(Model.id == …)` on a
tenant-owned model without a tenant predicate; proposed: an ast-grep guard over `api/repositories`
with a list of tenant-owned models.

### DIFY-DATA-02 — A helper works inside its caller's transaction; the caller owns the commit

**Rule.** A function that receives a `Session` MUST NOT commit, roll back or open its own
transaction; it stages its rows (`flush()` when it needs generated values) and returns. The unit
that made the decision commits once, so the decision and all its effects persist or fail
together. Writes that must be atomic (a parent and its dependants, a batch delete with its
cascade) run in one transaction. When work done before a refusal must still persist (for example
a revocation), the refusal is returned as a value, not raised through the transaction.

**Why.** A helper that commits ends the caller's transaction early: the next statement runs
outside it or on a closed transaction, a failure in between leaves half of the decision
persisted, and a "missing" row is reported for data the same request just wrote.

**Evidence.**

- `efaaa82b6f5` fix(api): stage hit-testing query log with flush instead of committing caller
  session (#44084) — a logging helper's `session.commit()` closed the caller's transaction before
  its next lookup.
- `8023189566d` fix: use caller session for Qdrant annotation bindings (#43543) — vector backends
  now receive the caller's session, which "belongs to the caller and must not be committed,
  rolled back, or closed here" (`api/core/rag/datasource/vdb/vector_factory.py`).
- `2738bad1fed` fix(api): keep workflow log cleanup in one transaction (#37897).
- `fad500af448` fix(api): let MCP chatflow generation commit its session (#44636) — a
  `sessions.begin()` block wrapped code that commits the session itself and failed on a closed
  transaction; one owner now holds a plain session and commits once.
- `aeb882288dd` — `api/services/knowledge_agent/tokens.py`: "Every method works inside the
  caller's session, so issuing and revoking stay atomic with whatever decided them";
  `authorization.py`: "Refusals are returned, not raised, inside the transactions above so
  revocations commit."

**Test case.** `api/tests/unit_tests/schedule/test_clean_workflow_runlogs_precise.py` ›
`test_delete_batch_keeps_cascade_in_caller_transaction`;
`api/tests/unit_tests/services/authorization_server/test_edges.py` ›
`test_a_second_redemption_is_refused_and_revokes_the_grant_and_its_tokens`.

### DIFY-DATA-03 — Hold no transaction, pooled connection or lock across slow work

**Rule.** Network calls (model providers, external APIs, credential validation), long
computation and waiting on a stream MUST run outside any open database transaction and outside
any distributed lock: read what the work needs, close or commit the session, do the work, then
open a short transaction for the result. A request MUST NOT hold one pooled connection while it
opens a second session. A lock covers only the check and the write it protects, and the
transaction inside it commits before the lock is released.

**Why.** Each in-flight request then needs a connection for as long as an external service takes
to answer; at pool capacity every connection is held by a request waiting for a second one and
all of them time out. A lock held across a slow call expires before the work ends and stops
protecting anything.

**Evidence.**

- `docs/BACKEND_SQLALCHEMY.md` › "Keep transaction windows short: avoid network I/O, heavy
  computation, or unrelated work inside the transaction"; `docs/BACKEND_ARCHITECTURE.md` ›
  "Keep external I/O outside open transactions."
- `81fd7041297` fix(api): release the request session before Service API handlers run (#46244) —
  the docstring of `_release_request_session_connection` in
  `api/controllers/service_api/wraps.py` states the pool-exhaustion invariant.
- `c2b9c300636` fix(api): stop blocking workflow runs from pinning and exhausting DB connections
  (#46254); `a8eeb467cc1` refactor(api): stop holding a database session across embedding model
  calls (#45788).
- `9f5a7033c60` fix(api): validate builtin tool credentials outside the create lock (#44371) —
  validation "may call external services, so it runs before the lock is taken"; the count and
  name checks stay inside it.

**Test case.** `api/tests/unit_tests/controllers/service_api/test_wraps.py` ›
`test_account_admission_releases_request_session_before_handler`;
`api/tests/unit_tests/core/rag/embedding/test_cached_embedding.py` ›
`test_model_call_holds_no_database_connection`;
`api/tests/unit_tests/services/tools/test_builtin_tools_manage_service.py` ›
`test_validates_credentials_before_acquiring_lock`,
`test_commits_credential_before_releasing_lock`.

### DIFY-DATA-04 — Side effects outside the database happen after the commit

**Rule.** Cache invalidation, task dispatch, signals and notifications that follow a write MUST
run after the transaction has committed (an `after_commit` hook, or the caller dispatching with
values read before the row was deleted or expired). A failure of such an effect after the commit
MUST NOT fail the operation that already succeeded; the code is written so that a missed effect
is safe (the reader re-checks the stored state). When delivery must be guaranteed, the intent is
stored in the same transaction and dispatched afterwards with retries.

**Why.** An effect fired before the commit races it: a concurrent reader re-populates the cache
with the old value for its whole lifetime, or a cleanup task runs before the deletion is visible
and leaves orphans. An effect that fails the call after the commit loses a result that cannot be
asked for again.

**Evidence.**

- `docs/BACKEND_ARCHITECTURE.md` › Business rules ("Trigger side effects after the write commits")
  and the outbox paragraph.
- `56b627899eb` — "a rotated access token is refused at once (cache invalidated after commit,
  bearer compared with the current hash)"; `api/repositories/oauth/grant_repository.py` ›
  `_invalidate_after_commit`.
- `06b8640c4ae` fix(api): discard index entries of documents deleted during indexing (#44364) —
  the deletion signal now fires "only after the deletion commits", with the ids read beforehand.

**Test case.** `api/tests/unit_tests/services/authorization_server/test_edges.py` ›
`test_a_cache_outage_after_the_rotation_committed_neither_loses_the_new_tokens_nor_keeps_the_old_one`;
`api/tests/unit_tests/services/knowledge/indexing/adapters/test_execution.py` ›
`test_document_deleted_during_its_keyword_write_leaves_no_orphan_keywords`.

### DIFY-DATA-05 — A check and the write it guards are atomic, by a named mechanism

**Rule.** When a write depends on state another writer can change (still exists, still owned,
count below a limit, name unused, value unchanged, token unspent), the check and the write MUST
be made atomic by one of: a database constraint translated into the slice's error; a conditional
write that treats zero affected rows as a conflict; a row lock (`FOR UPDATE`) or distributed lock
held across both, with the state re-read after the lock is taken. A one-time value (authorisation
code, OAuth state, proxy context) is consumed with a single atomic operation (`GETDEL`,
`SET … NX`), never read and then deleted. Reads made before the lock are advisory. The port's
documentation names the mechanism. Writers that lock several rows of one aggregate (a grant, its
bearer row and its refresh tokens) lock its root row first, so they queue instead of deadlocking.

**Why.** Check-then-write across two statements lets two requests both pass: a one-time code is
redeemed twice, a revoked record is written to again, a per-tenant limit is exceeded.

**Evidence.**

- `docs/BACKEND_ARCHITECTURE.md` › Consistency; `docs/BACKEND_SQLALCHEMY.md` › "Protect write
  paths with concurrency safeguards".
- `d7e47538d87` fix: consume OAuth proxy contexts atomically (#46001) — `redis.get` followed by
  `redis.delete` became `redis.getdel`.
- `aeb882288dd` — "An authorization code redeemed twice at the same moment is now refused and the
  grant revoked": the "used" marker is reserved with `SET … NX EX` before anything is issued.
- `56b627899eb` — "A grant update checks and writes under one row lock"; `aeb882288dd` — "updating
  an expired grant is a 404, not a crash".
- `9f5a7033c60` — the count limit and the name are checked inside the lock.
- `ca7065e69b6` fix(api): compare datasource credentials as JSON on MySQL (#44039) — an
  "update if unchanged" conditional write whose comparison was wrong on one dialect.

**Test case.** `api/tests/e2e_tests/containers/services/plugin/test_oauth_proxy_context.py` ›
`test_oauth_context_can_only_be_consumed_once_concurrently`;
`api/tests/unit_tests/services/authorization_server/test_edges.py` ›
`test_a_concurrent_second_redemption_cannot_slip_between_the_code_and_its_marker`;
`api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_a_connection_revoked_while_its_bases_are_being_checked_is_not_written_to`;
`api/tests/unit_tests/services/tools/test_builtin_tools_manage_service.py` ›
`test_checks_count_limit_inside_lock`;
`api/tests/unit_tests/services/authorization_server/test_authorization.py` ›
`test_agents_approved_before_either_signed_in_cannot_pass_the_limit`;
`api/tests/unit_tests/repositories/oauth/test_access_token_repository.py` ›
`test_a_stale_expiry_never_retires_the_token_a_refresh_just_rotated_in`;
`api/tests/unit_tests/repositories/oauth/test_grant_repository.py` ›
`test_every_write_of_a_grant_takes_the_grant_row_first`; CI workflow
`.github/workflows/mysql-transaction-tests.yml`.

### DIFY-DATA-06 — Serialise first-time creation of shared state, and tell the loser to retry

**Rule.** Creating state on first use (a draft, a collection and its index, a refreshed
credential) MUST run under a lock scoped to that resource, taken without blocking the request
indefinitely; after taking it, the state is read again and an existing result is accepted, never
recreated or overwritten. A contender that cannot proceed gets an explicit, retryable answer
(conflict, or 503 with `Retry-After`), never a 500. The lock covers the creation only and is
released before normal I/O.

**Why.** Two first writers race: one gets a constraint error or half-visible schema, both create
a row, or the second overwrites what the first saved.

**Evidence.**

- `c6a3bdb00d9` fix(workflow): serialize concurrent draft initialization (#47178) —
  `api/services/workflow/draft_creation_lock.py`; competing first saves create one draft and the
  loser is told about the conflict.
- `c0fa7b26c46` fix(knowledge-fs): serialize TiDB vector initialization (#44845) — contenders get
  `VectorCollectionPendingError`, mapped to 503 with `Retry-After`.
- `5907db83b0d` fix(oauth): serialize and persist provider credential refreshes (#32195) —
  concurrent refreshes of one credential are serialised; a refresh that cannot run answers with
  one documented retryable response.

**Test case.** `api/tests/e2e_tests/containers/services/test_workflow_service.py` ›
`test_competing_first_saves_create_one_draft`;
`api/tests/unit_tests/services/app/test_console_gateway.py` ›
`test_create_draft_keeps_an_existing_first_save`;
`api/tests/unit_tests/services/knowledge_fs/test_vector_store.py` ›
`test_tidb_first_writer_rechecks_schema_after_acquiring_initialization_lock`;
`api/tests/unit_tests/controllers/inner_api/knowledge_fs/test_vectors.py` ›
`test_http_pending_response_preserves_retry_after_header`.

### DIFY-DATA-07 — Ask about known ids by id; a page is never the whole collection

**Rule.** To learn something about known ids (names, readability, membership) the code MUST
query by those ids, in batches of the callee's limit. It MUST NOT fetch "the first page" of a
collection and filter it in memory. A consumer of a paginated API or protocol that needs the
complete set follows the cursor to the end (with a stated cap); a list endpoint that can grow
without bound is paginated and searched on the server from the start.

**Why.** Everything works until a workspace has more items than one page: then a caller's own
resources are missing, tools beyond the first page do not exist, and a permission dialog cannot
find the member it should offer.

**Evidence.**

- `56b627899eb` — "a grant's knowledge bases are resolved by id, not by scanning a capped list".
- `36f9bb69e6c` fix(mcp): collect all tool discovery pages (#43842) — only the first page of a
  remote server's tool list was read.
- `aa15427c703` fix: paginate workspace members and search access permission candidates (#47461).
- `3f2ae7eb96a` feat: export app and agent logs as CSV (#46799) — Agent log filters displayed
  internal end-user IDs because the list omitted the session labels for those IDs.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_oauth_and_mcp.py` ›
`test_list_knowledge_bases_looks_its_bases_up_by_id_so_a_large_workspace_hides_none`;
`api/tests/unit_tests/repositories/workspace/test_workspace_repository.py` ›
`test_member_pages_scope_search_and_resolve_only_page_roles`;
`api/tests/unit_tests/repositories/agent/test_agent_observability_repository.py` ›
`test_list_logs_keeps_filter_ids_and_resolves_session_ids_within_each_source`;
`api/tests/unit_tests/services/authorization_server/test_connections.py` ›
`test_newer_sign_ins_on_another_server_never_hide_an_openapi_one`.

### DIFY-DATA-08 — Page over a total order, and count without sorting

**Rule.** A keyset- or cursor-paginated query MUST order by a unique tie-breaker after the sort
column (`ORDER BY created_at DESC, id DESC`) and its "after" predicate MUST use the same compound
key (`created_at < x OR (created_at = x AND id < y)`). The total count is computed from the
statement without its `ORDER BY`. A sort that must place NULLs is written so that every supported
database orders it the same way (DIFY-DATA-10).

**Why.** With `created_at` alone, rows that share a timestamp are skipped or repeated across
pages. A retained `ORDER BY` makes the database sort the whole match set just to count it and
saturates I/O on large tables.

**Evidence.**

- `310c2e38a5b` fix(api): preserve timestamp ties in message pagination (#44023).
- `d62f0791a0a` fix(api): strip ORDER BY from pagination count subquery (#45735) —
  `api/libs/pagination.py`.
- `f5cae556ed9` fix(api): preserve workflow comment reply order (#46915) — replies are ordered
  by `(created_at, id)` instead of an unspecified order.

**Test case.** `api/tests/unit_tests/repositories/test_saved_message_repository.py` ›
`test_list_paginates_messages_with_tied_created_at`;
`api/tests/unit_tests/libs/test_pagination.py` ›
`test_count_strips_order_by_from_the_wrapped_statement`,
`test_count_preserves_caller_limit_and_offset`.

### DIFY-DATA-09 — The number of statements does not grow with the number of rows

**Rule.** Rendering or processing a list MUST load related rows with a bounded number of
statements (join, `IN` batch, bulk insert), not one per item; a check that gives the same answer
for a whole group is evaluated once per group. Where a statement count is part of a security or
performance contract, a test asserts it.

**Why.** A page of fifty parents issues hundreds of queries; the endpoint is fast in development
and times out for the customers with real data.

**Evidence.**

- `a709c29669e` perf(api): batch segment list child chunks and attachments (#45050).
- `26b4798e880` perf(dataset): fix N+1 database insert bottleneck in Notion sync (#39899).
- `afc63faa9d8` perf: check a credential's policy once per provider configuration (#46441).
- `56b627899eb` — "a tool call re-checks authorisation in two statements instead of seven".
- `docs/BACKEND_DATABASE_SCHEMA.md` › "Do not query other tables inside `@property`".

**Test case.** `api/tests/unit_tests/repositories/knowledge/test_segment_repository.py` ›
`test_list_segments_query_count_is_bounded_for_hierarchical_documents`;
`api/tests/unit_tests/repositories/knowledge/test_dataset_read_repository.py` ›
`test_document_page_load_is_bounded_and_serialization_performs_no_queries`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_a_tool_call_costs_three_statements_and_two_permission_lookups`.

### DIFY-DATA-10 — SQL and migrations run on every supported database

**Rule.** Statements, model columns and migrations MUST work on PostgreSQL and MySQL. Dialect-only
constructs (`NULLS LAST`, `JSONB`, casts in defaults, comparing JSON columns as text) are not
used directly: models use the wrappers in `api/models/types.py`, migrations branch on
`conn.dialect.name`, and a statement whose SQL differs per dialect has a test that compiles it
for each. The same applies to Redis commands: use only what the minimum supported server version
provides.

**Why.** The feature works on the developers' PostgreSQL and fails with a syntax error, or
silently compares wrongly, for every self-hosted MySQL deployment.

**Evidence.**

- `docs/BACKEND_DATABASE_SCHEMA.md` › "Avoid PostgreSQL-only dialect usage in models", "Guard
  migration incompatibilities with dialect checks and shared types".
- `f43d1ae77e5` fix(api): sort installed apps without NULLS LAST for MySQL (#44029).
- `ca7065e69b6` fix(api): compare datasource credentials as JSON on MySQL (#44039).
- `aa35579b666` fix(agent): use Redis 6.0-compatible event replay (#44420).

**Test case.** `.github/workflows/db-migration-test.yml` (migrations on PostgreSQL and MySQL);
`.github/workflows/mysql-transaction-tests.yml`;
`api/tests/unit_tests/repositories/test_installed_app_repository.py` ›
`test_candidates_order_compiles_without_nulls_last_for_every_dialect`;
`api/tests/unit_tests/repositories/data_source/test_credential_repository.py` ›
`test_update_if_unchanged_compiles_json_comparison_for_dialect`.

### DIFY-DATA-11 — A sweep over mixed rows selects its targets by an exact type match

**Rule.** Code that walks all rows of a table or log to apply one operation (revoke, migrate,
clean up) MUST select the rows it acts on by an exact, fully qualified match on their kind, and
MUST skip — not fail on — rows of other kinds that share the table (bookkeeping anchors, batch or
namespace-level records). It MUST still raise for a row of the targeted kind whose state is
inconsistent. A change that introduces a new kind of row into a swept table updates the sweeps in
the same change.

**Why.** A sweep that assumes every row has the shape of the first kind raises on the first
bookkeeping row, and an everyday action that triggers the sweep fails for reasons unrelated to
what the user did. It happened twice in the same table.

**Evidence.**

- `d71c36086bc` fix: allow workspace membership changes after KnowledgeFS initialization (#45564)
  — removing a member failed because an audit-only anchor row was treated as a resource with a
  missing revision.
- `ca966eed648` fix(knowledge-fs): allow owner transfer after batch summaries (#46091) — the
  sweep required every audit grant to be a per-resource grant; a namespace-scoped grant is not.

**Test case.** `api/tests/unit_tests/services/knowledge_fs/test_membership_changes.py` ›
`test_remove_member_with_only_greenfield_audit_anchor`,
`test_deleted_real_space_missing_revision_still_blocks_membership_change`;
`api/tests/unit_tests/repositories/workspace/test_workspace_repository.py` ›
`test_owner_transfer_commits_with_expired_batch_summary_audit_and_revokes_space_grants`.

### DIFY-DATA-12 — A background task is idempotent, re-reads state, and is registered with the worker

**Rule.** A Celery task that can be retried or redelivered MUST produce the same result when run
twice and log the identifiers it affected. It carries ids, not objects, and re-reads the current
state when it starts and before it writes: if its target was deleted or superseded meanwhile, it
discards its own output instead of writing it. Admission of work that must not run twice uses an
idempotency key checked atomically. A task module that is only imported lazily at its dispatch
site MUST be listed in the worker's imports (`api/extensions/ext_celery.py`). Fan-out is bounded
and deduplicated, and fire-and-forget dispatch does not allocate result state it never reads.

**Why.** A task that trusts the state it was enqueued with writes index entries for a document
that no longer exists; a task the worker never imported is rejected as unregistered and the work
silently does not happen; an unbounded fan-out or leaked result connection exhausts the broker.

**Evidence.**

- `api/AGENTS.md` › "Celery tasks that may be retried or redelivered must keep side effects
  idempotent and log affected resource identifiers."
- `06b8640c4ae` fix(api): discard index entries of documents deleted during indexing (#44364).
- `c96e4e80360` fix(api): register dataset tasks dispatched through lazy imports in the worker
  (#47585); `43dd5d371c1` fix(api): register trigger executor tasks at Celery startup (#46592).
- `943099db290` fix(agent): enforce idempotency keys during run admission (#44318);
  `2626b79e9ef` fix(api): avoid duplicate streaming app concurrency admission (#45038).
- `68a96c3cc90` fix(plugin): bound and deduplicate automatic upgrade checks (#46500);
  `903ca7478ec` fix(api): stop leaking Redis result connections from fire-and-forget groups
  (#44551).

**Test case.** `api/tests/unit_tests/extensions/test_ext_celery.py` ›
`test_celery_init_registers_dataset_tasks_dispatched_through_lazy_imports`;
`api/tests/unit_tests/services/knowledge/indexing/adapters/test_execution.py` ›
`test_discard_removes_keywords_written_for_a_deleted_document`;
`api/tests/unit_tests/services/test_app_generate_service.py` ›
`test_single_slot_is_held_until_stream_ends`. Gap: no check that every module under `api/tasks`
is reachable from the worker's import list.

### DIFY-DATA-13 — Every queued command reaches a terminal state

**Rule.** A record that tracks asynchronous work (trigger log, run, outbox command) MUST leave
its pending state on every path: when dispatch itself raises, the record is marked failed with
the reason and the error is re-raised; when the command's target no longer exists, the command is
acknowledged — but only on proof (the local record shows the completed deletion, or the remote
side answered a typed "already gone" code). A generic conflict or an unknown error is never
treated as "done" and stays for normal retry.

**Why.** Records stuck in "pending" make dashboards and retries lie; commands retried forever
against a deleted target fill the queue and the logs and block whatever waits behind them.

**Evidence.**

- `d8ec14027ed` fix(api): mark async workflow trigger log FAILED when dispatch raises (#42148)
  (#43009).
- `a30dd002ee8` fix(agent): finalize run as failed when run_started cannot be appended (#43959).
- `b33e8f0ddb1` fix: improve error handling for workflow execution (#37919) — a broken pipe
  while publishing an intermediate event could stop consumption before a successful run saved
  its answer and metadata (#41712).
- `ccbc3786845` fix(knowledge-fs): settle revokes after deleted Spaces (#45692) — revokes queued
  before a delete were retried without end; they are now settled on local proof or on the typed
  remote code only.

**Test case.** `api/tests/unit_tests/services/test_async_workflow_service.py` ›
`test_serialization_failure_records_failed_log_and_refunds_quota`;
`api/tests/unit_tests/tasks/app_generate/test_workflow_execute_task.py` ›
`test_chatflow_saves_message_after_stream_publish_broken_pipe`;
`api/tests/unit_tests/services/knowledge_fs/test_lifecycle_saga.py` ›
`test_revoke_is_acknowledged_after_matching_space_deletion_without_remote_call`,
`test_only_typed_remote_deletion_settles_revoke_while_local_delete_is_pending`.

### DIFY-DATA-14 — Process-wide objects carry no per-request or per-tenant state

**Rule.** An object shared by all requests of a process (a pooled HTTP client, a module-level
template or default, a cached configuration) MUST NOT be mutated with data of one request or
tenant. Copy it deeply before filling it in; keep cookies, credentials and timeouts scoped to one
send.

**Why.** A shallow copy of a shared template writes one workspace's defaults into the template
every later workspace starts from; a shared client's cookie jar replays one tenant's session
cookie on another tenant's request.

**Evidence.**

- `2d5c83d2b6f` fix(api): keep tenant model defaults out of the shared app template (#45290) —
  `.copy()` replaced by `deepcopy`.
- `afc63e57b86` fix(api): keep SSRF client cookies within one request (#44672) — "The pooled SSRF
  clients are shared by every tenant in the process".
- `0ac99ea9f2c` perf(api): reuse one HTTP client per enterprise request class (#46246) — pooling
  introduced together with a test that cookies and timeouts are not shared.

**Test case.** `api/tests/unit_tests/services/test_app_service.py` ›
`test_create_app_does_not_rewrite_the_shared_template`;
`api/tests/unit_tests/core/helper/test_ssrf_proxy.py` ›
`test_response_cookies_are_not_sent_on_later_requests`;
`api/tests/unit_tests/services/enterprise/test_base.py` ›
`test_reuses_client_without_sharing_cookies_or_timeouts`.
