# Backend structure

Scope: how the Python code of the feature is organised and how it behaves under concurrency —
`api/controllers/console/knowledge_fs/`, `api/controllers/inner_api/knowledge_fs/`,
`api/controllers/mcp/knowledge_agent.py`, `api/services/knowledge_fs/`,
`api/services/knowledge_agent/`, `api/repositories/knowledge_agent_grant_repository.py` and the
repository style guards in `scripts/check_no_new_*.py` as they apply to this code.

Read with the repository-wide guides (`docs/BACKEND_ARCHITECTURE.md`, `api/AGENTS.md`); the rules
here are the ones this feature has already paid for.

## Rules

### DKB-API-01 — Workspace-wide authorization sweeps act on authorizable Spaces only

**Rule.** Code that walks all control spaces or capability audit records of a workspace to change
authorization (member removal, role change, owner transfer, revocation commands) MUST skip rows
that are bookkeeping rather than an authorizable Space — the greenfield activation anchor
(`greenfield_activation_identity`), namespace-scoped batch grants — by an exact, fully qualified
match, and MUST still raise for a real Space whose state is inconsistent. A new kind of
bookkeeping row is added to the sweep's exclusions in the change that introduces it.

**Why.** An ordinary workspace action unrelated to knowledge bases failed: members could not be
removed, and ownership could not be transferred, once KnowledgeFS had been initialised or a batch
summary had been requested. Broken twice.

**Evidence.**
- `d71c36086bc` fix: allow workspace membership changes after KnowledgeFS initialization (#45564)
  — `_lock_workspace_authorization` treated the audit-only anchor (state DELETED, no knowledge
  space) as a Space with a missing revision and raised.
- `ca966eed648` fix(knowledge-fs): allow owner transfer after batch summaries (#46091) — the
  revocation producer required every audit grant to be a UUID grant on the Space; the
  `batchKnowledgeSpaceProductSummaries` namespace grant is not.
- `services/knowledge_fs/membership_changes.py`, `revocation_commands.py`, `greenfield_anchor.py`.

**Test case.** `api/tests/unit_tests/services/knowledge_fs/test_membership_changes.py` ›
`test_remove_member_with_only_greenfield_audit_anchor`,
`test_deleted_real_space_missing_revision_still_blocks_membership_change`,
`test_inconsistent_greenfield_anchor_missing_revision_still_blocks_membership_change`;
`api/tests/unit_tests/repositories/workspace/test_workspace_repository.py` ›
`test_owner_transfer_commits_with_expired_batch_summary_audit_and_revokes_space_grants`.

### DKB-API-02 — Settle an outbox command whose target is gone, on proof, instead of retrying it forever

**Rule.** A lifecycle command (for example REVOKE) for a Space that has been deleted MUST be
acknowledged only on proof: the local Space is DELETED with a succeeded DELETE outbox of the same
operation, or the Space is DELETING and KnowledgeFS answered the typed conflict code
(`CAPABILITY_SPACE_DELETED`). The check runs before the remote call and again when the call
fails. Any other failure leaves the command for normal retry; a generic 409 is never treated as
"done".

**Why.** Revokes queued just before a delete were retried without end against a Space that no
longer existed, filling the outbox and the logs, and blocking whatever waited on them.

**Evidence.**
- `ccbc3786845` fix(knowledge-fs): settle revokes after deleted Spaces (#45692) —
  `lifecycle_saga.py` › `_settle_revoke_after_deletion`; `lifecycle_remote_http.py` ›
  `terminal_conflict_code`.

**Test case.** `api/tests/unit_tests/services/knowledge_fs/test_lifecycle_saga.py` ›
`test_revoke_is_acknowledged_after_matching_space_deletion_without_remote_call`,
`test_only_typed_remote_deletion_settles_revoke_while_local_delete_is_pending`;
`test_lifecycle_remote_http.py` ›
`test_revoke_distinguishes_completed_space_deletion_from_other_conflicts`.

### DKB-API-03 — Serialise first-time initialisation and tell the loser to retry

**Rule.** Creating shared backend state on first write (a vector collection and its index) MUST
run under a lock scoped to that resource, taken without blocking; a contender gets an explicit
"pending" error that the controller turns into `503` with `Retry-After`, never a 500. After
taking the lock the state is read again. The lock covers schema work only and is released before
normal data I/O; an existing resource is accepted only after its schema is verified, and is never
recreated or cleared.

**Why.** Two first writers raced on TiDB DDL: one got a 409/500 before the winner's schema was
visible, and the documents of that batch failed to index on a brand-new knowledge base.

**Evidence.**
- `c0fa7b26c46` fix(knowledge-fs): serialize TiDB vector initialization (#44845) —
  `vector_store.py` › `_prepare_qdrant_collection`, `VectorCollectionPendingError`;
  `controllers/inner_api/knowledge_fs/vectors.py` maps it to
  `ServiceUnavailable(..., retry_after=5)`.

**Test case.** `api/tests/unit_tests/services/knowledge_fs/test_vector_store.py` ›
`test_tidb_first_writer_rechecks_schema_after_acquiring_initialization_lock`,
`test_tidb_busy_initialization_does_not_race_schema_or_write_points`,
`test_tidb_ready_collection_does_not_serialize_vector_writes`,
`test_tidb_initialization_lock_covers_schema_but_releases_before_point_io`;
`api/tests/unit_tests/controllers/inner_api/knowledge_fs/test_vectors.py` ›
`test_http_pending_response_preserves_retry_after_header`.

### DKB-API-04 — Map failures to HTTP in one place and declare every outcome

**Rule.** A Console handler of this feature MUST be wrapped by `_knowledge_fs_errors` and MUST
declare its possible errors with `@error_responses(*_SPACE_CALL_ERRORS, …)` plus the outcomes its
upstream operation documents (404, 409, 413, 422, 429). Handlers contain no `try/except` of their
own for service errors; a new service error gets a branch in the decorator and a class in
`controllers/console/knowledge_fs/error.py`. Agent-access errors (`KnowledgeAgentAccessError`)
keep their code, status and details; OAuth endpoints answer in the RFC 6749 error shape.

**Why.** Per-handler mapping drifts: the same upstream rejection became a 400 on one route and a
500 on another, and the web could not rely on `code` to explain a failure (DKB-WEB-06).

**Evidence.**
- `03fe4879a43` fix(knowledge-fs): preserve model settings failure details (#44971) — the fix was
  made once, in `_KnowledgeFSFailureHTTPError`, and every route gained `details`.
- `33fe3ac7ac3` — the Tidy and agent-access controllers received behaviour-level tests of the
  mapping for every route.
- `controllers/console/knowledge_fs/resources.py` › `_knowledge_fs_errors`, `_SPACE_CALL_ERRORS`.

**Test case.** `api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_every_endpoint_maps_knowledge_service_failures_to_the_console_error_contract`;
`test_agent_access.py` › `test_access_errors_keep_their_code_status_and_details`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_token_errors_use_the_oauth_error_shape`;
`uv run --project api --dev python api/dev/lint_response_contracts.py --fail-on-mismatch`.

### DKB-API-05 — Imports point downward: controllers → services → repositories → models

**Rule.** A repository module MUST depend on models (and ports it implements) only; it MUST NOT
import a service to reuse a helper. Persistence that several services and repositories share
(ending a connection) lives in a repository module that depends on models only. Controllers do
not import SQLAlchemy models or run queries: they call a service and may only `commit()`/`flush()`
a session to mark the transaction border.

**Why.** `oauth_access_token_repository` imported `services.knowledge_agent.access_service` for
one function, which pulled the whole service (Redis, SSRF proxy, config) into every importer of
the repository and made the two modules impossible to test or split independently.

**Evidence.**
- `aeb882288dd` — "the token repository no longer imports the service";
  `repositories/knowledge_agent_grant_repository.py` docstring: "This module depends on models
  only, so repositories and services can both import it."

**Test case.** `uv run --directory api --dev lint-imports` (CI: "Run Import Linter");
`uv run --project api python scripts/check_no_new_controller_sqlalchemy.py` (CI: "Run No New
Controller SQLAlchemy Guard"). Gap: `api/.importlinter` has no contract that forbids
`repositories` importing `services.knowledge_agent` / `services.knowledge_fs` implementation
modules — add a `forbidden` contract with those source and target packages.

### DKB-API-06 — One service class per responsibility

**Rule.** A service module owns one responsibility and is composed by a thin facade. For agent
access the split is: `clients` (registration, metadata documents), `authorization` (consent, code
exchange, refresh), `authentication` (bearer → principal), `grants` (Console operations),
`tokens` (rows and cache), `policy` (switches and sharing), with `access_service` only wiring
them. New behaviour goes to the module that owns the concept; a module that needs a second
"and" in its docstring is split in the change that adds it.

**Why.** The first `KnowledgeAgentAccessService` was 1 068 lines holding all of the above: the
scope bypass, the replay race and the cache ordering bug sat in code where the security-relevant
steps could not be read in one screen or tested without the rest.

**Evidence.**
- `aeb882288dd` — `access_service.py` reduced by about 1 000 lines into `authentication.py`,
  `authorization.py`, `clients.py`, `contracts.py`, `grants.py`, `policy.py`, `tokens.py`.

**Test case.** Gap: no size or cohesion guard. Until one exists, a review rejects a change that
grows a module in `services/knowledge_agent/` past roughly 350 lines (the largest today is
`authorization.py` at 339, apart from `mcp_server.py`) without splitting it. Known debt outside
that package is listed in the README hazards.

### DKB-API-07 — Service methods work in the caller's transaction; the caller owns commit

**Rule.** A method that changes rows as part of a larger decision MUST take the `Session` and
neither commit nor open its own transaction (`KnowledgeAgentTokenStore.*`,
`KnowledgeFSRevocationCommandProducer` — "No commit occurs"), so the decision and its effects
commit or roll back together. A refusal inside such a transaction is returned, not raised, when
work done before it (a revocation) must still commit. Side effects outside the database (cache
invalidation) are attached to `after_commit` (DKB-SEC-03).

**Why.** A helper that commits on its own splits one decision into two transactions: a failure in
between leaves a grant without its bearer, or a revocation rolled back by the exception that
reported it.

**Evidence.**
- `aeb882288dd` — `tokens.py` docstring: "Every method works inside the caller's session, so
  issuing and revoking stay atomic with whatever decided them"; `authorization.py`: "Refusals are
  returned, not raised, inside the transactions above so revocations commit."
- `ca966eed648` — the revocation producer's docstring states the contract explicitly.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_a_second_redemption_is_refused_and_revokes_the_grant_and_its_tokens`;
`test_workspace_repository.py` ›
`test_owner_transfer_commits_with_expired_batch_summary_audit_and_revokes_space_grants`.

### DKB-API-08 — Look resources up by id; never answer a question by scanning a capped list

**Rule.** To learn something about known ids (the names of a connection's knowledge bases,
whether bases are readable or blocked) the code MUST query by those ids, in batches of the
port's limit. It MUST NOT fetch "the first page" of a workspace-wide list and filter it, and a
check about one resource asks about that one only.

**Why.** A workspace with more knowledge bases than one page hid a connection's own bases from
`list_knowledge_bases`: the agent was told it had access to nothing. The same shape made a tool
call cost seven statements.

**Evidence.**
- `56b627899eb` — "a grant's knowledge bases are resolved by id, not by scanning a capped list";
  `mcp_server.py` › `_tool_list_knowledge_bases` (`control_space_ids=`); `policy.py` ›
  `_READABLE_BATCH`, `knowledge_bases_for(among=…)`.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_oauth_and_mcp.py` ›
`test_list_knowledge_bases_looks_its_bases_up_by_id_so_a_large_workspace_hides_none`,
`test_a_tool_that_reads_one_base_asks_about_that_base_only_and_the_protocol_asks_nothing`.

### DKB-API-09 — Every route of the feature disappears while its switch is off

**Rule.** Console routes answer 404 while Agent Knowledge Base is off for the workspace
(`_knowledge_fs_errors` checks `get_knowledge_fs_features().enabled` first). Agent-connection
routes additionally answer 404 while `KNOWLEDGE_AGENT_ACCESS_ENABLED` is off, including discovery
documents and registration. Availability is exposed to the web once, through workspace features;
components do not probe an endpoint to find out.

**Why.** A route that still answers when the feature is off exposes an unsupported surface on
deployments that never configured it, and the web showed entry points that led to errors.

**Evidence.**
- `f1739f12d76` fix: expose KnowledgeFS availability in workspace features (#45073) — the web had
  a server-side availability lookup of its own (`knowledge-fs-availability/server.ts`); the fix
  adds the flag to the features payload (`services/feature_service.py`) and reads it from there.
- `controllers/mcp/knowledge_agent.py`, `controllers/well_known.py` (switch checks).

**Test case.** `test_tidy.py` › `test_every_endpoint_is_a_404_while_agent_knowledge_base_is_off`;
`test_agent_access.py` › `test_every_route_is_a_404_while_agent_knowledge_base_is_off`;
`controllers/mcp/test_knowledge_agent.py` ›
`test_the_endpoint_disappears_when_the_deployment_switch_is_off`,
`test_registration_is_a_404_while_the_deployment_switch_is_off`.

### DKB-API-10 — Dispatch through explicit tables and narrow types; no getattr

**Rule.** New code MUST NOT use `getattr()` to pick a method by name or to read an attribute that
may be missing. Dispatch uses an explicit mapping (`KnowledgeAgentMcpServer._handlers`); a value
of uncertain type is narrowed with `isinstance` (`isinstance(result, CursorResult) and
result.rowcount == 1`).

**Why.** `getattr(self, f"_tool_{name}")` makes every method with that prefix callable from the
outside and hides a missing handler until a client calls it; `getattr(x, "rowcount", 0)` silently
turns a wrong type into "nothing was revoked".

**Evidence.**
- `33fe3ac7ac3` — "No getattr: MCP tools dispatch through an explicit handler table; the grant
  repository narrows the statement result instead."

**Test case.** `uv run --project api python scripts/check_no_new_getattr.py` (CI: "Run No New
Getattr Guard");
`api/tests/unit_tests/services/knowledge_agent/test_mcp_tool_contract.py` ›
`test_every_advertised_tool_has_a_handler_and_no_handler_is_unadvertised`.

### DKB-API-11 — No cast and no constructor bypass: build real objects through their constructors

**Rule.** New API code and tests MUST NOT call `typing.cast`, and MUST NOT create objects with
`Cls.__new__(Cls)` or by subclassing with a skipped `__init__`. Give the value its real type
(a Protocol for a port, a typed fake that implements it) and construct it normally. A justified
exception carries `# guard-ignore: <rule> -- <reason>` on the line.

**Why.** A cast or a bypassed constructor states a type the object does not have; the type
checker then approves code that fails at runtime, and tests pass against objects that could never
exist in production.

**Evidence.**
- `33fe3ac7ac3` — "Tests use real classes instead of Mock, SimpleNamespace, cast or constructor
  bypasses"; `api/tests/helpers/unit/knowledge_agent.py` gained typed fakes (+212 lines).

**Test case.** `uv run --project api python scripts/check_no_new_cast.py`,
`uv run --project api python scripts/check_no_new_constructor_bypass.py` (CI: "Run No New Cast
Guard", "Run No New Constructor Bypass Guard").

### DKB-API-12 — Every endpoint says what it does

**Rule.** Each Console handler method carries a one-line docstring stating its effect and the
permission or precondition it needs; it becomes the operation description in the generated
OpenAPI and oRPC contract. A controller test enumerates the routes, so adding a route without
covering it fails.

**Why.** The generated contract is what the web and API consumers read; an undocumented operation
gets used by guessing, and a route missing from the table ships without error-mapping or
switch-off coverage (DKB-API-04, DKB-API-09).

**Evidence.**
- `33fe3ac7ac3` — the Tidy controller tests gained a route table with per-route behaviour.
- `56b627899eb` — in `orpc.gen.ts` the action operation's description changed from the generic
  "Validate admitted input, forward scoped operation, and preserve upstream errors" to "Act on
  one finding: dismiss, mark reviewed, disable a document, adopt a side, or undo".

**Test case.** `test_tidy.py` › `test_every_tidy_endpoint_says_what_it_does`,
`test_the_endpoint_table_covers_every_tidy_route`. Gap: `test_agent_access.py` has no equivalent
route-table test for the agent-access Console routes.
