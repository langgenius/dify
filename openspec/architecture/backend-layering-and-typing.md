# Backend layering and typing

Scope: how Python code under `api/` is organised and typed, where business rules live, where
errors become HTTP and how stored values evolve. Time and capability rules also apply to the
web clients that display those values.

Read with `docs/BACKEND_ARCHITECTURE.md`, `docs/BACKEND_REPOSITORIES.md` and `api/AGENTS.md`.
Those documents describe the target architecture; the rules below are the parts a reviewer checks
in a diff, each tied to a guard or to a fix that shows what happens without it.

## Rules

### DIFY-ARCH-01 — Imports point toward the application core

**Rule.** A handler (controller) MUST admit the caller, validate input, call one use case and
translate the result. It MUST NOT import persistence models, decide business policy, query
persistence or manage a transaction. An application service declares the ports it consumes and
MUST NOT import framework, transport, configuration, ORM, queue or concrete adapter code.
This includes `TYPE_CHECKING` imports. Translate request models into values or a contract
owned by the use case. A type-only import can still tie a service to a controller's schema.
Keep static projections of saved configuration independent of runtime registries
and network calls. Share pure identifier normalisation. Resolve installed capabilities
and local provider precedence in the code that needs runtime information.
Only the composition root chooses adapters, reads configuration and passes dependencies into
the service. Debug and single-step execution MUST use the same factory for shared
limits and policies as a full run. Pass intentional mode differences explicitly.
Use the same configuration for editor defaults. An editor can save a default as
an explicit value, overriding the runtime fallback.
Initialise extensions in dependency order. Check that each new application's services
bind to that application's resources, including when another application was built first.
Bind required dependencies before dispatching to registered hooks. If initialisation fails,
remove the incomplete registration or discard the partially assembled dispatcher.
Keep application persistence out of generic graph nodes. If a stored value must
represent a particular update, carry the value in the event. Resolving a selector
again can read a later value from shared runtime state.
Background jobs and interactive handlers performing the same operation MUST enter
through the use case that owns its prerequisites. A job may select the work, but
calling just the final adapter method can skip preparation or policy checks.
Keep each persistence port limited to the operations its consumer needs.
A query adapter need not implement the execution writer. Exercise a configured
adapter through its factory and check the result of each required operation.
An inherited `Protocol` stub can be callable and silently do nothing.
A repository may import the contracts it implements, the domain types it maps
and persistence dependencies. It MUST NOT import application orchestration or duplicate an
existing repository's query path. Each new or migrated slice adds import checks for both the
handler and the application service in the same change. The legacy baseline only shrinks.

**Why.** One upward import drags a whole layer (cache clients, HTTP clients, configuration) into
every importer of the lower module; the two can then no longer be tested or split apart, and a
handler that queries tables bypasses the owner scoping and transaction rules the service enforces.

**Evidence.**

- `docs/BACKEND_ARCHITECTURE.md` › Layers, Boundary contracts, Review checks;
  `docs/BACKEND_REPOSITORIES.md` › "Reach persistence only through consumer-owned ports".
- `api/.importlinter` › `domain-boundary`, `backend-layers` and `knowledge-repository-boundary`.
- `aeb882288dd` fix(knowledge-fs): close the MCP scope bypass and address review findings — a
  token repository imported a service module for one revocation function. The function moved
  into a shared repository (now `api/repositories/oauth_grant_repository.py`) with no service
  dependency.
- `b9f1d65d4fb` refactor: example of refine dict / Mapping (#31498) — the loop service
  and two generators typed their arguments with a controller's `LoopNodeRunPayload`.
  Those three dependencies remain exceptions in `api/.importlinter`.
- `6eb155ae69e` feat(api/repo): Allow to config repository implementation (#21458)
  made the API run query port inherit `get` and `save` from the execution port.
  The factory rejected the default query adapter. `14f79ee6522` fix: create api
  workflow run repository error (#22422) inherited the stubs, passing the check.
  The API node and run ports dropped the execution interfaces in #40277 and #41336.
- `505d4cce78d` Revert "sort extensions for review," (#19496) restored extension
  order. Today `api/app_factory.py` initialises the database, session factory and
  application services in that order. Sorting those three by name can bind a
  repository to the previous application's session factory.
- `9e8117efe4a` fix(api): restore end-user auth import boundaries (#46557) on
  the end-user authentication branch separated static credential requirements
  from provider lookup. Main retained the split in #47362. Both projections use
  `api/domain/plugins/provider_id.py` without rewriting stored aliases.
- `d6e9c3310f1` feat: Add conversation variable persistence layer (#30531) moved
  storage out of both assigner versions. The layer still reread the pool on node
  success. Since #33580 it persists the variable carried by the update event.
- `6f8bd58e19d` feat(graph-engine): make layer runtime state non-null and bound early
  (#30552) moved initialisation into registration. Graphon 0.9 appends a layer before
  binding it. If the caller catches a binding failure and runs that engine anyway, the
  unbound layer still receives events.
- `837237aa6d0` fix: use node factory for single-step workflow nodes (#30859) —
  direct construction skipped the configured Code node limits. Both entry points
  now use `DifyNodeFactory`.
- `0964fc142e2` refactor(workflow): inject http request node config through factories
  and defaults (#32365) passed configured timeouts to both node construction and
  workflow defaults. The snippet defaults added later call the node without them.
- `b6aa5a7d69e` fix: download and upload package before invoking upgrade in auto-upgrade
  task (#35599) — calling the daemon directly worked only if the package was already
  present. Automatic upgrades now use the same marketplace service as manual upgrades.
  It stages absent packages and checks installation scope even for cached packages.
- `5d0c0b66574` refactor(api): inject sessions into RAG pipeline console controllers (#45605) —
  an intermediate step away from the global session. The target in
  `docs/BACKEND_ARCHITECTURE.md` › Adapters puts transaction ownership in the repository.
- `a67cd87eb02` refactor(api): establish dataset application boundaries (#41729) — the composition
  root wires repositories into use cases and separate import contracts guard the application,
  transport and persistence boundaries.

**Test case.** `uv run --directory api --dev lint-imports` (CI "Run Import Linter"),
`api/tests/unit_tests/extensions/test_ext_application_services.py` ›
`test_build_application_services_wires_website_crawl`,
`test_init_app_registers_services_for_the_current_app` (substitutes the session factory).
Gap: initialise twice with distinct engines and the real session factories. Check
the repository's actual engine in both applications.
`api/tests/unit_tests/repositories/test_workflow_repository_factory.py` ›
`test_custom_node_repository_keeps_original_constructor_contract` checks construction.
Gap: use the configured API factory to read a stored run with matching and mismatched
owner ids. For a configured writer, verify persistence or delivery to its queue.
`api/tests/unit_tests/services/workflow/test_tool_credentials.py` ›
`test_static_requirements_normalize_aliases_without_rewriting_graph`,
`api/tests/unit_tests/services/workflow/test_tool_credential_validation.py` ›
`test_local_provider_names_are_not_plugin_aliases_in_builtin_mode`.
`api/tests/unit_tests/services/test_workflow_run_index.py` ›
`test_engine_indices_are_available_before_delivery_and_match_persistence`.
Gap: fail a layer's `initialize` during assembly and verify that no event reaches it.
`api/tests/unit_tests/core/app/layers/test_conversation_variable_persist_layer.py` ›
`test_persists_conversation_variables_from_variable_update_event`.
Gap: advance the pool after creating an event. Deliver the event and reload the
stored value from a fresh session before delivering the next update.
`api/tests/unit_tests/tasks/test_process_tenant_plugin_autoupgrade_check_task.py` ›
`test_upgrade_routes_through_plugin_service`,
`api/tests/unit_tests/services/errors/test_plugin.py` › `test_downloads_when_not_installed`,
`test_rejects_cached_pkg_outside_scope`,
`api/tests/unit_tests/core/workflow/test_workflow_entry.py` › `test_single_step_run_injects_code_limits`.
`api/tests/unit_tests/services/test_snippet_service.py` ›
`test_get_default_block_configs_skips_empty_defaults` substitutes the node registry.
Gap: configure HTTP timeouts of 13/34/55 seconds. Compare omitted timeouts with
defaults copied from the workflow and snippet lists through `DifyNodeFactory`.
Copying the snippet defaults currently yields 10/600/600.
`uv run --project api python scripts/check_no_new_controller_sqlalchemy.py` (CI "Run No New
Controller SQLAlchemy Guard"). Gap: no generic contract forbids `repositories` importing
`services` implementation modules; today each slice lists its own.
`api/tests/unit_tests/core/app/apps/workflow/test_app_generator.py` ›
`test_single_loop_generate_includes_trace_session_id_in_extras` passes a test object.
Gap: exercise the controller model too. It drops the test object's `trace_session_id`.
Verify which fields the use case can receive from this entry point.

### DIFY-ARCH-02 — Turn failures into protocol errors in one place, and declare every outcome

**Rule.** Services and repositories raise application errors that carry no status code or response
shape. The translation to HTTP (or to another protocol's error shape) happens in the transport
layer, once per controller package — a decorator or error module that every handler of the
package uses — and each handler declares the outcomes it can produce so they appear in the
generated API description. A handler MUST NOT carry its own `try`/`except` that maps a service
error, and input the caller got wrong MUST be answered as a 4xx with the reason, never as a 500
or as "service unavailable".
Deliver errors through the framework's error handler. In Flask-RESTX, raise the
mapped exception. Returning the exception sends it through response serialisation.
Define precedence when exception classes overlap. Preserve the base mapping for
unlisted subclasses and apply any more specific override before using the fallback.
Where registration order determines dispatch, check the declared error mapping and
the actual HTTP response against the same expected status and code.
When moving validation into a decorator, compare errors for omitted fields with
those for parsed values the handler rejects. Only the latter still reach the handler.
Validate the input source used by the selected handler. When the framework routes
`HEAD` to `GET`, both should read the same query and return the same status.
For a command used by automation, define which partial failures allow a successful
exit. Required work that failed MUST be reflected in the exit status.
Collect one outcome per submitted target and reconcile it with the report before
exiting. Successful preparation of a shared package says nothing about installation
for each tenant. Waiting for the pool to finish does not collect failures (DIFY-DATA-13).
Only translate a storage failure into a specific caller error when the failed operation
and constraint identify that error. Preserve unrelated failures and their causes.
When failures share an HTTP status, intermediate layers MUST preserve the reason
and operation stage needed to decide which state to change or compensate.
For streaming endpoints, validate the prerequisites for an HTTP error response before
starting generation. A generator body may first run after the success status is sent.
Report later failures through the stream's error contract. Cover iterator creation
and advancement with both error translation and any promised failure callbacks.
A `try` inside the loop body misses an exception from `next()`.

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
- `d069c668f8d` Model Runtime (#1858) handled a provider failure at invocation
  but missed one during iteration. #1877 moved translation outside the loop.
  The failure callback still ran only for invocation errors. Graphon now also
  calls it for errors raised while reading chunks.
- `a58612718ea` Refactor error handling in GenerateTaskPipeline class (#2345) matched
  exact types, so an `InvokeConnectionError` lost its `InvokeError` mapping and the
  stream reported 500. `42344795cd0` fix: error type get wrong (#2403) restored
  subclass matching. Today's stream converter gives rate limits their own 429.
- `a1577fc48c8` refactor: replace manual model_validate with @model_validate in
  auth/billing/tag controllers (#40240) moved a missing `click_id` outside the handler's
  `BadRequest` catch. Omission changed from 400 to 422. An empty string still produced 400. #43641 removed the partner route.
- `2ab88fd2747` refactor(api): rebuild console KnowledgeFS controllers as capability
  slices (#48014) — `knowledge_fs_validate` reads query parameters only for `GET`.
  Flask-RESTX also dispatches `HEAD` to `get`. A bodyless `HEAD` on overview
  attention now returns 415 before the query is checked.
- `fe06d266e92` refactor: better error handler (#24422) registered `ValueError` before
  `AppInvokeQuotaExceededError`. Flask-RESTX matches the base class first. Both
  `ExternalApi.resolve_error` and HTTP return `400 invalid_param` for this exception
  even though the quota handler specifies `429 too_many_requests`.
- `a9e106b17ea` fix: Fix login error handling by raising exception instead of returning
  (#24452) — returning `NotAllowedCreateWorkspace` produced a serialisation error
  and a 500. Raising it produces a 400 with code `not_allowed_create_workspace`.
- `99e3b1a4014` fix: harden workflow archive DB retries (#38170) — a failed tenant
  plan now raises `ClickException`. An exhausted bundle retry can still appear only
  in the printed summary while the archive command exits successfully.
- `0a3426ea38d` refactor(api): clarify DSL import and plugin migration boundaries
  (#38483) — `api/services/plugin/plugin_migration.py` reports plugin ids for
  a failed preparation batch. Tenant installs discard futures. The pipeline
  variant increments local counters, so both totals stay zero even after work.
- `4043adacd7b` fix(trigger): return 429 instead of 500 when API quota is exceeded
  (#38664) — preserving the quota type let the webhook distinguish trigger admission
  from workflow execution. Both return 429. Only a trigger admission failure marks
  the trigger rate limited.
- `fde08d24fea` fix: eagerly validate conversation on service-api and explore chat
  endpoints (#38801) — a missing conversation surfaced only inside the stream. Both
  entry points now check visibility before generation.
- `09f20b7a146` fix(agent): return conflict for duplicate creation (#40771) added a 409
  for duplicate names. `AppService.create_app` catches any `IntegrityError` from creating
  the backing agent, so a failed configuration snapshot insert can also report a name clash.
- `3cefb1a0efb` fix(api): return 400 for invalid knowledge pipeline run input and cap document
  names (#46029); `8a237c6daf5` fix(api): return 415 for unsupported pipeline upload file types
  (#44012); `f3d7a49927d` fix(api): return protocol errors for unsupported MCP requests (#44197)
  — three cases of a caller's mistake that surfaced as a server error.

**Test case.** `uv run --project api --dev python api/dev/lint_response_contracts.py
--fail-on-mismatch` (CI "Run Response Contract Linter");
`api/tests/unit_tests/controllers/common/test_errors.py` ›
`test_refresh_unavailability_has_one_documented_response`;
`api/tests/unit_tests/core/plugin/impl/test_model.py` ›
`test_invoke_llm_wraps_plugin_daemon_inner_error` checks the first read.
Gap: exercise the LLM wrapper too. Fail on creation, on the first read and after
one chunk. Assert the mapped error, one failure callback and no success callback.
`api/tests/unit_tests/controllers/trigger/test_webhook.py` ›
`test_real_quota_denial_returns_specific_429_without_publishing`;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_route_behaves_as_recorded` (including upstream refusals and failures),
`api/tests/unit_tests/services/test_app_service.py` ›
`test_duplicate_agent_name_rolls_back_and_raises_conflict`,
`api/tests/unit_tests/controllers/service_api/app/test_completion.py` ›
`test_invalid_conversation_id_fails_fast_as_not_found`,
`api/tests/unit_tests/services/test_installed_app_generation_adapters.py` ›
`test_conversation_preflight_rejects_each_ownership_mismatch_before_generation`.
`api/tests/unit_tests/controllers/console/auth/test_login.py` ›
`test_maps_application_errors_to_transport_errors` and
`api/tests/unit_tests/libs/test_external_api.py` › `test_external_api_error_handlers_basic_paths`.
`test_resolves_errors_in_flask_restx_dispatch_order` pins the current mapping, but
`test_external_api_param_mapping_and_quota` accepts either status. Gap: check both
paths against one expected outcome for each class.
`api/tests/unit_tests/controllers/console/tag/test_tags.py` ›
`test_get_requires_non_empty_type` checks the decorator with omitted and empty `type`.
`api/tests/unit_tests/controllers/console/knowledge_fs/test_space_overview.py` ›
`test_route_behaves_as_recorded` checks `GET`. Gap: replay the same `HEAD` requests
with limits 5 and 101. Compare statuses (200 and 400) and check for empty bodies.
Gap: trigger workspace creation refusal through the email login route and check both
the HTTP status and error code after the framework serialises the response.
`api/tests/unit_tests/commands/test_retention.py` ›
`test_archive_workflow_runs_raises_click_exception_when_tenant_plan_fails` calls the
callback. Gap: invoke the command and check the exit status on plan failure and
when every selected bundle fails.
`api/tests/unit_tests/services/plugin/test_plugin_migration.py` ›
`test_reports_failed_plugin_ids_when_install_batch_raises`.
Gap: run both install commands in `api/commands/plugin.py` with two tenants.
After shared preparation succeeds, fail one tenant. With a stub installer both
commands exit zero and write the same reports as when both succeed.
Gap: fail the initial snapshot insert for a unique name. Verify rollback of all related
rows and that the error is not classified as a duplicate name.
`api/tests/unit_tests/core/app/task_pipeline/test_based_generate_task_pipeline.py` ›
`test_stream_converter_maps_invoke_rate_limit_error`. Gap: check stream codes and
statuses together for `ValueError`, `InvokeError`, `InvokeConnectionError`,
`InvokeRateLimitError` and an unmapped `RuntimeError`. The first three return 400
but only the first is an invalid parameter.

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
- `aeb882288dd` — one 1 068-line access service was split by responsibility after review found
  a scope bypass, a replay race and a cache ordering bug inside it.
- `59bd33ea326` refactor(api): extract a shared OAuth authorization server (#48071) — the shared
  client, authorisation and token logic now lives in `api/services/authorization_server/`.
  Resource-specific policy and grant management remain in `api/services/knowledge_agent/`.

**Test case.** Gap: no size or cohesion guard exists for Python modules. Proposed check: a
changed-file guard in the style of `scripts/check_no_new_*.py` that fails when a change grows a
module under `api/services` or `api/controllers` past an agreed line budget without a recorded
reason.

### DIFY-ARCH-04 — Use an enum for a choice of values and a tagged union for a choice of shapes

**Rule.** A field with two or more allowed string values MUST be typed with a `StrEnum` defined
once and imported wherever the value is used (models, request DTOs, tool argument models). Wire
values stay the plain strings. Keep a literal example of an existing payload independent
of the enum. A test that builds both the input and the parser from the new constant
cannot detect a spelling change. Convert inbound strings to enum members before assigning
ORM fields. A bind processor can reject invalid values at flush without converting
valid strings on the in-memory instance. Check the type before and after reload.
When the choice determines which fields are valid, the alternatives
MUST be separate types in a union. Give each tagged variant a distinct single-value `Literal`
and require the fields it needs. Decode stored variants through the union. A common base
can support runtime checks without enforcing its subclasses’ field types. If the next step
requires a nonempty value, enforce that constraint before reporting success.
Distinguish a field that may be omitted from one that
accepts `None`. A validator on a field with a default may never run when the key is absent.
Place `@field_validator` above `@classmethod` and test through the model constructor.
Calling the method directly cannot show that Pydantic registered it.
Carry the tag from the producer that knows the variant. A valid enum can still name the
wrong implementation. When a stored tag controls routing, verify that the producer's
own record selects that implementation after reload, even if the default has changed.
A consumer MUST NOT infer the kind
of a resource from a display URL or the first matching id across unrelated tables. Check
ownership separately (DIFY-DATA-01).

**Why.** With literals repeated per model, a value added in one place is missing in the others,
and generated client schemas inline anonymous unions, so no consumer can key a table on a named
type. A single model with all fields optional accepts a success missing the value the caller
needs, or a refusal carrying a value that should only be issued on success.

**Evidence.**

- `api/AGENTS.md` › Typing Best Practises and Invariants And Construction.
- `a10b207de2b` refactor(api/core/app/app_config/entities.py): Move Type to outside and
  add EXTERNAL_DATA_TOOL. (#7444) replaced the literal `external_data_tool` with an enum
  whose value used hyphens. The form converter silently skipped the old key until #8299.
- `e64f4d60396` refactor: replace sa.String with EnumText in mapped_column for type s…
  (#33332) — `Account.get_status()` now returns the mapped field directly. Assigning
  `"active"` leaves a string until reload. `api/repositories/account/repository.py`
  constructs `AccountStatus` when creating an account.
- `a1158cc946c` fix: Update prompt message content types to use Literal and add union type for
  content (#17136) — each content type gained its own fixed tag so the parser selects the
  matching payload model.
- `206706987d8` refactor(variables): clarify base vs union type naming (#30634)
  separates `VariableBase` from the serializable `Variable` union. In Graphon, even strict
  validation against the base accepts an integer tag with a nonnumeric string value.
- `5a99aeb8640` fix(core): Reorder `field_validator` and `classmethod` to fit Pydantic V2.
  (#5257) — reversed decorators let reserved parameter names pass validation.
- `a88aa208248` fix: optional parameter missing default value None in http request node
  (#5413) — allowing omission for `no-auth` also let `api-key` omit its configuration.
  The executor still has to reject it after model validation.
- `a297b06aacc` fix: fix tool type is miss (#32042) — the selectors now pass the provider
  type. This removed up to four table lookups per untyped tool from the Agent node.
- `0105129fa82` fix bug: tencent vdb #5378 (#5408) and `2155bba5b02` fix: update
  mismatch vector type (#9462) — the Tencent and PGVectoRS factories recorded TiDB
  and Weaviate respectively. The collection name alone could still be correct.
- `5a0a12cb449` fix: preserve Agent tool-generated file outputs (#40917) — links with file
  metadata can carry typed results. Plain links stay text. A tool file id is resolved
  within the tenant.
- `749754fcd91` feat(api): return education verification as a status-discriminated result
  (#45165) — the eligible variant requires a string token. The ineligible variant omits
  it. An empty string still passes the response model and the generated client schema.
- `33fe3ac7ac3` fix(knowledge-fs): satisfy the repository style guards and cover the agent-access
  backend — "Multi-value string Literals become StrEnums (same wire values); console schemas now
  refer to named enums."

**Test case.** `uv run --project api python scripts/check_no_new_multi_string_literal.py`
(CI "Run No New Multi String Literal Guard"),
`api/tests/unit_tests/models/test_account.py` › `test_account_get_status_method` supplies
an enum. Gap: start with a wire string, create the account and verify the enum type
before flush, after commit without expiry and on reload. String equality passes throughout.
`api/tests/unit_tests/controllers/console/app/test_app.py` ›
`test_app_model_config_response_round_trips_persisted_dataset_and_external_tool_fields`
preserves the literal key. Gap: feed that form to the converter exercised in
`api/tests/unit_tests/core/app/app_config/easy_ui_based_app/variables/test_manager.py` ›
`test_convert_user_input_form_variable_types` and verify the external variable survives.
`api/tests/unit_tests/controllers/console/workspace/test_account.py` ›
`test_verify_returns_status_discriminated_result`,
`api/tests/unit_tests/core/human_input_v2/test_resolved_form.py` ›
`test_json_deserialization_requires_matching_part_discriminator`,
`api/tests/unit_tests/core/workflow/nodes/agent/test_message_transformer.py` ›
`test_transform_promotes_serialized_tool_file_link_to_files_output`,
`test_transform_rejects_tool_file_from_another_tenant`, `test_transform_keeps_plain_link_as_text`.
Gap: send a synthetic eligible billing reply with an empty token through the gateway,
response model and web client. Require a usable token before navigating to the form.
Currently `web/app/education/apply/page.tsx` redirects the empty value back to verification.
Check a nonempty control and an ineligible reply carrying a token that must be discarded.
`api/providers/vdb/vdb-tencent/tests/unit_tests/src/dify_vdb_tencent/test_tencent_vector.py` ›
`test_tencent_factory_existing_and_generated_collection` and
`api/providers/vdb/vdb-pgvecto-rs/tests/unit_tests/src/dify_vdb_pgvecto_rs/test_pgvecto_rs.py` ›
`test_factory_uses_existing_or_generated_collection` check collection creation.
Gap: pass each saved index through the reader exercised by
`api/tests/unit_tests/core/rag/datasource/vdb/test_vector_factory.py` ›
`test_resolve_vector_type_prefers_dataset_index_struct`. Verify the selected factory.
Gap: save a workflow tool through each selector, reload it and verify that the Agent
resolves it as a workflow tool even when another provider has the same id.
Gap: send an unknown content tag through both the prompt content union and
`UserPromptMessage`. A pre-validator in the enclosing model can raise `KeyError`
before the union reports a validation error.
`api/tests/unit_tests/models/test_workflow.py` › `test_from_variable_and_to_variable`
checks an object. Gap: round-trip zero, false and empty text through a runtime snapshot.
Assert concrete variable classes and reject an integer tag with a nonnumeric value.
Gap: construct a parameter extractor configuration with a valid name, an empty name,
`__reason` and `__is_success`. Only the first should validate.
Gap: validate both authentication variants with omitted and explicit null configurations.
Only `no-auth` should accept them at the model boundary.

### DIFY-ARCH-05 — Do not defeat the type checker: no getattr dispatch, no cast, no constructor bypass

**Rule.** New API code and tests MUST NOT (a) use `getattr()` to pick a method by name or to read
an attribute that may be missing — dispatch through an explicit mapping and narrow with
`isinstance`; (b) call `typing.cast` — give the value its real type (a Protocol for a port, a
typed fake that implements it); (c) create objects with `Cls.__new__(Cls)` or a subclass that
skips `__init__`. A justified exception carries `# guard-ignore: <rule> -- <reason>` on the line.
Initialise instance state in the constructor or through a model
that actually processes the field declaration. On a plain Python
class, a Pydantic field declaration remains metadata. Exercise the
first read before a fixture writes to the field.
When type checks overlap, match the specific case before the general one. Exercise both
through the dispatcher and check which handler actually runs. If an interface accepts
a collection protocol, exercise another implementation through serialisation. A check
for just the built-in type can route a valid result to an unrelated fallback.
Mark inherited methods that implement a base contract with `@override` so a rename
cannot silently turn the implementation into an unrelated method. For a structural
protocol with no inheritance, type-check the assignment or call that requires it.
Check overloads against the implementation for each literal mode, a dynamic argument and
omission. A mode that always raises MUST NOT promise a successful return type.
A generic reader MUST tie its result type to an input, such as a
typed key or a decoder that validates the value. A return annotation
alone cannot establish what a file contains. Exercise the public
caller at runtime as well as checking its inferred type.
A forwarding decorator MUST preserve the callable's required arguments.
Use a parameter specification (`ParamSpec`) to retain the call signature.
Preserve the return type only when the wrapper forwards the result unchanged.
For keyword injection, distinguish the parameters a caller can omit from
required route arguments. Check both the static call and runtime forwarding.
When building a `TypedDict` from `Mapping[str, Any]`, check the shape of each value
before promising it to callers. A default passed to `get` covers only a missing key.
Do not introduce a default outside the field type to satisfy an inheritance check.
For saved models, check that omitting each optional field still yields a value the
same reader accepts after serialisation.
For ORM projections, check the type at each supported point of use. Server-generated
values may be absent before flush. An insert default does not rule out a stored `NULL`.
When a framework property and a stored field share a name, choose the source
by meaning. Both can satisfy the declared type while returning different values.

**Why.** `getattr(self, f"_tool_{name}")` makes every method with that prefix callable from
outside and hides a missing handler until a client calls it; `getattr(x, "rowcount", 0)` turns a
wrong type into "nothing happened"; a cast or bypassed constructor states a type the object does
not have, so the checker approves code that fails at runtime.

**Evidence.**

- `33fe3ac7ac3` — "No getattr: MCP tools dispatch through an explicit handler table; the grant
  repository narrows the statement result instead"; "Tests use real classes instead of Mock,
  SimpleNamespace, cast or constructor bypasses".
- `7cf75c3cc59` chore(api): Fix several typing errors (#37248)
  initialised the workflow tool cache to `None`. A fresh controller
  had returned a `FieldInfo` as its cached list. Tests that assigned
  the cache before lookup could not detect that state.
- `c34bdb74e68` Fix/type-error (#11240) accepted `Mapping` through rate limiting
  but the HTTP helper recognised only `dict`. A `UserDict` became a stream of keys.
  `a7175198226` refactor(api): tighten phase 1 shared type contracts (#33453)
  matched `Mapping` in both ordinary and length-prefixed responses.
- `82b0a03f5a6` refactor: add missing @override decorator to PluginModelRuntime (#36493)
  — the class inherits `ModelRuntime`. Pyrefly can flag a renamed method carrying
  `@override` even when it does not report the missing decorator on a protocol method.
- `9b8a03b53b1` [Chore/Refactor] Improve type annotations in models module (#25281)
  separated the stored `EndUser._is_anonymous` flag from the Flask-Login
  `is_anonymous` property. The latter always returns `False`, even after setting
  it to `True` and reloading the row. The Service API projects the stored flag.
- `87add9a4f3d` refactor: replace Any with [T] syntax (#35750)
  declared a generic section reader. Subscribing the bound method
  with `[AuthConfig]` raised before it read the file. Since #38194
  the callers invoke it directly. Only the outer mapping is checked.
- `63e7038b56e` test(api): bring the openapi contract tests under strict
  pyrefly (#46365) preserved the parameters and result of `accepts`.
  Its wrapper supplies validated keywords. `returns` can instead turn a
  model into a payload and status pair.
- `fd354d999d6` fix(app_generator_service): overload type hints (#11507) distinguished
  streaming from blocking results. `AgentChatAppGenerator.generate` declares a mapping
  for `streaming=False` but rejects every such call. The implementation defaults to
  streaming while all three overloads require the argument.
- `08dd3f7b507` Fix basedpyright type errors (#25435) gave the non-null `app_config`
  in both workflow and advanced chat a `None` default. A resume snapshot with that key
  omitted loads once. Saving it writes an explicit null that the reader rejects.
- `c34f67495c2` refactor(api): type WorkflowRun.to_dict with WorkflowRunDict TypedDict
  (#35047) — both counters `total_steps` and `exceptions_count` promise integers.
  The columns allow nulls, which survive a reload and the backup encoder.
- `84d8940dbf1` refactor(api): type app parameter feature toggles with FeatureToggleD…
  (#34651) — the return type requires an `enabled` flag. The mapper passes through
  both `speech_to_text=None` and `{}`. OpenAPI's `parameters_payload` rejects the
  former and emits the latter without the flag.
- `407323f8172` fix(api): graph engine debug logging NodeRunRetryEvent not effective (#26085)
  — a retry also matched the start event, so the first branch hid the retry handler.
  `api/services/workflow_persistence.py` matches retries first and preserves attempt history.
- `a8c51cd13d0` refactor(web): let contract types flow through web/service instead of casts
  (#47120) — the same principle on the TypeScript side.
- `scripts/ast_grep_guard.py` (shared baseline and the `guard-ignore` syntax).

**Test case.** `scripts/check_no_new_getattr.py`, `scripts/check_no_new_cast.py`,
`scripts/check_no_new_constructor_bypass.py` (each `uv run --project api python <script>`; CI
"Run No New Getattr Guard", "Run No New Cast Guard", "Run No New Constructor Bypass Guard").
`api/tests/unit_tests/core/plugin/impl/test_model_runtime.py` ›
`test_fetch_model_providers_returns_runtime_entities`,
`test_invoke_llm_returns_plugin_stream_directly` check the runtime adapter.
`api/tests/unit_tests/core/tools/workflow_as_tool/test_provider.py`
› `test_get_tools_returns_cached`, `test_get_tools_returns_empty_when_provider_missing`.
Gap: construct a controller and leave its cache untouched. A name
lookup should return no tool and the first list lookup should query
the provider. Repeat with a cached empty list and expect no query.
Gap: rename the marked provider lookup in a copy and check for `bad-override`
under the project's type-checker configuration.
Gap: in `scripts/stress-test/common/config_helper.py`, round-trip
three distinct values through `get_token`, `get_app_id` and
`get_api_key`. Then replace just the auth section with a nonempty
list. Reject that section before calling a mapping method on it.
`api/tests/unit_tests/models/test_workflow.py` › `test_workflow_run_to_dict_serialization`.
Gap: reload one run with zero counts and another with explicit SQL nulls in a fresh session.
Check the projection against its declared types and the encoded backup.
`api/tests/unit_tests/repositories/test_app_scoped_end_user_repository.py` ›
`test_find_by_id_returns_detached_read_contract`. Gap: write both flags in turn,
reload and serialize `EndUserDetail` through the repository record. Substituting
an ORM instance changes only the true case.
`api/tests/unit_tests/core/app/entities/test_app_invoke_entities.py` ›
`test_workflow_resumption_context_roundtrip` supplies both configurations.
Gap: omit `app_config` in each variant. Reject incomplete snapshots on first load or
supply a valid configuration that survives `loads` → `dumps` → `loads`.
`api/tests/unit_tests/services/test_workflow_persistence.py` ›
`test_retry_starts_preserve_original_execution_and_attempt_history`.
`api/tests/unit_tests/core/app/features/rate_limiting/test_rate_limit.py` ›
`test_should_handle_mapping_input_directly` uses a `dict`. Gap: pass the same object
as `dict` and `UserDict` through both response helpers. Assert JSON and identical
keys and values after decoding each response.
`api/tests/unit_tests/controllers/openapi/test__contract.py` ›
`test_accepts_preserves_signature_and_forwards_non_injected_arguments`.
Gap: type-check calls that omit a required workspace, supply an integer
for its string ID or assign the result to an incompatible type. A check
of `inspect.signature` alone would pass after widening the type to `Callable`.
`api/tests/unit_tests/core/app/apps/agent_chat/test_app_generator.py` ›
`test_generate_rejects_blocking_mode`.
Gap: type-check the same calls with `streaming` omitted, `True`, `False` and a dynamic
boolean. Compare the inferred successful return types with the modes the generator accepts.
`api/tests/unit_tests/core/app/app_config/common/parameters_mapping/test___init__.py` ›
`test_feature_values_none` expects the mapper to preserve null. Gap: compare the declared
type with both the mapping and its response projection for absent, null, empty and
explicitly disabled settings.

### DIFY-ARCH-06 — Absence is `None` and is tested with `is None`; zero and empty are values

**Rule.** A default MUST be applied with an explicit `is None` test (or a missing-key test), never
with `value or default` or `if value:` when `0`, `False`, `""` or `[]` is a legal value. Each
optional field documents what its absence means. When an editor or client encodes "unset" as an
empty value, that encoding is normalised once at the boundary, not re-interpreted at each use.
Check the final value after conversion or sanitisation. A required value must still
be present and a selected option must still belong to the allowed set.
Check for missing cells before formatting imported records. Keep a row's numeric zeros
and unchecked booleans even when every field is falsy.
Optionality permits omission. Validate the type of every supplied value, even a falsy one.
Apply the declared schema to an empty object too. Its required keys still apply.
If compatibility requires treating an explicit null like omission, restrict
the conversion to null. Test wrong types in both empty and nonempty forms
through the enclosing message, including any union selection.
Check the container type before reading a child key or filling in child defaults.
In a list with nullable items, a null skips only its own validation. Enforce type and
size limits on every remaining item, including inside objects with no declared child schema.
Check which operands the selected operation needs before dropping a condition with no value.
A test for emptiness needs no comparison value.
When a create model is reused for updates, specify whether an omitted
collection preserves, clears or invalidates the stored value. Changing
a required field to a default empty list can turn a rejected request
into a successful deletion. Test omission and an explicit empty list
against separate populated records, including related rows.
For partial updates, distinguish supplied fields before merging with stored values.
Compute each derived value from the resulting record, using the fields that derivation needs.
Resolve competing spellings of one field once, before deriving other values. Reject
conflicting aliases or use the same precedence for validation, derivation and output.
When merging sources, decide which source can set each field before applying defaults.
A preloaded draft value can be overridden by an explicit input. Environment variables in
single-step workflow runs cannot be created or overwritten by that input.
If whole objects and individual fields can both be supplied, define precedence independent
of input order. In single-step runs, apply explicit child overrides after their parent
without dropping sibling fields or mutating the supplied object.

**Why.** `top_k or 4` silently turns a deliberate `0` into `4`: the stored setting and the
executed behaviour disagree and nothing reports it.

**Evidence.**

- `api/AGENTS.md` › Typing ("Treat nullable types (`T | None`) strictly as union types; document
  the semantic meaning for each branch"; "verify that every added default … avoids masking unsafe
  runtime states").
- `7828508b307` refactor: remove all reqparser (#29289) shared
  a default empty parameter list between workflow tool creation and
  update. An update without parameters now stores an empty list.
  Omitting labels also removes existing label bindings.
- `3f2eeec1e0c` fix(agent): normalize null LogMessage metadata in Agent V2
  tool client (#39599) accepted the SDK's explicit null. Both log message
  validators also turn `false`, `0`, `""` and `[]` into an empty object.
- `c67ecff3fe3` Fix/json format (#465) — filtering native values by truthiness in the
  Notion extractor drops both cells of a row containing only `0` and `False`. The Excel
  extractor keeps both values as text.
- `11f7a89e250` refactor: Enable type checking for dataset config manager (#26494)
  moved the `retrieval_model` default ahead of the object check restored in #20775.
  An empty list becomes default settings. A nonempty list raises `AttributeError`.
- `96dcf0fe8a6` fix: code tool fails when null property exists in object (#6988) —
  allowed nulls but kept a first-item shortcut. In a code node's untyped object,
  `[null, oversized]` still passes the string limit that rejects `[oversized, null]`.
- `33ff01d04c5` Support node reference multiple structured_output variables in single-step
  run (#26661) merged sibling fields. A shallow merge still loses nested siblings.
  Since #40277, single-step input mapping applies shorter selectors first and updates
  each selected path.
- `e276e13b0c5` fix(knowledge): show paused and deleted golden question sources (#43082)
  — the branch change reached main through #44165. Without a recorded lifecycle,
  question status prefers `expectedEvidenceIds` while the returned list prefers
  `expected_evidence_ids`. This split remains after #48014.
- `ae0ed2d2f15` fix(api): keep stored QA answers on partial segment updates (#44997) —
  a question edit retains the answer. Since #44483 an explicitly supplied answer must be
  nonblank. Creation counts tokens for the question alone, editing it counts both fields.
- `17b5309e471` fix: single step system file error (#25533) — skipping every preloaded
  variable discarded explicit file inputs. The guard now checks the target namespace.
- `542eb04ad8b` fix: preserve empty list for FILE_LIST type in base_app_generator (#29618) —
  the boundary now distinguishes the editor's empty string from an explicit empty list.
  `430d9aff99f` fix: honor file input defaults across app execution (#44780) — a shared
  normaliser applies a Start variable's default for omission or null. An optional single
  file clears with `""`, a file list with `[]`. The basic app model configuration does
  not accept these variable types.
- `66a62e6c13b` refactor(api/core/app/apps/base_app_generator.py): improve input validation
  and sanitization in BaseAppGenerator (#5866) checked presence before conversion.
  Since #10255 a required number accepts zero. A whitespace string can still become
  `None` after the required check, and stripping NUL after option lookup can change the choice.
- `725d6b52a75` feat: start node support json schema (#29053) applied the object check
  even to an omitted optional input. The skip added in #29840 also admits `{}` when the
  schema requires a key. Graphon 0.9.0 still skips that check in `StartNode`.
- `2d53ba86710` fix: fix object value is optional should skip validate (#30894) — guarding a
  type check with `if value` still lets `False`, `0` and `[]` through the `JSON_OBJECT`
  branch of `api/core/app/apps/base_app_generator.py`, even for a required field.
- `826bf25abf8` Fix: prevent SQL errors when metadata filter Constant value is None or blank
  (#21803) — skipping every `None` also removed valid filters. `738aaee101f` fix(api):Fix the
  issue of empty and not empty operations failing in k… (#24276) kept both operators.
- `7904c8acb28` fix(api): honor explicit zero top_k in dataset retrieval paths (#42980) —
  `retrieval_model.get("top_k") or 4` became an explicit `None` check. Since #44483,
  a nonpositive request limit in direct retrieval selects the dataset setting. An omitted
  setting defaults to two. An explicit zero in that setting fails validation.
- `a9e2ca460c9` fix(api): treat a tool input in variable mode without a variable as unset (#47528)
  — the editor's `""`/`[]` encoding of "unset" is dropped in one normaliser.
- `af33e86076c` fix(agent): treat null variable value as unset strategy param (#45904);
  `dbde018550b` fix(api): default missing retriever_resources to empty list (#43036).

**Test case.** `api/tests/unit_tests/controllers/console/knowledge_fs/test_quality.py` ›
`test_route_behaves_as_recorded` (`question_status/both_spellings_of_evidence_ids`)
records a draft with nonempty evidence. Gap: swap which alias is empty with no
recorded lifecycle and a disabled source. The adapter can report a paused question
with no evidence.
`dify-agent/tests/local/dify_agent/layers/dify_plugin/test_tool_client.py` ›
`test_log_message_with_null_metadata_normalizes_to_empty_dict`,
`test_log_message_with_omitted_metadata_still_validates`.
Gap: compare both validators with invalid falsy values, nonempty wrong
types and an object containing a valid zero. The API counterpart is
`api/core/tools/entities/tool_entities.py`.
`api/tests/unit_tests/services/knowledge/segments/test_adapters.py` ›
`test_partial_qa_update_preserves_answer_and_document_word_count`.
Gap: create a QA segment, edit the question and change it back. Compare stored counts for
the same final text with the same tokenizer. Check vector inputs separately. Reject null,
empty and numeric answers before either the stored record or index changes.
`api/tests/unit_tests/core/app/apps/test_base_app_generator.py` ›
`test_omitted_file_uses_author_default`, `test_explicit_empty_file_list_stays_empty`,
`test_validate_inputs_with_zero`. Gap: submit zero and whitespace to a required number.
Pass a selection containing NUL through input preparation twice. Verify that any
accepted value is still a valid choice on the second pass.
`api/tests/unit_tests/core/workflow/test_workflow_entry.py` ›
`test_mapping_user_inputs_to_variable_pool_with_env_variables`,
`test_nested_input_overrides_preserve_siblings`,
`test_nested_overrides_take_precedence_over_explicit_ancestors_in_either_order`,
`api/tests/unit_tests/controllers/service_api/dataset/test_document.py` ›
`test_false_and_zero_retrieval_values_are_not_treated_as_absent`,
`api/tests/unit_tests/repositories/knowledge/test_document_repository.py` ›
`test_metadata_empty_filters_use_extracted_scalar_null_semantics`.
`api/tests/unit_tests/core/app/app_config/easy_ui_based_app/dataset/test_manager.py` ›
`test_validate_raises_when_dataset_configs_not_dict` expects `AttributeError` for a string.
Gap: require a validation error for both empty and nonempty lists passed to that helper.
`api/tests/unit_tests/core/rag/extractor/test_notion_extractor.py` ›
`test_database_properties_preserve_all_text_segments_and_pagination`.
Gap: compare the fields extracted from equivalent Notion and Excel rows with zero, false
and null cells. Check the contents even when both extractors preserve the row count.
Gap: put a string one character over the limit before and after a null in a nested
code output list. Require the same rejection in both orders and accept a string at the limit.
Gap: pass required and optional object inputs through input preparation and `StartNode`.
With a schema requiring `age`, reject `{}`, `{"x": 1}`, `False`, `0` and `[]`. Accept
`{"age": 0}`. With no required keys, accept `{}`. Only omission should depend on optionality.
Gap: check for `$X.get($K) or <literal>` and `<attr> or <number>` in added lines of `api/`,
with `guard-ignore` for cases where falsy really means absent.

Gap: `api/tests/unit_tests/controllers/console/workspace/test_tool_providers.py`
› `test_update_invalid` omits parameters but checks the icon passed to a
substitute. Seed a workflow tool with a parameter and a label. Omit each
field separately and check both the tool and its bindings after commit.
Repeat with null, an explicit empty list and an invalid parameter.

### DIFY-ARCH-07 — Validate everything that crosses a boundary with a strict model

**Rule.** Request bodies and query parameters MUST be Pydantic models (no `reqparse`) that refuse
unknown fields (`extra="forbid"`) and repeat the constraints of the query they build (lengths,
patterns, ranges); malformed input is answered 400 before any downstream call and MUST NOT fall
back to a default. Data read back from a cache or from a serialised column is external too: it is
validated on read, an invalid cache entry is a miss, and a trusted internal reference is rebuilt
from validated database state after a payload or async boundary.
Check disallowed input types before coercion, or use strict fields. A validator
that sees only the converted value cannot recover the original JSON type.
When adding legacy spellings to a typed input, keep the final type check.
Map each supported spelling to the declared type and reject everything else.
Test the value and its type at the handoff. In Python, `1 == True` can hide
a missing conversion.
For a bounded collection, test the last permitted size and the first
refused size with otherwise valid items. The editor, validator and
recovery instructions MUST agree on whether the limit is inclusive.
A test that matches the current error text can preserve a wrong limit.
Schema-only format annotations do not validate runtime values. Check the
complete response with each supported decoder after projecting nested fields.
Validate a batch action at the request boundary, before returning for
an empty selection. Whether an action is recognised MUST NOT depend on
finding a matching row. A Python `Literal` annotation on a route argument
alone does not validate the incoming path.
When validators share a configuration, each MUST preserve the fields owned by the others.
Validate just the relevant section or merge it back. Apply the final allowed-field list
to the complete result. A partial model dump can erase already validated settings.
Scope a variant's validation to that variant. On export, preserve fields
owned by other variants. Check the shared envelope when saving and
provide a compatible reader for supported drafts already in storage.
If one input is absent or cannot be converted, keep the fallback within that field's
declared contract. Never substitute the enclosing collection for one missing member.
If a cache entry represents a complete result, validate every member. One malformed row
invalidates the entry. Silently dropping it can turn corruption into a valid empty result.
Where a draft can be incomplete, validate the shape of every supplied reference on save.
Separate that from the checks that make it runnable. Publication MUST resolve required
bindings and validate the final graph before exposing it for execution.
For a partial run, resolve container ownership on the full graph before selecting the
subtree. Keep all descendants and validate their configurations even when the selected
root need not be a valid entry point for the whole workflow.
Select input preparation from the resolved entry node. A caller-supplied flag must
neither bypass required Start fields nor send an adapted trigger event through a form.
Declare editor-only fields on the saved model. Omit them from every nested item
when building the runtime request, then validate against the runtime schema.
Required input checks MUST run under `python -O`. Raise an explicit error before any side
effect. Reserve `assert` for internal invariants already established by validated code.
When accepting an existing model with mutable members, revalidate the contents and
detach retained state from the caller. Freezing a model does not freeze nested values.
Normalization MUST be stable when a containing model triggers validation
again. Preserve the original declaration separately from derived settings.
A failed conversion MUST leave the caller's arguments available for retry.
When a check can rewrite input, propagate the accepted values to every execution path,
including lookups that may answer before the main operation. Rebuild any derived values
prepared before the check. A rejection stops execution before those lookups.
Use `fullmatch` for Python patterns that must validate an entire identifier.
When numeric operands can arrive as strings, define one conversion policy for equality
and ordering. Preserve the precision of the accepted range or reject unsupported values.
Use the validated value for display lookups too. For whole units,
distinguish a valid integer representation from a fractional value
before any conversion that discards the fraction.
For a list of templated fields, split the template into fields before resolving each value.
Validate resolved values before dispatch. A delimiter inside a value must not add a field.
When the format permits repeated keys, preserve every occurrence in order. When
compiling declarations into object properties, reject duplicate names among siblings
before building the mapping. Apply that check inside objects and array items.
Check uniqueness in the namespace each consumer sees. Separate configuration sections
can share one runtime namespace. A disabled entry can still occupy an ID in saved references.
Resolve structured inputs at the permitted leaves. Preserve scalar types and distinguish
explicit template markers from literal text that merely resembles a variable selector.
Use the same definition of a reference when discovering, validating and rewriting it.
Include dependencies in separately bound settings when preparing a single-step run.
Exclude values the active operation ignores, even if the editor retains their templates.
A node rename MUST update every supported selector and preserve literal schema values.
Reject duplicate source IDs before normalising them. Distinct IDs may
need different suffixes to avoid a collision. Assigning two new IDs
to the same old one loses the information needed to resolve references.
Reserve unchanged IDs first and verify every binding after the rewrite.
When a model generates structured input, check every supported prompt mode against the
receiving schema. Capture the final messages at the model call. With the
same choices and instructions, change only the question. Each supported
mode MUST send the new question in its intended position. A valid reply
from a stub can conceal a missing input or an unexpanded placeholder.
Encode required field combinations in the schema sent to the producer.
Check both the generated JSON Schema and the runtime validators. A cross-field check
may run only in Python. If a response can include drafts, select the answer by its
protocol boundary. A schema match alone cannot identify the answer. Preserve literal delimiters
inside values and define the fallback for incomplete responses. Validate the selected
values before acting on them.

**Why.** A typo in a query parameter is silently ignored and returns an unfiltered list; a
malformed cursor travels downstream and comes back as an outage; a cache entry written by an older
version crashes the request that reads it.

**Evidence.**

- `api/AGENTS.md` › "Validate external values at boundaries with Pydantic v2 models or
  `TypeAdapter`"; "Reconstruct trusted internal references from validated database state after
  payload or async boundaries". `api/.ruff.toml` bans `flask_restx.reqparse` ("Use Pydantic
  payload/query models instead of reqparse").
- `abc13ef7628` Feat/web workflow improvements (#27981) added numeric
  and text aliases for checkboxes but removed the rejection of non-booleans.
  The switch to pattern matching in #36298 retained that fallthrough.
- `0737e930cb6` chore: remove Langchain tools import (#3407) changed
  retrieval routing to the local completion template. The caller still
  supplied empty inputs and an empty query. After #44483 the chat message
  carries the question, but the completion prompt still contains `{input}`.
- `fd2db631842` feat: KnowledgeFS and New Knowledge (#44165) —
  `KnowledgeFSRetrievalCustomMetadataCondition` rejects booleans in a field
  validator, but its union first converts `true` to `1` and `false` to `0`.
- `f63d7c4121c` test: remove document service status mock tests superseded by
  testcontainers (#35197) left a rejection case with a persisted document.
  Moving the check into the row loop later left unmatched IDs uncovered.
- `5b5a06136a5` fix(agent): complete CLI-tool + env shell bootstrap & add composer
  validation (ENG-367/368) (#37033) checked environment variables and secret references
  together. Since #37324 this includes enabled CLI tools. Since #37331 even disabled
  tools need distinct IDs for mention resolution.
- `d823da18dbc` fix: iteration and loop node single step run (#26036) filtered
  by one legacy parent field. In a loop → iteration → loop graph, that dropped the
  innermost start node. Since #40277 the runner resolves ancestry first.
- `3d414678e33` fix(graph_engine): Cannot run single iteration or loop node (#31470)
  allowed a container as the debug root. Graphon's `skip_validation` still checks
  node schemas and ownership but also skips endpoint and cycle checks.
- `2a66bf6f09b` refactor(workflow): prepare inputs by entry node type 🤖🤖🤖 (#42595)
  removed the skip flag from debug and worker requests. The generator resolves the
  default or selected root before deciding how to handle its inputs.
- `9f528d23d44` poc of validate config (#24837) — returning the `more_like_this` model
  dump for the entire configuration dropped model and speech settings. `cb04c211418`
  model_config = ConfigDict(extra='allow') (#24859) preserved other fields inside the
  validation chain. The completion manager still filters the final top-level keys.
- `09982a1c95e` fix: webhook node output file as file variable (#29621) —
  a supplied multipart file becomes a `FileVariable`. A missing optional file still
  gets the entire files dictionary, including other parameters.
- `d6721a1dd31` fix: use moderation modified inputs and query (#33180) — the chatflow
  runner checked the stop flag but lost the replacements. The accepted query now feeds
  both annotation lookup and `sys.query`, and the start node gets the revised inputs.
- `ae254f0a101` fix(http_request): improve parameter initialization and reorganize tests
  (#10297) parsed the query template first, keeping an interpolated newline inside one
  value. `9c7a1bc0672` fix: change http node params from dict to list tuple (#11665)
  preserved repeated keys. `67228c9b267` fix: url with variable not work (#12452) moved
  the URL check after interpolation.
- `bacc48d16e2` fix(agent): align config detail and output contracts (#37535) converted
  nested output declarations to JSON Schema. A repeated child name takes its last
  type but remains required if either declaration was required. Two required declarations
  make the schema itself invalid.
- `695841a3cf8` Feat/advanced prompt enhancement (#1340) accepted four
  stop sequences but told users to supply fewer than four. The same
  check survived the move to `ModelConfigManager`. The editor describes
  the inclusive limit and still emits a fifth sequence.
- `337a0a8f7f7` fix(api): resolve agent node parameter templates without a JSON round-trip
  (#45419) — substituting into serialised JSON broke quoted values. Inside nested settings,
  `sys.query` stays literal even beside a marker. Top-level templates retain their lookup rules.
- `09bb87d0897` feat: harden /create and /refine workflow generation for
  edge cases (#37336) reserved valid IDs and added suffixes. Two nodes
  named `bad id` became `badid` and `badid_2`. Both edges followed the
  second node before the duplicate check ran. Since #38975 the planner
  rejects duplicates before generation.
- `28cc3fc10de` chore: [Refactor/Chore] if isinstance to match case #35902 (#37087)
  retained the two-string selector rewrite. In `api/services/workflow_generation/runner.py`
  the reference collector now recognises three-part structured outputs and excludes
  schema arrays. The id rewriter can still miss the former and alter the latter.
- `19d3a56194f` feat: add weekday calculator in time tool (#2822)
  built a valid date from month `3.0` but indexed the month names with
  the original float. #41952 used the constructed date for the lookup.
- `06466cb73a1` fix: fix numeric type conversion issue in if-else condition comparison
  (#28155) let an integer compare against a decimal threshold. Graphon 0.9.0 still
  routes ordered comparisons through a float and equality through an integer for
  integer inputs. Both `=` and `>` can succeed against the same operand.
- `9bcf837f178` fix: use only supported operators in metadata filter system prompts (#19195)
  aligned the chat prompt with the filter schema. The completion prompt still suggests
  `!=`, `>=` and `<=`, which `MetadataFilterPlanner.plan` rejects.
- `0923ebaf88b` chore(agent-v2): sync daily changes (#38162) — the download model's
  generated schema omitted the validator tying each file kind to its locator. Agent
  output declares separate branches for a tool file with a reference and a remote file
  with a URL. Existing local files can be inputs without being valid generated outputs.
- `0cfc82d7311` fix(structured-output): reasoning model's json format parsing (#19261)
  selected the first repaired object, which could be a draft. `f77facfe652`
  fix(structured_output): skip reasoning JSON when selecting output (#44005) prefers the
  answer after leading reasoning blocks. With no answer, the legacy fallback still applies.
- `af4b65b2950` fix(agent): allow dangling refs in workflow drafts (#39192) and
  `48474476357` fix(agent): allow saving model-less inline Agent drafts (#41147) —
  drafts can await an upstream node or model, but still reject a malformed selector.
- `2a742486c5c` fix(agent-v2): accept composer UI ids on manual metadata filter conditions
  (#40171) — each condition retains `id` and `metadata_id` for editing. The runtime receives
  only its name, operator and value.
- `3842f0b86a2` fix(agent): resolve workflow variables in knowledge metadata filters
  (#43854) — a selector may appear only in the Agent snapshot. Single-step execution
  loads it for a manual comparison but skips it for `empty` and `not empty`.
- `0fe1b06d1ea` fix: reject malformed pagination params with 400 instead of silent fallback
  (#36855) — `use_defaults_for_malformed_ints=True` removed.
- `7c6b8fa3f14` refactor(api): read provider configuration cache rows via pydantic
  (#44055) — `list[Any]` validates only the container. The reader still filters out
  non-object rows, so `[null]` hits the cache as `[]`.
- `232a24d7336` fix(api): validate credential and tool parameter cache entries (#46361);
  `a92a64aa4a4` fix(workflow): validate persisted environment variable mappings (#46427).
- `56b627899eb` fix(knowledge-fs): address low-severity review findings — "arguments carry the
  downstream constraints, so a bad cursor is an invalid argument rather than an outage"; list
  query models forbid unknown parameters.
- `d19f47b4586` fix(api): replace `assert isinstance` with proper runtime type checks in
  message transformers (#34865) — the tool and datasource paths check the blob itself
  before saving a file, even when the message has the expected outer type.
- `53304bf6e87` fix(agent): preserve tool quotas and context on output retries (#48107)
  — the request and store rebuild inherited quota snapshots. Revalidating the same
  instance can skip type checks on changed entries in its call-id mapping.
- `686a009930e` test(api): bring the model config converter tests under strict
  pyrefly (#46357) injected the provider registry. Wrapping the validated
  configuration in a model bundle runs the validator again on the expanded
  method list, this time without the injected context.
- `e06192bbe9e` test(api): bring the node runtime and dsl service tests under
  strict pyrefly (#46453) preserved extra graph fields but applied the
  Agent version type to every node during export.
- `214cdfd6fae` fix: reject empty user_input_form items instead of raising IndexError (#37671).
- `cc44574543c` fix(api): reject trailing newlines in user_input_form variable names (#42029)
  — Python's `$` can match before a final newline.

**Test case.** `api/tests/unit_tests/core/helper/test_provider_cache.py` ›
`test_get_treats_invalid_entries_as_cache_misses`.
`api/tests/unit_tests/core/app/apps/test_base_app_generator.py` ›
`test_validate_inputs_with_default_value` covers both boolean defaults.
Gap: pass a required checkbox through `BaseAppGenerator._prepare_user_inputs`.
Check `" Off "` with `is False` and `1` with `is True`. Reject `"maybe"`, `2`,
`""` and `[0]`. All four currently pass through unchanged, even with
`strict_type_validation=True`.
`api/tests/unit_tests/core/tools/builtin_tool/providers/time/tools/test_localtime_to_timestamp.py`
› `test_weekday_tool`. Gap: compare numeric month `3.0` with `"3"`.
Day `5.75` currently yields the weekday of day 5.
`api/tests/unit_tests/core/app/app_config/easy_ui_based_app/model_config/test_converter.py` ›
`test_provider_configuration_uses_injected_registry`,
`test_convert_success_with_stop_parameter`.
Gap: list a trial model supplied only by the provider, build its bundle
and list it again. It disappears after nesting. Independently, reuse the
same parameters after a schema lookup failure. The converter has already
removed the stop list from the caller.
`api/tests/unit_tests/services/test_workflow_service.py` ›
`test_sync_draft_workflow_creates_new_draft`.
`api/tests/unit_tests/services/test_app_dsl_service.py` ›
`test_workflow_export_filters_test_credentials_but_keeps_personal_requirements`.
Gap: reload a saved Start node with version `1`, `"1"` or no version,
then export the draft. All three save. Only the numeric version fails
on export. Check previously stored drafts separately from new writes.
`api/tests/unit_tests/controllers/console/datasets/test_datasets_segments.py`
› `test_change_segment_status_rejects_unknown_action_before_service_call`.
Gap: repeat on the document batch status route with an unknown action. An existing document
returns 400, but an absent ID returns success. Check the same refusal before
lookup and zero writes or dispatches in both cases.
`api/tests/unit_tests/core/app/apps/workflow/test_app_generator.py` ›
`test_generate_preserves_trigger_inputs`, `test_generate_prepares_start_inputs`.
Gap: repeat with the obsolete flag contradicting the resolved root. Check a missing
required field on Start and preserve nested values and `false` in a trigger event.
`api/tests/unit_tests/core/workflow/nodes/trigger_webhook/test_node.py` ›
`test_webhook_node_run_with_file_params` checks the supplied files. Gap: omit one of two
optional files. Check the named output for the missing file as well as `_webhook_raw`.
`api/tests/unit_tests/core/app/apps/completion/test_app_config_manager.py` ›
`test_config_validate_filters_related_keys` stubs every validator. Gap: use the real
feature validators. Check that earlier model and speech settings survive while an
unrelated top-level key is removed.
`api/tests/unit_tests/core/app/app_config/easy_ui_based_app/model_config/test_manager.py`
› `test_validate_model_completion_params_stop_length_exceeded` supplies
five integers and expects “less than 4”.
Gap: use `STOP_PARAMETER_RULE` with
`web/app/components/header/account-setting/model-provider-page/model-parameter-modal/parameter-item.tsx`.
Add the fourth and fifth distinct strings using Tab. Compare each emitted
list with the validator. Four must pass and the refusal for five must
tell the user that removing one is sufficient.
`api/tests/unit_tests/core/workflow/nodes/agent/test_runtime_support.py` ›
`test_build_parameters_keeps_tool_settings_holding_json_special_characters`,
`test_build_parameters_resolves_markers_without_touching_bare_selectors_beside_them`,
`test_build_parameters_keeps_top_level_string_lookup_behaviour`;
`api/tests/unit_tests/core/workflow/test_environment_variables.py` ›
`test_load_environment_variables_rejects_invalid_mapping_shapes`;
`api/tests/unit_tests/core/workflow/nodes/agent_v2/test_validators.py` ›
`test_draft_validation_rejects_incomplete_previous_output_ref`,
`test_draft_validation_allows_missing_previous_node`, `test_publish_validation_rejects_missing_previous_node`,
`test_draft_validation_allows_missing_agent_soul_model`, `test_publish_validation_rejects_missing_agent_soul_model`;
`api/tests/unit_tests/core/app/apps/test_workflow_app_runner.py` ›
`test_single_container_debugging_preserves_descendants`, `test_single_node_run_rejects_invalid_loop_count`.
Gap: debug the outer loop with a zero count on the innermost loop. Verify rejection
before execution. With valid counts, check that only partial graph construction
accepts the outer loop as its root.
`api/tests/unit_tests/core/workflow/nodes/agent_v2/test_runtime_request_builder.py` ›
`test_single_step_loads_variables_referenced_only_by_knowledge_filters`,
`test_workflow_metadata_filters_resolve_current_run_values_without_mutating_snapshot`,
`test_metadata_filters_resolve_templates_and_lists_preserving_constants`,
`test_builds_workflow_run_request_with_file_output_schema_and_reserved_metadata`,
`test_nested_declared_output_emits_object_and_array_child_schema`.
`api/tests/unit_tests/services/knowledge_fs/knowledge_retrieval_v2/test_knowledge_retrieval_v2_node.py` ›
`test_manual_user_metadata_conditions_are_resolved_and_sent_with_legacy_filters`
preloads the filter variable. Gap: run the independent retrieval node through
`WorkflowEntry.single_step_run` with `#start.department#` set to `sales`.
With only the query mapped, the retrieval double receives `start.department`
for an empty pool or the old department for a preloaded pool. Both runs succeed.
`api/tests/unit_tests/core/workflow/nodes/agent_v2/test_validators.py` ›
`test_publish_validation_rejects_cli_tool_scoped_env_conflicts_and_unauthorized_secret_refs`.
`api/tests/unit_tests/services/agent/test_composer_validator.py` ›
`test_composer_validator_rejects_invalid_shell_env_and_cli`, `test_duplicate_cli_tool_ids_rejected`.
`api/tests/unit_tests/core/workflow/nodes/agent_v2/test_validators.py` ›
`test_publish_validation_rejects_duplicate_output_names` covers the top level.
Gap: repeat the name inside one object and one array item. Reverse two different types
and vary requiredness. The same name under different parents must still work.
`api/tests/unit_tests/core/app/app_config/easy_ui_based_app/variables/test_manager.py` ›
`test_validate_empty_form_item_raises`, `test_validate_variables_rejects_trailing_newline`;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_list_queries_refuse_unknown_keys_and_cursors_knowledge_fs_would_refuse`; ruff TID251
in `make lint`.
`api/tests/e2e_tests/contracts/core/workflow/nodes/http_request/test_http_request_executor.py` ›
`test_extract_selectors_from_template_with_newline`, `test_init_params`.
`api/tests/unit_tests/core/llm_generator/output_parser/test_structured_output.py` ›
`test_parse_structured_output_ignores_json_in_reasoning_block`,
`test_parse_structured_output_keeps_literal_think_tags_after_reasoning_block`,
`test_parse_structured_output_reasoning_only_output`.
`api/tests/unit_tests/core/app/apps/advanced_chat/test_app_runner.py` ›
`test_run_applies_overridden_inputs_and_query_from_moderation`,
`test_run_returns_early_when_direct_output_via_handle_input_moderation`.
Gap: also inspect `sys.query` and the start node inputs in the pool passed to the graph.
`api/tests/unit_tests/services/workflow_generation/test_runner.py` ›
`test_rewrites_value_selector_lists`, `test_a_two_name_required_array_is_not_a_reference`.
Gap: give `test_duplicate_ids_surface_dedicated_code` a plan with valid
edges, node types and two equal IDs. Assert the duplicate diagnostic
for both `duplicate` and `bad id`. Its current plan omits IDs and edges,
so the generic schema failure occurs before the duplicate check.
Compare distinct IDs `bad-id`, `bad id` and `badid` with separate targets.
Gap: run both cases through one rename. Put the old node id first in two-element
`required` and `enum` arrays. Verify unchanged schema values and resolved two- and
three-part output selectors in the resulting graph.
Gap: validate a tool file with only a URL against the emitted schema and the receiving
model. Both must reject it. Check that a tool file with a valid reference passes both.
Gap: pass `[]`, `[null]` and a valid credential row followed by `null` through
`_ProviderConfigurationSourceCache`. Only the first should skip reloading the source.
Gap: resolve the same URL template to a valid URL and a value without a scheme.
Verify the invalid value never reaches the HTTP client.
Gap: compare `9007199254740993` with its decimal string and the preceding integer's
string through `ConditionProcessor`. Exactly one of `<`, `=` and `>` must hold for
each accepted pair. Include an integer against the threshold `"0.95"`.
`api/tests/unit_tests/core/rag/retrieval/router/test_multi_dataset_react_route.py` ›
`test_create_completion_prompt` checks both dataset descriptions.
Gap: offer two datasets to `ReactMultiDatasetRouter.invoke`. Keep the
real prompt transform. Change only the query and capture `invoke_llm`
arguments. Both completion requests currently send identical messages.
One dataset takes a shortcut that never exercises the transform.
Gap: pass each operator advertised in `api/services/knowledge/retrieval/template_prompts.py`
through the automatic filter planner for both chat and completion.
Gap: pass a blob message containing a string in place of bytes to both transformers under
`python -O`. Verify `TypeError` and no file write.
`dify-agent/tests/local/dify_agent/protocol/test_tool_call_limits.py` ›
`test_initial_reservations_revalidate_mutated_snapshot_instances`,
`dify-agent/tests/local/dify_agent/runtime/test_tool_call_limits.py` ›
`test_inherited_snapshot_keeps_original_quota_and_detached_state`.
Gap: replace an ordinal of 1 with `True` in an existing snapshot. Both boundaries
must reject it even though the mapping size and numeric equality are unchanged.
`api/tests/unit_tests/services/knowledge_fs/test_product_dto.py` ›
`test_retrieval_custom_metadata_condition_rejects_invalid_values`.
Gap: compare JSON `false`, `0` and `"0"` in the numeric filter of a complete
`KnowledgeFSRetrievalTestPayload`. Check schema validation, runtime rejection
and the type of each value that survives serialisation.
`api/tests/unit_tests/core/app/apps/agent_app/test_app_runner.py` ›
`test_trusted_knowledge_receipts_reach_chat_sources_once`.
Gap: replay its receipt through `MessageListItem` and both generated message
history decoders. They accept the nested citation but reject the projected
`doc` and `node` IDs. `WithJsonSchema` describes UUIDs without checking them.
Repeat with UUIDs to isolate the fixture issue.

### DIFY-ARCH-08 — Time is UTC, converted through the shared helpers

**Rule.** Python code MUST obtain the current time and convert datetimes through `libs.datetime_utils`
(`naive_utc_now`, `ensure_naive_utc`, `to_utc_timestamp`) and use `zoneinfo` for zones. Calling
`.timestamp()` on a naive datetime, reading the process-local clock, or using `pytz` is not
allowed. Keep the precision required by stored comparisons. `to_utc_timestamp` returns
whole seconds. For fractional epoch seconds, normalise through `ensure_naive_utc`, attach
UTC, then convert without truncating. For a database round trip, derive the expected
epoch from the original UTC instant. Computing it from a naive value in the same
process can reproduce the conversion error in the test.
Evaluate a timestamp at the event it records. For per-row defaults,
pass a factory or use a database default. Calling the clock in the column
declaration freezes the value at import time. Check construction, insertion
and updates separately (DIFY-DATA-16).
For a sharded job, resolve relative cutoffs once per plan. The window printed for
reuse MUST round-trip through the execution command with the same endpoints,
precision and boundary inclusion.
When the selected sort field also chooses the time filter, bind both to the
same timestamp. An inclusive final minute includes its last fractional second
at the precision of the stored data.

A schedule MUST retain the selected IANA zone. Both the backend and the web MUST use the
offset in effect at each execution instant. Test both occurrences of a repeated hour across
a daylight-saving transition.

**Why.** `.timestamp()` on a naive UTC value is interpreted in the server's local zone: stored
timestamps shift by the server's offset, differ between deployments, and a schedule skips or
repeats a run when clocks change.

**Evidence.**

- `031a3ee8a01` fix(api): store retry attempt timestamps as UTC in the persistence layer (#45461);
  `741699a03de` fix(api): read the MCP provider updated_at as UTC in the console response
  (#45465); `bd0367cdfec` fix(api): read the START node sys.timestamp from the UTC clock (#44847)
  — three sites of `int(dt.timestamp())` replaced by `to_utc_timestamp(dt)`.
- `e7c2c6fad5a` fix(api): write built-in document metadata in a single format (#44218) —
  document creation and metadata refresh keep fractional UTC seconds. Truncating a value
  just after a whole second would turn a strict `after` match into equality.
- `9ded0634173` chore: #7348, support query conversations by updated_at (#8047)
  chose the same column for sorting and filtering. Its inclusive upper bound
  still stopped at second 59. #46799 includes the remaining microseconds.
- `ce794335e9d` Fix/replace datetime patterns with naive utc now (#22654)
  kept the eager call in `Workflow.updated_at`. `7994144df73`
  add onupdate=func.current_timestamp() (#28014) switched to a server default
  and an SQLAlchemy update expression. The model now also has Python defaults
  for construction and insertion.
- `82186946916` fix: improve workflow run archive idempotency and batching (#38027)
  printed a fixed UTC window for rollout across days. The execution command's
  date parser rejects the emitted `+00:00` offset.
- `c987d7682e3` refactor(api): migrate service_api human input and workflow events
  controllers to session_factory (#48087) — the form expiry check strips the UTC zone
  before calling `timestamp()`. It agrees with the response even when both shift
  under a different process zone. Normal app startup sets `TZ` to UTC.
- `54ffbc7f0f6` fix(logstore): normalize workflow timestamps to naive UTC (#40947).
- `a2427050e18` fix(api): survive DST transitions when computing the next cron run (#43357);
  `2f11967e8e4` fix(api): correct DST spring-forward handling in parse_time_range (#39231).
- `2849e52b882` fix(web): save the shown timezone on new schedule trigger nodes (#43532) — the
  saved zone now matches the editor's initial selection. `1759587078d` fix(web): show the
  DST-aware UTC offset for timezones (#43627) — labels use each run's instant, so the two
  occurrences of a repeated hour have distinct offsets.
- `api/.ruff.toml` bans `pytz`; web: lint rule `dify/no-module-scope-clock`
  (`packages/tooling/lint/restrictions.ts`).

**Test case.** `api/tests/unit_tests/services/test_workflow_persistence.py` ›
`test_retry_history_records_unix_timestamps`,
`api/tests/unit_tests/services/knowledge/test_metadata_built_in_fields.py` ›
`test_build_built_in_field_values_treats_naive_datetimes_as_utc`,
`test_fractional_built_in_dates_keep_integer_second_boundary_semantics`,
`web/app/components/workflow/nodes/trigger-schedule/utils/__tests__/execution-time-label.spec.ts` ›
“labels the repeated hour by its real offset when DST ends”. Gap: check added `api/` lines for
`int($X.timestamp())` when the value comes from `naive_utc_now()`. Exercise
`api/core/app/apps/common/workflow_response_converter.py` with the same UTC instant
under two process time zones. Workflow start, node start and finish still emit different
epoch seconds depending on the process zone.
`api/tests/unit_tests/repositories/test_conversation_repository.py` ›
`test_time_filter_and_sort_use_the_same_column_and_include_end_minute`.
Gap: parse the end minute in the controller and include 59.5 and 59.999999
seconds but exclude the next minute. Vary creation and update times separately.
Gap: in `api/tests/unit_tests/controllers/service_api/app/test_human_input_form.py` ›
`test_get_reads_real_form_via_session_factory`, read the same stored form under UTC
and a non-UTC process zone. Compare both expiries to the original aware instant.
Repeat through `ExecutionExtraContentReader` with V1 and V2 in one message list.
For the same stored expiry only V1 shifts. The V1 assertion in
`api/tests/e2e_tests/containers/repositories/test_sqlalchemy_execution_extra_content_repository.py`
› `test_returns_unsubmitted_form_definition` uses the same local conversion.
`api/tests/unit_tests/models/test_workflow.py` ›
`test_workflow_creation_with_required_fields`.
Gap: in one process, advance the clock between two inserts that omit the
timestamp. Update only the first row at a third instant. Check both values
after each step. An SQLAlchemy `onupdate` does not install a database trigger.
Gap: pass both timestamps from `archive-workflow-runs-plan` directly to
`archive-workflow-runs` in `api/commands/retention.py`. Check that runs at the
start are included and runs at the end are excluded, even on a later day.

### DIFY-ARCH-09 — Decide availability in one named capability; a switched-off surface answers 404

**Rule.** Whether a capability exists for a deployment or workspace MUST be decided in the feature
policy modules (`api/services/feature_service.py`, `api/services/system_feature_service.py`) as a
named capability; other code asks for that capability and MUST NOT import `DeploymentEdition` or
compare editions. An operation that belongs exclusively to a disabled capability
MUST answer 404, including its dedicated discovery and registration endpoints.
Check the rendered error body too. Framework route suggestions MUST NOT advertise
an operation hidden by that 404.
Define availability per operation. If the contract keeps existing results readable
after new work is disabled, preserve those reads with their usual access checks.
Block every path that starts or resumes work, including retry. The web reads
deployment capabilities from the features payload and resource eligibility from
the returned item. A component MUST NOT probe an endpoint or reconstruct the policy.
Specify what an item flag covers. An advertised trial can still be unavailable to
an account that has exhausted its allowance. Check current access at execution.
A change to display settings already supplied by the server MUST preserve
the capability default unless the rollout itself is changing. When only
one field depends on that capability, verify the enclosing response with
the field enabled and disabled. Skip lookups and decoding used only to populate a
disabled field. Invalid legacy data for that field must not block the rest of the response.
On a shared write path, resolve the effective operation first. Apply the same gate
whether the request selects the feature explicitly or inherits it from saved state.
If multiple apps can initialise in one process with different capabilities, scope
registrations to each app or check the active policy when enumerating providers.

**Why.** Edition checks scattered through the code disagree with each other when a plan changes;
a route that still answers while its feature is off exposes an unsupported surface; a UI that
probes shows entry points that lead to errors.

**Evidence.**

- `api/AGENTS.md` › deployment edition guard; `scripts/check_no_new_deployment_edition.py`.
- `8a69aa2884a` fix(console): stop advertising the education plan outside Dify Cloud
  (#41898) disabled Flask-RESTX's route hints. The framework could suggest the very
  route that the gate had declined to serve.
- `fa34054254e` docs(openspec): specify the Agent Knowledge Base and add repository-wide
  architecture rules (#47737) specifies that turning off upgrades blocks start and
  retry. The same job URL still serves authorised status reads. See
  `openspec/specs/knowledge-upgrade/spec.md` and `api/services/knowledge/datasets/upgrades.py`.
- `3eaa534e992` fix: fix human input form logo replace (#37452) added
  rendering for a configured logo and enabled replacement by default.
  `93d6506443a` fix: CAN_REPLACE_LOGO should be false (#38126) restored the
  default without reverting the rendering change.
- `48f338e649a` refactor(api): extract web app runtime bootstrap (#40949) kept the
  workspace branding JSON unparsed until `can_replace_logo` allowed its use.
- `c61d33f91e3` refactor: move trial app capability out of system features (#39562)
  made `can_trial` a required boolean and batched the lookup. The server overrides
  the upstream value. `TrialAppAccessService` checks the account's usage separately.
- `f1739f12d76` fix: expose KnowledgeFS availability in workspace features (#45073) — the web had
  a server-side availability lookup of its own; the flag moved into the features payload.
- `24da932967e` fix(api): hide the Agent Knowledge Base tool when KnowledgeFS is disabled
  (#45315) gates provider registration. Clearing cached provider instances leaves the
  process-wide class registration available to subsequent apps.
- `9c82884ddbe` refactor(web): read Evaluation availability from /features directly (#46824).
- `7422bcd78b9` fix(web): hide evaluation workflow actions on Sandbox (#46825).
- `bc6f619fb2d` feat(evaluation): add a deployment feature flag (#47188) — an ordinary
  publish can retain an evaluator's kind. Disabling Evaluation blocks that publish before
  billing and skips metric queries on the shared workflow log page.

**Test case.** CI "Run No New Deployment Edition Guard";
`api/tests/unit_tests/controllers/console/knowledge_fs/test_agent_access.py` ›
`test_every_route_is_a_404_while_agent_knowledge_base_is_off`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_the_endpoint_disappears_when_the_deployment_switch_is_off`.
`api/tests/unit_tests/services/test_recommended_app_query_service.py` ›
`test_list_recommended_enriches_trial_status_in_one_bulk_query`,
`test_list_recommended_disables_upstream_trial_without_querying_trial_apps`.
`api/tests/unit_tests/repositories/test_trial_app_repository.py` ›
`test_agent_trial_requires_a_visible_existing_snapshot`,
`test_resolve_requires_both_trial_listing_and_app`.
Gap: compare a remote Agent entry with a local trial registration alone and with
a local Agent lacking a snapshot. Today `existing_ids` includes the former and
excludes the latter. Check the flag against the snapshot requirement in
`openspec/specs/explore-recommendations-and-trials/spec.md`.
`api/tests/unit_tests/test_app_factory.py` › `test_404_body_carries_no_route_suggestions`
checks a registered resource that aborts with 404 in the configured application.
`api/tests/unit_tests/extensions/test_ext_application_services.py` ›
`test_init_app_registers_knowledge_fs_tool_only_when_knowledge_fs_is_enabled`
starts each case with an empty registry. Gap: initialise three apps with the switch
off, on and off without resetting registrations. Only the second should list the tool.
`api/tests/unit_tests/services/test_evaluation_workflow_service.py` ›
`test_cloud_cannot_publish_an_unavailable_evaluation_workflow` covers both explicit and
inherited kinds. `api/tests/unit_tests/repositories/test_workflow_app_log_query_repository.py` ›
`test_get_paginated_attaches_completed_evaluation_metrics_when_enabled` checks the response.
Gap: also count metric queries for the same nonempty page with the switch off and on.
`api/tests/unit_tests/services/test_web_app_runtime_query_service.py` ›
`test_get_bootstrap_skips_legacy_custom_config_when_branding_is_not_allowed` supplies
malformed JSON. With replacement enabled the same record reaches the decoder.

`web/app/(human-input)/form/[token]/__tests__/form.spec.tsx` ›
“hides branding when removal is enabled”, “renders the configured custom branding logo”.
Gap: these tests provide the custom configuration directly. With no policy override,
load the actual default and check the site response. Enable the capability
explicitly and verify the same stored configuration reaches the form.

`api/tests/unit_tests/services/knowledge/datasets/test_upgrades.py` ›
`test_start_is_unavailable_when_knowledge_fs_is_disabled`,
`test_retry_is_unavailable_when_knowledge_fs_is_disabled`,
`test_list_recoverable_jobs_returns_only_accessible_dataset_jobs`.
Gap: with the switch off and a failed job in storage, read its status as an
authorised member, then try a different parent and a member without access.
Retry the original job and start another with valid inputs. Both writes
must return 404, leave the stored jobs unchanged and enqueue nothing.

### DIFY-ARCH-10 — Keep rows and sessions inside the persistence boundary

**Rule.** A new SQLAlchemy model inherits `models.base.TypeBase`. When migrating a model,
check relationships in both directions. `Base` and `TypeBase` share table metadata but
have separate class registries. Resolve cross-registry targets and joins through class
objects, using deferred callables for forward references.
A model holds no session access, query, cache or application behaviour. In particular,
no `@property` queries another table. An unloaded relationship with a reference id is
not evidence of a missing row. Resolve it explicitly or fail the incomplete read.
When several owner types share a table, decode stored references under the resolved
owner's scope. The name of a legacy id column cannot identify the owner type.
Verify decoding in a fresh session, where the writer's cached value is absent.
The adapter MUST receive its session factory from the composition root and materialise
records or aggregates before closing the session. A port MUST NOT expose ORM objects, lazy
relationships or sessions. Hand a worker identifiers to reload under its own scope, or plain
values for a snapshot. Inside the worker, enter any required application context before
resolving the engine or building a session from a context-bound proxy. Entering it inside
the callee is too late if its caller already resolved the proxy.
When making a session explicit, check indirect calls such as thread targets. Bind
worker dependencies at the worker boundary. A missing argument can fail before the
worker's error handler starts. Joining the thread alone cannot confirm success.
A deferred read needs a session factory that targets the same database
and works after the request ends. A factory bound to a borrowed `Connection`
cannot outlive that connection. For later edits, pass the id and intended changes to the writer.
Apply them in its transaction. A commit can expire even a read-only result. Refreshing it
before close leaves loaded fields readable, but another session ignores detached edits.
Merging the entire snapshot for a partial update can overwrite unrelated concurrent edits.
New code MUST NOT use the global `db.session` or read the tenant or
account from framework globals below the transport layer. A read-only port MUST resolve defaults
and fallbacks without creating or updating rows. Keep the effective value distinct from the
stored revision and reserve any repair for an explicit write. Derive temporary response
values such as signed links on a detached result. Preserve any explicit source value.
For a published-only view, select the admitted revision in the query and
apply disclosure policy to the detached state. Test for forbidden reads
as well as writes. Redacting the response cannot prove that the reader
skipped drafts.
After changing a model accessor, check the path the serializer actually calls. It MUST
use the prepared projection. When a derived field depends on a reported count, check,
compute and report it from the same captured count. Verify the response and the stored value after an unrelated
commit independently. Eliminating a second lookup does not protect the original row.
`no_autoflush` only defers automatic flushing. Never normalise a managed row for
display in place. A later commit can persist that change even with autoflush disabled.

**Why.** A query hidden in a property runs once per row of every list that touches it, and an
implicit session ties a model to whatever request happens to be active: the same call works in a
handler and fails, or silently holds a second connection, in a task. A read that silently
refreshes stored values can overwrite an edit when the caller next flushes.

**Evidence.**

- `docs/BACKEND_DATABASE_SCHEMA.md` › "Do not query other tables inside `@property`";
  `docs/BACKEND_ARCHITECTURE.md` › Business rules ("Below the transport layer, never read the
  tenant or account from framework globals").
- `4afc3cbd4f3` refactor(models): drop dead to_dict serializers and remaining global-session
  accessors on dataset models (#42324) removed an unused serializer that queried segment
  count up to four times per document. A change to zero after the guard could make
  division fail. Since #41729, `Document.to_dict` takes the count as an argument.
- `d7630db953d` chore: port WorkflowNodeExecutionOffload to TypeBase (#35633) moved the
  offload model before its execution owner. Deferred class references kept the join resolvable
  until #40815 moved both sides into the same registry.
- `373e90ee6d5` fix: detached model in completion thread (#1269) — objects outlived their
  request session and the worker had to reattach them. `33ea6898610` fix detached instance
  error in keyword index create thread and fix question classifier node out of index error
  (#3219) — the index worker avoided this dependency by receiving ids and reloading the dataset.
- `3f2ef247558` refactor: pass db session into service calls (#37403) (#38016) —
  the cleanup thread now resolves `db.engine` before entering `process_tenant` and
  its Flask context. The error is logged and the command still reports completion.
- `2f0c6c10bdb` refactor: thread explicit sessions through app retrieval paths (#38309)
  added a required session to `_retriever` but omitted it from the thread arguments.
  The caller saw no documents and no collected error. #38298 added a worker that
  owned its session. Today `CandidateSearch` passes dataset snapshots.
- `b5216df4fef` fix: xxx is not bound to a Session (#24966) refreshed the account before
  closing the session. `d36ce782b75` fix: update account profile (#25150) had to edit the
  managed copy. Today `api/repositories/account/repository.py` reloads the account by id.
- `ceb2e10179c` refactor: use sessionmaker().begin() in console auth controllers (#33966)
  committed on exit from account lookups. `bcd738d2e63` fix: fix orm_exc.DetachedInstanceError
  (#34904) separated the read but merged the account on password reset. Today the repository
  reloads by id and writes only the password digest and salt.
- `c74cbb68da4` fix: change write to db order (#35948) — signing a file link before commit
  persisted a temporary link as the original source. `api/services/file_service.py` now
  signs only the returned copy when the source is empty.
- `28e2682986d` refactor(models): pass session into App.app_model_config and App.workflow
  (#42190) redirected the response accessor to the masked configuration. It still edited the
  managed row. #42876 assigned the masked values to a copy in `AppResponseView`. The
  console now uses `api/services/app/response_gateway.py` to mask a detached record.
- `fc53a9fed35` refactor(models): remove implicit sessions from workflow_run and credential
  accessors (#45168) — `Provider.credential` raises on an implicit load. An explicit
  lookup of a deleted credential yields `None`.
- `4e1c01bd2ba` refactor(models): pass session into WorkflowDraftVariable value decoding
  (#43112) made the session explicit. Since #47875 the shared repository accepts a
  workspace file on a snippet or pipeline. Reloading it still looks for an App using
  the snippet or pipeline id in `WorkflowDraftVariable.app_id`.
- `580416dd10c` refactor(api): drop global db.session from PDF and Word image extraction
  (#46113), `eb2be7ff816` refactor(api): drop global db.session from RBAC init task (#45736)
  removed dependencies on the request session.
  `5507d4630bb` refactor(api): drop global db.session from workflow run trace assembly
  (#45679) loads creators before closing the assembly session. The lookup still runs
  once per trace, including each retry (DIFY-DATA-09).
- `c2df40d9dc5` refactor(api): inject the session maker into ProviderManager (#46913) —
  cache misses and writes use the injected factory. Replacing the defaults owns its
  transaction and leaves the caller's pending work untouched.
- `f8c08df4c48` fix(api): inject sessions into node output inspector and fix its live updates
  (#45613) — stream refreshes need new sessions after Flask drops the app context.
- `809bbddddcf` refactor(api): read custom API tool providers through an explicitly owned
  session (#46983) — `sessionmaker_for` retains the supplied bind. An uncached tool read
  works after an engine-bound session closes. Passing a connection and closing it first
  produces `ResourceClosedError`.
- `d21518f8fea` fix(agent): keep composer reads free of draft mutations (#42427) — preview
  resolves the applicable snapshot without creating a missing draft or rebasing a stale one.
- `ba347e507e1` refactor(agent): decouple published Composer preview from
  legacy service (#47444) selected the active published snapshot in the
  repository. The service removed private fields from a detached copy.
- `8c9e34133c6` Fix/disable autoflush in list tools (#14301) — the listing still rewrote
  managed provider ids. `c06cfcbb5ad` fix: tool provider deadlock (#24532) closed the
  lookup session before rewriting the display values.

**Test case.** `uv run --project api python scripts/check_no_new_base_model.py` (CI "Run No New
Base Model Guard"), `api/tests/unit_tests/models/test_workflow.py` ›
`test_workflow_constructor_serializes_variable_collections_and_configures_offload_relationship`,
`api/tests/unit_tests/repositories/credentials/test_query_repository.py` ›
`test_tool_lookup_returns_detached_values_without_writes_or_held_connections`,
`api/tests/unit_tests/controllers/console/app/test_workflow_node_output_inspector.py` ›
`test_stream_refreshes_nodes_after_the_app_context_is_gone`,
`test_session_factory_for_follows_the_injected_session`,
`api/tests/unit_tests/core/test_provider_manager.py` ›
`test_update_default_model_record_does_not_commit_the_callers_pending_work`,
`test_replace_default_model_records_rolls_back_when_persistence_fails`;
`api/tests/unit_tests/core/tools/custom_tool/test_provider.py` ›
`test_api_tool_provider_load_get_tools_and_get_tool`.
Gap: close the request's database resources before the first uncached lookup. Use separate
stores for the injected and default factories and check which one supplied the tools.
`api/tests/unit_tests/models/test_provider.py` ›
`test_provider_credential_is_not_loaded_implicitly`, `test_provider_credential_missing_row_reads_as_unset`,
`api/tests/unit_tests/repositories/agent/test_agent_app_composer_queries.py` ›
`test_read_composer_state_never_persists_draft_changes`,
`api/tests/unit_tests/repositories/test_app_preview_query_repository.py` ›
`test_preview_does_not_expose_unpublished_edits`,
`test_preview_requires_published_revision_of_active_snapshot`,
`api/tests/unit_tests/repositories/account/test_repository.py` ›
`test_update_profile_persists_multiple_fields`, `test_account_repository_updates_password`,
`api/tests/unit_tests/services/test_file_service.py` ›
`test_upload_file_publishes_detached_metadata_after_blob_write`,
`test_upload_file_preserves_explicit_source_url`,
`api/tests/unit_tests/services/test_app_service.py` ›
`test_masking_persistent_agent_config_does_not_change_database`,
`api/tests/e2e_tests/containers/controllers/console/app/test_app_detail_config_integrity.py` ›
`test_put_app_detail_preserves_agent_tool_secret_after_commit`,
`api/tests/unit_tests/fields/test_document_fields.py` ›
`test_document_detail_serializes_after_session_closes`. Gap: extend the baseline guard to reject
new global `db.session` uses.
`api/tests/unit_tests/models/test_dataset.py` › `test_document_average_segment_length`,
`test_document_average_segment_length_zero`. Gap: remove the segments after preparing
the batch. Check that formatting the captured count and average issues no new SQL.
Gap: `api/tests/unit_tests/services/test_clear_free_plan_tenant_expired_logs.py` ›
`test_process_with_tenant_ids_filters_by_plan_and_logs_errors` uses a synchronous executor
and a plain engine. Repeat with a real thread and Flask-bound database. Verify the first
tenant query runs and each eligible tenant's outcome is observable. Check peak checkouts
while entering the first batch (DIFY-DATA-03).
`api/tests/unit_tests/core/workflow/nodes/knowledge_retrieval/test_retrieval.py` ›
`test_retriever_thread_exception_emits_skip_event_when_requested`.
Gap: call `search_multiple` through both thread levels. Verify the provider was
called, the hit or intentional skip was delivered and no uncaught thread error
escaped. Distinguish a skipped dataset from a failed query (DIFY-EXT-06).
`api/tests/unit_tests/repositories/workflow/test_draft_variable_repository.py` ›
`test_update_accepts_an_uploaded_file_of_the_workspace_for_an_owner_that_is_not_an_app`
checks the update result. Gap: read the file back through detail and node listing for
an app, a snippet and a pipeline. Compare canonical file ids after the write session closes.
Gap: rename an account in a separate transaction between lookup and password reset.
Verify both changes in a fresh session.
Gap: list tools with a legacy provider id, commit an unrelated edit and re-read the
provider in a fresh session. Verify that only the display value was normalised.

### DIFY-ARCH-11 — Give a business invariant one owner and supply it with explicit facts

**Rule.** When extracting a domain decision, put it on the entity or value it governs, or in
a pure policy if it has no natural owner. The application service MUST obtain facts such as
membership, time and generated ids and arrange effects through its ports. The domain MUST NOT
perform I/O, even through an injected callback. If the decision must run under a lock, invoke
the same domain behaviour inside the repository's protected write (DIFY-DATA-05).
State when facts owned elsewhere must be valid. A lock on the aggregate cannot freeze
membership or other inputs read earlier. Recheck them at the decision that requires them.
When consolidating commands, preserve each caller’s authorised scope. The actor who may
change a record need not be the actor who created it. Pass the scope from the admitting
service, never from an untrusted request flag.
For a command that can create or update, use the completed write's outcome to trigger
creation-only effects. An id can also identify an overwrite or a pending operation.
Apply the same decision after a deferred confirmation.

**Why.** A second implementation can admit a transition the first refused. A decision that
sends a notification itself can announce a change that later rolls back.

**Evidence.**

- `docs/BACKEND_ARCHITECTURE.md` › Domain model and purity, Adapters and Composition root.
- `aa11e7a73a5` refactor(api): pilot an aggregate for workflow comments (#44307) — the aggregate
  enforces creator-only edits and preserves the first resolution. It records new mentions, and
  the service looks up recipients again after commit. A mention can remain stored when
  the user has left the workspace. The queue receives the address selected at that lookup.
- `ffee6f3288e` fix: admin feedback uses the same method create_feedback (#22580) — the
  shared lookup required the reviewer to have authored the message. `7286b4ad061` fix(api):
  resolve "Message not exists" error in admin feedback creation (#23232) reversed that change.
  `MessageFeedbackService` now selects app-wide or actor-only access before the shared write.
- `89cdc0c7a9c` fix(api): keep web app access mode when importing DSL over an existing app
  (#44700) — immediate and confirmed imports now initialise access only for completed
  creations. Overwriting an app preserves its access settings.
- `29e1831e287` refactor(api): rebuild website crawl as a domain slice (#47798) — a job reference
  includes the provider instance, so identical job ids from different endpoints stay distinct.
  An endpoint comparison needs no network client.

**Test case.** `api/.importlinter` › `domain-boundary`,
`api/tests/unit_tests/domain/workflow_comments/test_workflow_comment_agg.py` ›
`test_any_member_resolves_and_the_first_resolution_is_kept`, `test_pulled_events_are_handed_out_once`.
`api/tests/unit_tests/repositories/app/test_workflow_comment_repository.py` ›
`test_mentioning_a_user_again_does_not_email_twice`.
Gap: remove a member after lookup but before editing. Check the stored mention and
queued recipients separately. Restore membership and compare a repeat edit with a new reply.
`api/tests/unit_tests/domain/website_crawl/test_job_ref.py` ›
`test_same_job_id_on_another_endpoint_is_another_job`,
`api/tests/unit_tests/services/test_message_feedback_service.py` ›
`test_admin_feedback_is_app_wide_and_preserves_the_original_reviewer`,
`test_admin_scope_still_checks_the_message_app`,
`test_user_and_admin_feedback_coexist_and_are_revoked_independently`,
`api/tests/unit_tests/controllers/console/app/test_app_import.py` ›
`test_ordinary_package_import_keeps_access_mode_on_overwrite`,
`api/tests/unit_tests/services/test_app_dsl_service.py` ›
`test_confirmed_import_reports_creation_only_for_new_apps`.

### DIFY-ARCH-12 — Preserve the meaning of persisted data when a format evolves

**Rule.** Code that executes a saved definition MUST select the interpretation that applied when
it was saved. Use the same discriminator or normaliser for validation and execution.
Apply a new creation default where a new definition is built. When editing an existing
one, preserve both an explicit choice and the historical meaning of an omitted field.
When a factory revalidates a saved configuration, check the final consumer. Preserve
an explicit switch separately from the effective setting derived from its dependencies.
If an editor retains the value of a disabled option, vary that value with the switch off.
Check that every consumer applies the same documented policy.
Decode each supported layer of serialisation once. A compatibility reader MUST preserve
the canonical parser's rejection of malformed values. Once a reserved marker identifies
the format, a malformed identity MUST NOT fall back to a legacy id. Ignore a malformed
optional hint only if a valid identity remains sufficient to resolve the record.
If an old field already has a different meaning, introduce an unambiguous marker for the new
variant. When implementations share a type and version, dispatch by the full identity.
A package move can change automatic registration priority. Verify that loading either
implementation first selects the same class and validation schema for each variant.
Assign persisted numeric enum values explicitly. Test each historical value and
omission separately. A fallback for one value can collide with another valid choice.
Preserve a fixture from before the change and assert its result alongside the new one.
For a saved snapshot, test the storage decoder before the response mapper. Tolerating
extra keys does not supply a renamed required field. When a transition updates only
status, verify that the original JSON retains fields unknown to the current reader.
If an immutability check compares serialised text, preserve the encoding of
unchanged snapshots or migrate the comparison. A new optional field can make
a valid snapshot readable but prevent its next status update.
For a branching node, check both the reported condition and the outgoing edge selected.
When retiring a format, convert stored values before requiring the new representation
(DIFY-DATA-16). While aliases coexist, test lookup by value as well as loading by id. A read
converter runs after SQL filtering. Check the raw value written through each supported input
so that accepting an alias cannot reintroduce it after backfill. Reload the canonical
response in the editor. An operator MUST keep its meaning and its operand count
when a user runs the saved definition without editing it.
For read-time upgrades, prefer an exact match. Only convert a known predecessor within
its owner scope. Sharing a lookup key with a different type does not make that type legacy.
Before replacing one lookup with a batch, compare the existing ids reused and the rows
retyped, even when the batch contains just one id.
When a reference names a specific key, query that key alone. A UUID can also be an alias.
For untagged legacy references, use the same owner-scoped precedence in preview, export
and execution. An unordered `OR` query cannot guarantee which matching row wins.
Check collisions across keys too. A unique id can equal another entry's name.
Distinguish the author’s id, the storage key and the runtime selector. When they
differ, reconcile stored state with the active definition before binding names. Define how renames and name reuse affect
existing values. Query order MUST NOT choose which saved value a selector reads.
Persist stable keys for resumed work. Rebuild any process-local index from
those keys after loading. Check lookup through the original selector in a
fresh process, including when the persisted value itself looks correct.
When combining records under old and new names, count each source row once. Build
the result separately because two names can already point to the same list.
When queries search serialised text, check the search results after creation,
update and replay. Two encodings can decode to the same object and match different keywords.
Wire format translation is covered by DIFY-EXT-10.

**Why.** A saved definition can still parse successfully while taking the wrong branch, running
a different implementation or silently skipping a write.

**Evidence.**

- `5a3e09518c8` feat: add if elif (#6094) could report true but route the legacy
  condition to the false edge. `0e82072323f` Fix if_else node compatibility with historical
  workflows. (#6186) restored the branch id. Graphon treats missing or null `cases` as
  legacy. An explicit empty list selects only the false edge.
- `02fdc5e2a47` fix: Variable Assigner node silently fails for legacy V1 data format (#28867) —
  the factory consulted the stored version before selecting the latest implementation.
- `edf4a1b652a` `feat: add reasoning format processing to LLMNode for <think> tag handling (#23313)`
  kept tagged text when `reasoning_format` was missing. The workflow generator now sets
  `separated` on new LLM nodes when no format was supplied.
- `458fab1c489` fix: fix structured_output_enabled miss in second validate (#35747) —
  a second validation lost the structured output switch. Today Graphon accepts the old
  key and stores `structured_output_switch_on`. The effective setting also requires
  a non-null `structured_output` configuration.
- `dcdec98c8e1` feat: agent node add memory (#15976) — the shared editor retains the
  window size when the window limit is off. The classic Agent still passes that size to
  history retrieval. The LLM chat path ignores it.
- `68609e1b093` feat(evaluation): add Evaluation workspaces and execution (#46141) —
  the editor saves `is null` and `is not null` as `null` and `not null`. On reload,
  `normalizeConditionItem` substitutes `≥` for both on numeric metrics, leaving the
  threshold missing. Save checks for an incomplete condition. Run can still send it.
- `8e45753c685` fix:restore correct numeric values for ParamsAutoGenerated (#27252) —
  `auto()` shifted manual and automatic from 0/1 to 1/2. Accepting 0 as an extra manual
  value still misread stored 1 as manual. Restoring the original codes fixed both.
- `5a0ad4ecd9d` fix: normalize json_schema from string to dict in VariableEntity (#36777)
  parsed a stored schema before validation. Today `VariableEntity` itself parses strings.
  Passing through `WorkflowVariablesConfigManager.convert` first admits a double-encoded
  schema or a schema containing `NaN` that the model alone rejects.
- `134a433a581` fix(api): fall back to the raw reference for non-object file reference
  payloads (#45088) interpreted a malformed tagged reference as an id. `5d50d5fe8d9`
  refactor(api): isolate knowledge retrieval application boundaries (#44483) kept
  untagged ids readable and rejected invalid tagged identities. A bad `storage_key`
  still leaves a valid `record_id` usable.
- `7b19f9d65b9` fix(hitl): restore form API compatibility and harden IM workflows (#46548)
  — kept `default_value` in console and web responses while changing the stored
  field to `resolved_default_value`. Older paragraph and select snapshots fail on read,
  before the response mapper runs.
- `64587eae432` fix(workflow): preserve historical Agent node compatibility (#40859) — historical
  nodes already used version 2 for a parameter format. An explicit kind distinguishes the new
  runtime in both validation and dispatch.
- `c917838f9c8` refactor: move workflow package to dify_graph (#32844) updated the
  module prefix that gave production nodes priority. Graphon 0.9 gives that priority
  only to `graphon.nodes.*`. `c59819110e4` feat(api): implement BYOA external agent backend
  (DIFY-3025) (#45918) added a second `agent` version 2 outside that prefix.
  Loading the external class first makes the factory
  validate `dify_agent` against the external schema. The default API and Celery
  entry points load the Dify class first.
- `c2043d0f6de` fix: allow API to access conversations created before upgrade to 1.10.0
  (#28462) — the fallback retyped a user with the same session id. Today,
  `AppScopedEndUserService` excludes AppDeploy users to preserve ownership of their files.
  `ce2eaab9f73` refactor(api): move app-scoped end users behind application services
  (#41398) kept different lookup policies. A single OpenAPI request can reuse a
  browser row. Batch provisioning matches the requested type and creates a new row.
- `41fb484491c` fix(api): tolerate legacy `service_api` end-user type on load (#38271) —
  both spellings loaded as `SERVICE_API`, but equality on `service-api` missed the old rows.
  `8bdf01be3b0` refactor(api): remove legacy end user type fallback (#39662) restored strict
  reads after the migration to the canonical spelling.
- `dbeebfc15d1` refactor: reduce ambiguity in mcp queries (#42395) separated server
  identifiers from primary keys. `52b15b8824c` test(tools): exercise MCP provider lookups
  with SQLite (#44981) showed that a legacy reference prefers a local primary key, while
  a foreign primary key leaves the local server identifier eligible.
- `6cfd96ccd6d` feat: agent slash menu backend (#37331) kept legacy CLI names
  alongside stable ids. Prompt expansion accepts the first entry matching either.
- `6900b081348` fix: sync missing conversation variables for existing conversations
  (#23649) — variables missing by id received defaults. Today the runner still loads prior
  variables by storage id, while the pool binds by name. Reusing a name under a different
  UUID can bind either value depending on row order.
- `2c1ab4879f1` refactor(api): Separate SegmentType for Integer/Float to Enable
  Pydantic Serialization (#22025) tested snapshots in one interpreter. The pool
  persisted Python hashes of selector suffixes. `577062b93ae` refactor: simplify
  variable pool key structure and improve type safety (#23732) keyed each entry
  by node and variable name.
- `d86435ee1e6` fix(workflow): coerce non-uuid variable ids and warn on skipped
  branches (#42750) derives the storage UUID from the name for non-UUID ids.
  A rename can then create a second row with the same author id. Replacing only
  that id can leave the old payload in place.
- `6f6ba2f025a` fix(api): enhance provider model records handling for missing langgenius
  providers (#16089) and `0a0ae16bd64` fix: old custom model not display credential name
  (#25112) extended lists in place. In `ProviderManager.get_configurations`, a short-name
  model can extend its own list, and reusing the same catalogue can repeat credentials.
- `d37168bf8f0` feat(api): resolve end-user connections in tool runtime (#44553)
  on `linw/snp-911-end-user-auth` compared stored and incoming connection choices
  as JSON strings. #45593 omitted the new `workspace` key when null.
  Mainline #47362 kept both behaviours.
- `fd6c7a40f35` fix: fix store chinese as unicode, let search failed (#37446) — creating a
  workflow run through the task retained literal Chinese characters. Task updates and
  synchronous writes through `SQLAlchemyWorkflowExecutionRepository` still escape
  them. Escaping SQL wildcards alone cannot match the original text in those rows.

**Test case.** `api/tests/unit_tests/core/workflow/test_node_factory.py` ›
`test_uses_version_specific_class_when_available`,
`test_create_node_passes_canonical_llm_data_to_constructor`,
`test_create_node_preserves_structured_output_switch_after_graphon_constructor`.
`api/tests/unit_tests/repositories/test_run_connection_context.py` ›
`test_run_choices_survive_updates_and_legacy_payloads`.
Gap: pause a run with the prior encoding through the repository and the task.
Both accept it. Adding an explicit null `workspace` or changing key order
leaves the decoded model equal but blocks both updates.
`api/tests/unit_tests/services/workflow_generation/test_runner.py` ›
`test_llm_reasoning_default_applies_only_to_new_nodes` crosses add, keep and update
with both formats and omission, then checks the text seen downstream.
`api/tests/unit_tests/core/workflow/test_graph_normalizers.py` ›
`test_a_legacy_if_else_without_cases_declares_true_and_false_like_graphon_routes_it`,
`test_an_explicitly_empty_cases_list_is_not_the_legacy_shape`. Gap: run each shape with
matching and nonmatching inputs and compare the actual edge with the declared handles.
`api/tests/unit_tests/core/memory/test_token_buffer_memory.py` ›
`test_message_limit_is_applied_to_executable_query` covers the query itself.
Gap: with four linked turns and a sufficient token budget, compare the prompts built by
`AgentRuntimeSupport.build_parameters` and LLM chat for retained sizes one and two.
Keep memory on and test each size with the window limit both on and off.
`api/tests/unit_tests/core/workflow/nodes/agent_v2/test_validators.py` ›
`test_historical_agent_version_two_is_not_validated_as_dify_agent`.
`api/tests/unit_tests/repositories/human_input_v2/test_form_repository.py` ›
`test_state_transitions_preserve_original_snapshot_and_audit_json`.
Gap: also load forms compiled with the 1.19.0 v2 model, available behind a
default-off web flag. A Markdown-only form loads. A paragraph with a constant
default and a select with a null default each fail on the missing field.
Repeat with the current compiler and verify both public defaults.
Gap: run `api/tests/unit_tests/adapters/external_agents/test_workflow_node.py` ›
`test_external_kind_never_falls_back_to_v1_and_unknown_kind_is_rejected` and
`api/tests/unit_tests/core/workflow/test_node_factory.py` ›
`test_real_scoped_child_graph_keeps_root_agent_parallel_session_lineage` in both
collection orders, starting a fresh process for each. The latter fails when collected second.
`api/tests/unit_tests/core/app/layers/test_pause_state_persist_layer.py` ›
`test_resumption_scopes_legacy_wait_migration_to_known_versions`,
`api/tests/unit_tests/services/test_app_scoped_end_user_service.py` ›
`test_get_or_create_prioritizes_matching_type_in_service`,
`test_get_or_create_never_retypes_an_app_deploy_end_user`.
Gap: seed the same unlinked browser session in two databases. Request `OPENAPI`
through the single and one-app batch methods respectively. Compare persisted ids
and types. Repeat with an existing OpenAPI row and an AppDeploy row. See also
`api/tests/unit_tests/models/test_enums.py` › `test_end_user_type_rejects_legacy_service_api_value`.
`api/tests/unit_tests/core/app/app_config/workflow_ui_based_app/variables/test_manager.py` ›
`test_convert_normalizes_json_schema_string_to_dict`,
`test_convert_normalizes_json_schema_invalid_string_passthrough`.
`api/tests/unit_tests/core/workflow/test_file_reference.py` ›
`test_malformed_canonical_references_do_not_resolve_file_identity`,
`test_historical_raw_id_remains_compatible`,
`test_historical_invalid_storage_key_does_not_hide_valid_record_id`.
`api/tests/unit_tests/core/app/apps/advanced_chat/test_app_runner.py` ›
`test_missing_conversation_variables_are_added`, `test_non_uuid_conversation_variable_is_created_once`.
Gap: rename a variable without changing its UUID, then reuse the old name with a new UUID.
Repeat with non-UUID ids. Compare storage keys, payload ids and the values resolved
by each name in an existing conversation, in both row orders.
`api/tests/unit_tests/core/app/apps/test_workflow_app_runner.py` ›
`test_editor_default_edge_reaches_end_after_external_pause_and_resume`.
Gap: write a snapshot containing `node.answer = 7` with `PYTHONHASHSEED=1`
and read in separate processes with seeds 1 and 2. At #22025 both pools held
7 but only the first lookup found it. Both lookups succeed at #23732 and
with today's `RuntimeState.from_snapshot`.
`api/tests/unit_tests/services/tools/test_mcp_tools_manage_service.py` ›
`test_persisted_reference_uuid_prefers_primary_key`,
`test_persisted_reference_uuid_falls_back_to_identifier`.
Gap: set one provider's id to another's server identifier in the same workspace.
Reverse the scan order. The migration wizard in `api/commands/data_migration.py`
can select a different provider from the exporter for the same saved reference.
`api/tests/unit_tests/services/agent/test_prompt_mentions.py` ›
`test_soul_resolver_cli_tool_resolves_by_id_and_keeps_name_alias`.
Gap: give one CLI tool the name `ct-1` and another the id `ct-1`. Both orders
pass save validation but expand the same mention to different names.
Gap: compare direct model validation with workflow loading for a double-encoded
object, the string `"null"` and `{"default": NaN}`. Both paths should reject all three.
`web/app/components/evaluation/__tests__/store-utils.spec.ts` ›
"restores saved dataset conditions for editing" covers numeric thresholds.
Gap: save `is not null` on a numeric metric, reload the API response and run again.
Check that both requests preserve the operator and pass on a score of 0.25.
Gap: load one Agent tool parameter with `auto` set to 0, 1 and absent. Only 0 should
supply the saved manual value, even when that value is zero.
Gap: seed both spellings, run the end-user type migration and verify that a typed equality
query finds both ids. Check that no supported writer can store the old spelling again.
Gap: build two configurations from one catalogue with a short-name model and credentials
under both names. Each build should return one model and each credential id once.
Gap: put a Chinese keyword only in the output. Save twice through the task and
separately through the synchronous repository. Verify that log search and export find
each run after each write. Include literal `%` and `_` with near misses.
