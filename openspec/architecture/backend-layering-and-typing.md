# Backend layering and typing

Scope: how Python code under `api/` is organised and typed — which layer may know which, where
errors become HTTP, how values are modelled, and how availability of a capability is decided.

Read with `docs/BACKEND_ARCHITECTURE.md`, `docs/BACKEND_REPOSITORIES.md` and `api/AGENTS.md`.
Those documents describe the target architecture; the rules below are the parts a reviewer checks
in a diff, each tied to a guard or to a fix that shows what happens without it.

## Rules

### DIFY-ARCH-01 — Imports point toward the application core

**Rule.** A handler (controller) MUST admit the caller, validate input, call one use case and
translate the result; it MUST NOT import persistence models, run queries or decide business
policy (it may `commit()`/`flush()` a session it was given, to mark the transaction border). An
application service MUST NOT import the web framework or transport code. A repository MUST depend
on models and on the ports it implements only; it MUST NOT import a service to reuse a helper —
shared persistence moves into a repository module that both sides import. A new or migrated slice
adds its import-boundary contracts to `api/.importlinter` in the same change, and the legacy
baseline only shrinks.

**Why.** One upward import drags a whole layer (cache clients, HTTP clients, configuration) into
every importer of the lower module; the two can then no longer be tested or split apart, and a
handler that queries tables bypasses the owner scoping and transaction rules the service enforces.

**Evidence.**

- `docs/BACKEND_ARCHITECTURE.md` › Layers, Boundary contracts, Review checks;
  `docs/BACKEND_REPOSITORIES.md` › "Reach persistence only through consumer-owned ports".
- `api/.importlinter` — about 140 contracts, for example `domain-boundary` and "Backend transport
  and application modules depend only toward shared libraries".
- `aeb882288dd` fix(knowledge-fs): close the MCP scope bypass and address review findings — a
  token repository imported a service module for one revocation function; the function moved to
  `api/repositories/knowledge_agent_grant_repository.py`, whose docstring says "This module
  depends on models only, so repositories and services can both import it."
- `5d0c0b66574` refactor(api): inject sessions into RAG pipeline console controllers (#45605) —
  part of the migration away from handlers that reach for the global session.

**Test case.** `uv run --directory api --dev lint-imports` (CI "Run Import Linter");
`uv run --project api python scripts/check_no_new_controller_sqlalchemy.py` (CI "Run No New
Controller SQLAlchemy Guard"). Gap: no generic contract forbids `repositories` importing
`services` implementation modules; today each slice lists its own.

### DIFY-ARCH-02 — Turn failures into protocol errors in one place, and declare every outcome

**Rule.** Services and repositories raise application errors that carry no status code or response
shape. The translation to HTTP (or to another protocol's error shape) happens in the transport
layer, once per controller package — a decorator or error module that every handler of the
package uses — and each handler declares the outcomes it can produce so they appear in the
generated API description. A handler MUST NOT carry its own `try`/`except` that maps a service
error, and input the caller got wrong MUST be answered as a 4xx with the reason, never as a 500
or as "service unavailable".

**Why.** Per-handler mapping drifts: the same refusal becomes a 400 on one route and a 500 on
another, clients cannot rely on the error `code`, and a caller's mistake reported as an outage
invites retries of a request that can never succeed.

**Evidence.**

- `docs/BACKEND_ARCHITECTURE.md` › Business rules ("Raise protocol errors and build responses only
  in the transport layer") and Transport layer step 4.
- `03fe4879a43` fix(knowledge-fs): preserve model settings failure details (#44971) — the fix was
  made once, in the package's error class, and every route gained the documented `details`.
- `5907db83b0d` fix(oauth): serialize and persist provider credential refreshes (#32195) — a new
  "refresh unavailable" outcome got one documented, retryable response in
  `api/controllers/common/errors.py` instead of per-route handling.
- `3cefb1a0efb` fix(api): return 400 for invalid knowledge pipeline run input and cap document
  names (#46029); `8a237c6daf5` fix(api): return 415 for unsupported pipeline upload file types
  (#44012); `f3d7a49927d` fix(api): return protocol errors for unsupported MCP requests (#44197)
  — three cases of a caller's mistake that surfaced as a server error.

**Test case.** `uv run --project api --dev python api/dev/lint_response_contracts.py
--fail-on-mismatch` (CI "Run Response Contract Linter");
`api/tests/unit_tests/controllers/common/test_errors.py` ›
`test_refresh_unavailability_has_one_documented_response`;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_every_endpoint_maps_knowledge_service_failures_to_the_console_error_contract`.

### DIFY-ARCH-03 — One module, one responsibility; split in the change that adds the second

**Rule.** A service module owns one responsibility and is composed by a thin facade or by the
composition root. New behaviour goes to the module that owns the concept. A module whose
docstring needs a second "and" — or a class that authenticates, authorises, stores and caches —
is split by use-case group in the change that adds the new responsibility, not later.

**Why.** Security- and consistency-relevant steps hidden in a thousand-line class cannot be read
on one screen or tested without the rest; that is where the bugs were found.

**Evidence.**

- `docs/BACKEND_ARCHITECTURE.md` › Application services ("Split a large business area into shared
  contracts, ports, one module per use-case group, and adapters instead of one large module").
- `aeb882288dd` — one 1 068-line access service was split into `authentication.py`,
  `authorization.py`, `clients.py`, `contracts.py`, `grants.py`, `policy.py`, `tokens.py` under
  `api/services/knowledge_agent/` after review found a scope bypass, a replay race and a cache
  ordering bug inside it.

**Test case.** Gap: no size or cohesion guard exists for Python modules. Proposed check: a
changed-file guard in the style of `scripts/check_no_new_*.py` that fails when a change grows a
module under `api/services` or `api/controllers` past an agreed line budget without a recorded
reason.

### DIFY-ARCH-04 — Declare a set of string values once, as a StrEnum

**Rule.** A field with two or more allowed string values MUST be typed with a `StrEnum` defined
once and imported wherever the value is used (models, request DTOs, tool argument models). Wire
values stay the plain strings. `Literal["a", "b"]` and repeated bare strings are not allowed; a
single-value `Literal["tag"]` for a tagged union is.

**Why.** With literals repeated per model, a value added in one place is missing in the others,
and generated client schemas inline anonymous unions, so no consumer can key a table on a named
type.

**Evidence.**

- `api/AGENTS.md` › Typing Best Practises.
- `33fe3ac7ac3` fix(knowledge-fs): satisfy the repository style guards and cover the agent-access
  backend — "Multi-value string Literals become StrEnums (same wire values); console schemas now
  refer to named enums."

**Test case.** `uv run --project api python scripts/check_no_new_multi_string_literal.py`
(CI "Run No New Multi String Literal Guard").

### DIFY-ARCH-05 — Do not defeat the type checker: no getattr dispatch, no cast, no constructor bypass

**Rule.** New API code and tests MUST NOT (a) use `getattr()` to pick a method by name or to read
an attribute that may be missing — dispatch through an explicit mapping and narrow with
`isinstance`; (b) call `typing.cast` — give the value its real type (a Protocol for a port, a
typed fake that implements it); (c) create objects with `Cls.__new__(Cls)` or a subclass that
skips `__init__`. A justified exception carries `# guard-ignore: <rule> -- <reason>` on the line.

**Why.** `getattr(self, f"_tool_{name}")` makes every method with that prefix callable from
outside and hides a missing handler until a client calls it; `getattr(x, "rowcount", 0)` turns a
wrong type into "nothing happened"; a cast or bypassed constructor states a type the object does
not have, so the checker approves code that fails at runtime.

**Evidence.**

- `33fe3ac7ac3` — "No getattr: MCP tools dispatch through an explicit handler table; the grant
  repository narrows the statement result instead"; "Tests use real classes instead of Mock,
  SimpleNamespace, cast or constructor bypasses".
- `a8c51cd13d0` refactor(web): let contract types flow through web/service instead of casts
  (#47120) — the same principle on the TypeScript side.
- `scripts/ast_grep_guard.py` (shared baseline and the `guard-ignore` syntax).

**Test case.** `scripts/check_no_new_getattr.py`, `scripts/check_no_new_cast.py`,
`scripts/check_no_new_constructor_bypass.py` (each `uv run --project api python <script>`; CI
"Run No New Getattr Guard", "Run No New Cast Guard", "Run No New Constructor Bypass Guard").

### DIFY-ARCH-06 — Absence is `None` and is tested with `is None`; zero and empty are values

**Rule.** A default MUST be applied with an explicit `is None` test (or a missing-key test), never
with `value or default` or `if value:` when `0`, `False`, `""` or `[]` is a legal value. Each
optional field documents what its absence means. When an editor or client encodes "unset" as an
empty value, that encoding is normalised once at the boundary, not re-interpreted at each use.

**Why.** `top_k or 4` silently turns a deliberate `0` into `4`: the stored setting and the
executed behaviour disagree and nothing reports it.

**Evidence.**

- `api/AGENTS.md` › Typing ("Treat nullable types (`T | None`) strictly as union types; document
  the semantic meaning for each branch"; "verify that every added default … avoids masking unsafe
  runtime states").
- `7904c8acb28` fix(api): honor explicit zero top_k in dataset retrieval paths (#42980) —
  `retrieval_model.get("top_k") or 4` replaced by an `is not None` test in three paths.
- `a9e2ca460c9` fix(api): treat a tool input in variable mode without a variable as unset (#47528)
  — the editor's `""`/`[]` encoding of "unset" is dropped in one normaliser.
- `af33e86076c` fix(agent): treat null variable value as unset strategy param (#45904);
  `dbde018550b` fix(api): default missing retriever_resources to empty list (#43036).

**Test case.** Gap: no lint rule. Proposed check: an ast-grep guard for `$X.get($K) or <literal>`
and `<attr> or <number>` in added lines of `api/`, with `guard-ignore` for the cases where falsy
really means absent.

### DIFY-ARCH-07 — Validate everything that crosses a boundary with a strict model

**Rule.** Request bodies and query parameters MUST be Pydantic models (no `reqparse`) that refuse
unknown fields (`extra="forbid"`) and repeat the constraints of the query they build (lengths,
patterns, ranges); malformed input is answered 400 before any downstream call and MUST NOT fall
back to a default. Data read back from a cache or from a serialised column is external too: it is
validated on read, an invalid cache entry is a miss, and a trusted internal reference is rebuilt
from validated database state after a payload or async boundary. Settings read from the
environment are external as well: a check that relates several of them MUST run on the parsed
fields (an `after` model validator), never on the raw input.

**Why.** A typo in a query parameter is silently ignored and returns an unfiltered list; a
malformed cursor travels downstream and comes back as an outage; a cache entry written by an older
version crashes the request that reads it. A check on raw settings compares strings: a valid
configuration is refused at startup and an invalid one is accepted.

**Evidence.**

- `api/AGENTS.md` › "Validate external values at boundaries with Pydantic v2 models or
  `TypeAdapter`"; "Reconstruct trusted internal references from validated database state after
  payload or async boundaries". `api/.ruff.toml` bans `flask_restx.reqparse` ("Use Pydantic
  payload/query models instead of reqparse").
- `0fe1b06d1ea` fix: reject malformed pagination params with 400 instead of silent fallback
  (#36855) — `use_defaults_for_malformed_ints=True` removed.
- `232a24d7336` fix(api): validate credential and tool parameter cache entries (#46361);
  `a92a64aa4a4` fix(workflow): validate persisted environment variable mappings (#46427).
- `56b627899eb` fix(knowledge-fs): address low-severity review findings — "arguments carry the
  downstream constraints, so a bad cursor is an invalid argument rather than an outage"; list
  query models forbid unknown parameters.
- `214cdfd6fae` fix: reject empty user_input_form items instead of raising IndexError (#37671).
- `569c593240f` feat: Add InterSystems IRIS vector database support (#29480) — a `before` model
  validator compared the pool bounds as raw strings, so `3`/`10` was refused, `10`/`3` was
  accepted and a single bound raised `TypeError` (#48545). The check now runs on parsed fields.

**Test case.** `api/tests/unit_tests/core/helper/test_provider_cache.py` ›
`test_get_treats_invalid_entries_as_cache_misses`;
`api/tests/unit_tests/core/workflow/test_environment_variables.py` ›
`test_load_environment_variables_rejects_invalid_mapping_shapes`;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_unknown_parameters_and_malformed_cursors_are_a_400_and_nothing_is_forwarded`;
`api/tests/unit_tests/configs/middleware/vdb/test_iris_config.py` ›
`test_connection_pool_bounds_read_from_environment`; ruff TID251 in `make lint`.

### DIFY-ARCH-08 — Time is UTC, converted through the shared helpers

**Rule.** Code MUST obtain the current time and convert datetimes through `libs.datetime_utils`
(`naive_utc_now`, `ensure_naive_utc`, `to_utc_timestamp`) and use `zoneinfo` for zones. Calling
`.timestamp()` on a naive datetime, reading the process-local clock, or using `pytz` is not
allowed. A schedule computed in a user's zone is tested across a daylight-saving transition.

**Why.** `.timestamp()` on a naive UTC value is interpreted in the server's local zone: stored
timestamps shift by the server's offset, differ between deployments, and a schedule skips or
repeats a run when clocks change.

**Evidence.**

- `031a3ee8a01` fix(api): store retry attempt timestamps as UTC in the persistence layer (#45461);
  `741699a03de` fix(api): read the MCP provider updated_at as UTC in the console response
  (#45465); `bd0367cdfec` fix(api): read the START node sys.timestamp from the UTC clock (#44847)
  — three sites of `int(dt.timestamp())` replaced by `to_utc_timestamp(dt)`.
- `54ffbc7f0f6` fix(logstore): normalize workflow timestamps to naive UTC (#40947).
- `a2427050e18` fix(api): survive DST transitions when computing the next cron run (#43357);
  `2f11967e8e4` fix(api): correct DST spring-forward handling in parse_time_range (#39231).
- `api/.ruff.toml` bans `pytz`; web: lint rule `dify/no-module-scope-clock`
  (`packages/tooling/lint.config.ts`).

**Test case.** `api/tests/unit_tests/services/test_workflow_persistence.py` ›
`test_retry_history_records_unix_timestamps`. Gap: no guard rejects `.timestamp()` on a value from
`naive_utc_now()`; proposed: an ast-grep rule for `int($X.timestamp())` in added `api/` lines.

### DIFY-ARCH-09 — Decide availability in one named capability; a switched-off surface answers 404

**Rule.** Whether a capability exists for a deployment or workspace MUST be decided in the feature
policy modules (`api/services/feature_service.py`, `api/services/system_feature_service.py`) as a
named capability; other code asks for that capability and MUST NOT import `DeploymentEdition` or
compare editions. Every route of a switched-off capability — discovery and registration endpoints
included — answers 404. The web learns availability from the features payload it already loads; a
component MUST NOT probe an endpoint, or keep its own lookup, to find out.

**Why.** Edition checks scattered through the code disagree with each other when a plan changes;
a route that still answers while its feature is off exposes an unsupported surface; a UI that
probes shows entry points that lead to errors.

**Evidence.**

- `api/AGENTS.md` › deployment edition guard; `scripts/check_no_new_deployment_edition.py`.
- `f1739f12d76` fix: expose KnowledgeFS availability in workspace features (#45073) — the web had
  a server-side availability lookup of its own; the flag moved into the features payload.
- `9c82884ddbe` refactor(web): read Evaluation availability from /features directly (#46824).
- `7422bcd78b9` fix(web): hide evaluation workflow actions on Sandbox (#46825).

**Test case.** CI "Run No New Deployment Edition Guard";
`api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_every_endpoint_is_a_404_while_agent_knowledge_base_is_off`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_the_endpoint_disappears_when_the_deployment_switch_is_off`.

### DIFY-ARCH-10 — Persistence models describe tables; sessions are passed in, never reached for

**Rule.** A new SQLAlchemy model inherits `models.base.TypeBase`. A model holds no session
access, query, cache or application behaviour — in particular no `@property` that queries another
table. Code below the transport layer receives its session (or session maker) from its caller or
the composition root; new code MUST NOT use the global `db.session`, and tenant or account are
passed as arguments, never read from framework globals.

**Why.** A query hidden in a property runs once per row of every list that touches it, and an
implicit session ties a model to whatever request happens to be active: the same call works in a
handler and fails, or silently holds a second connection, in a task.

**Evidence.**

- `docs/BACKEND_DATABASE_SCHEMA.md` › "Do not query other tables inside `@property`";
  `docs/BACKEND_ARCHITECTURE.md` › Business rules ("Below the transport layer, never read the
  tenant or account from framework globals").
- `fc53a9fed35` refactor(models): remove implicit sessions from workflow_run and credential
  accessors (#45168); `4e1c01bd2ba` refactor(models): pass session into WorkflowDraftVariable
  value decoding (#43112).
- `580416dd10c`, `eb2be7ff816`, `5507d4630bb` — "drop global db.session from …" (image
  extraction, RBAC init task, workflow run trace assembly); `c2df40d9dc5` refactor(api): inject
  the session maker into ProviderManager (#46913).
- `f8c08df4c48` fix(api): inject sessions into node output inspector and fix its live updates
  (#45613) — the implicit session was the cause of a user-visible bug.

**Test case.** `uv run --project api python scripts/check_no_new_base_model.py` (CI "Run No New
Base Model Guard"). Gap: nothing rejects a new `db.session` use outside controllers; proposed: an
ast-grep guard with the existing baseline mechanism.
