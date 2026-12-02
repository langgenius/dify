# Proxy and contract

Scope: the Dify side of the KnowledgeFS boundary — `api/services/knowledge_fs/` (product
operations, DTOs, remote clients, data facade), `api/services/knowledge_fs_capability.py`,
`api/controllers/console/knowledge_fs/`, the pinned contract in `api/knowledge-fs-contract/` with
`api/knowledge-fs-contract.lock.json`, `api/dev/generate_knowledge_fs_contract.py`, and the
generated console contracts (`api/openapi/markdown/console-openapi.md`,
`packages/contracts/generated/api/console/knowledge-fs/`).

Dify owns identity, permissions, capability tokens and the shape of its Console API. KnowledgeFS
owns every knowledge-domain decision. The rules below keep that line where it is.

## Rules

### DKB-PROXY-01 — Reach KnowledgeFS only through a registered product operation

**Rule.** Every call to KnowledgeFS MUST be an entry of the product-operation manifest
(`KnowledgeFSProductOperation` in `services/knowledge_fs/product_operations.py`): method, upstream
path, capability operation id, product permission, resource resolver, transport and byte limits.
A new upstream endpoint is added by registering the operation and adding a typed method on the
remote client and the data facade. Code MUST NOT forward a caller-supplied path, method or body to
KnowledgeFS, and an operation without an executable capability entry MUST fail before a token is
issued or any I/O happens (it stays an explicit gap in `knowledge-fs-product-operation-gaps.json`).

**Why.** A raw pass-through lets a Console user reach upstream endpoints nobody reviewed, with a
capability token minted for them; an unregistered operation that "just works" has no permission,
no size limit and no contract check.

**Evidence.**
- `43d725a1ce1` feat(dataset): proxy KnowledgeFS Console requests (#39158) — the first version was
  a generic proxy (`controllers/console/knowledge_fs_proxy.py` and
  `services/knowledge_fs_proxy.py`).
- `6a08c082a7d` chore: remove KnowledgeFS and New Knowledge from main (#44163) — the proxy
  controller (419 lines by then) left with the removal; after `fd2db631842` feat: KnowledgeFS and
  New Knowledge (#44165) the tree has the typed manifest and no proxy module.
- `services/knowledge_fs/product_operations.py` module docstring: "Declared operations without an
  executable transport remain explicit gaps and fail before token issuance or external I/O."

**Test case.** `api/tests/unit_tests/services/knowledge_fs/test_product_operations.py` ›
`test_unregistered_product_operations_fail_closed`,
`test_ready_product_operations_exactly_match_capability_method_path_and_action`,
`test_manifest_gaps_remain_explicit_and_stable`;
`api/tests/unit_tests/dev/test_generate_knowledge_fs_contract.py` ›
`test_raw_console_proxy_registry_is_removed`,
`test_product_operation_manifest_must_cover_ready_and_gap_runtime_registry`.

### DKB-PROXY-02 — Relay an upstream failure as its validated public failure object, never as exception text

**Rule.** When KnowledgeFS refuses or fails, Dify MUST pass on only what
`KnowledgeFSPublicFailureResponse` validates from the response's `failure` object (code, category,
action, parameters, reference), with the message taken from the model's safe-copy tables. The
Console error carries it as `details` (and, for older clients, the same object as `failure`).
Dify MUST NOT build a user-facing message from `str(exc)`, an upstream diagnostic message, or a
status code alone, and MUST NOT drop the failure object on the way to the controller.

**Why.** Without the object the settings page could only say "request rejected" when a model
change was refused for a reason the user could act on; with raw upstream text, internal detail
(hosts, SQL, model provider errors) reaches the browser.

**Evidence.**
- `03fe4879a43` fix(knowledge-fs): preserve model settings failure details (#44971) — the failure
  was dumped under `failure` only and was not part of the documented error shape; the fix
  declares `details_model = KnowledgeFSPublicFailureResponse` and writes `details`.
- `3f72db6c4be` fix(knowledge): show precise document failure reasons and stages (#45128) —
  extends the public failure contract so a failed document names its stage and reason.
- `services/knowledge_fs/product_remote_http.py` › `_public_failure_from_response`;
  `controllers/console/knowledge_fs/error.py` › `_KnowledgeFSFailureHTTPError`;
  `services/knowledge_agent/mcp_server.py` › `_upstream_message` (fixed sentences per error class
  for agents).

**Test case.** `api/tests/unit_tests/services/knowledge_fs/test_product_remote_http.py` ›
`test_json_remote_masks_unregistered_upstream_failure_metadata`,
`test_json_remote_replaces_registered_failure_messages_with_safe_bff_copy`,
`test_json_remote_preserves_quota_failures`;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_resources.py` ›
`test_console_settings_conflict_exposes_documented_failure_details`,
`test_console_request_rejection_preserves_safe_failure_metadata`.

### DKB-PROXY-03 — Keep knowledge-domain work in KnowledgeFS; Dify does not compose it from several upstream calls

**Rule.** An action that changes knowledge content or review state MUST be one upstream operation
that KnowledgeFS executes. Dify MUST NOT implement it as "read from upstream, transform in
Python, write back". If the upstream operation does not exist, add it in KnowledgeFS first, then
register it (DKB-PROXY-01) and pin the contract (DKB-PROXY-04).

**Why.** A Dify-side composition has no upstream transaction, sees only what the Console API
exposes, and silently works for a subset of cases: the first "adopt one side of a conflict" only
worked for Markdown and plain-text documents and re-uploaded the whole source as a new revision.

**Evidence.**
- `2127e0f308a` feat(tidy): resolve a conflict by adopting one side and rewriting the other
  document — added `services/knowledge_fs/tidy_rewrite.py` (128 lines) and a Console
  `…/rewrite` endpoint that read the stored source, substituted the passage and uploaded a
  revision.
- `6e049b1ad51` feat(tidy): adopt one side of a conflict by patching the other document's indexed
  passage — deleted that module, its endpoint and their tests one day later; the action became
  `adopt` on the existing Tidy action operation, executed by KnowledgeFS for any document type.
- `controllers/console/knowledge_fs/tidy.py` module docstring: "all domain work remains in
  KnowledgeFS".

**Test case.** `api/tests/unit_tests/services/knowledge_fs/test_tidy_dto.py` ›
`test_adopting_a_side_requires_the_kept_document_and_the_new_wording`;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_an_action_is_applied_to_the_finding_in_the_path`. Gap: no structural check; a reviewer
rejects a Console handler that calls more than one facade method to perform one user action.

### DKB-PROXY-04 — Pin the upstream contract and its lock in the same change that uses it

**Rule.** A change that relies on new or changed KnowledgeFS behaviour MUST update, together:
`api/knowledge-fs-contract/knowledge-fs.openapi.json`, `source-provenance.json`, the operation
manifests and `api/knowledge-fs-contract.lock.json`, produced by
`generate_knowledge_fs_contract.py --update-lock --knowledge-fs-root <clean committed checkout>`.
The commit message names the pinned upstream commit. The artifacts MUST NOT be edited by hand and
MUST NOT be exported from an uncommitted upstream tree.

**Why.** Dify CI does not clone KnowledgeFS: the pin is the only description of the boundary it
can check. A lock that lags the code means the declared operations, capability profile or signed
test vector no longer match what is deployed, and the mismatch shows up as 4xx/5xx in production.

**Evidence.**
- `aeb882288dd` (pins `3864e58`), `e7e8dde32fb` (pins `3d3d05b`), `1e3f770acea` chore(knowledge-fs):
  pin the KnowledgeFS contract to e4a4b36 — three re-pins in one day of review fixes; each
  behaviour change upstream needed its own pin.
- `3f72db6c4be` fix(knowledge): show precise document failure reasons and stages (#45128) — the
  failure-reason fix carried the contract, provenance and lock in the same commit.
- `api/knowledge-fs-contract/README.md` — "Review and commit the artifacts, provenance, operation
  manifests, and lock together."

**Test case.** `uv run --project api python api/dev/generate_knowledge_fs_contract.py --check`
(run twice in `.github/workflows/knowledge-fs-ci.yml`: "Verify pinned KnowledgeFS contract",
"Verify Dify KnowledgeFS contract");
`api/tests/unit_tests/dev/test_generate_knowledge_fs_contract.py` ›
`test_contract_cli_updates_checks_and_detects_openapi_drift`,
`test_contract_update_rejects_uncommitted_source`,
`test_capability_v2_contract_rejects_cross_language_security_drift`.

### DKB-PROXY-05 — Give every operation the permission of what it does, and check it as the caller

**Rule.** Each product operation MUST carry the product permission of its effect (read, edit,
document write, query, …), which maps to exactly one legacy `dataset_*` RBAC permission through
`RBAC_PERMISSION_BY_PRODUCT_PERMISSION`. Mutations of Tidy settings and findings need edit;
reading evidence needs read. The facade call runs as the member (tenant, account, control space),
and an interactive capability is issued per call after the member's current permission is checked.
A new consumer of spaces (apps, workflows, agents) MUST go through the same resolution rather than
its own ownership test.

**Why.** A wrong mapping either lets a reader change review state or, as happened, locks out
members who were given a space through sharing because a consumer checked ownership instead.

**Evidence.**
- `b5d3f5600f4` fix(knowledge-fs): allow shared members to use spaces in apps (#44866) — binding
  a space to an app demanded more than the action needs; the fix states the rule in
  `app_binding_management.py`: "App authors need read/query access to the spaces, not permission
  to change their sharing settings."
- `services/knowledge_fs/product_operations.py` › `KnowledgeFSProductPermission`,
  `RBAC_PERMISSION_BY_PRODUCT_PERMISSION`.

**Test case.** `test_product_operations.py` ›
`test_every_operation_carries_the_legacy_dataset_permission_of_its_capability`;
`test_tidy_dto.py` › `test_tidy_mutations_require_space_edit_permission`,
`test_tidy_evidence_requires_space_read_permission`;
`api/tests/unit_tests/services/knowledge_fs/test_app_binding_management.py`.

### DKB-PROXY-06 — Request models refuse unknown fields and repeat the upstream constraints

**Rule.** Every request payload and query model at the Console and MCP boundary MUST set
`extra="forbid"` and MUST repeat the constraints of the upstream query it builds (lengths,
patterns such as the 64-hex Tidy cursor, ranges, path grammar). Input that KnowledgeFS would
refuse is answered 400 (Console) or as an `Invalid arguments:` tool error (MCP) before any
upstream call. A query a tool builds after its own validation still goes through `_downstream()`
so a late refusal is the caller's mistake, not an outage.

**Why.** A typo in a query parameter was silently ignored and returned an unfiltered list; a
malformed cursor travelled upstream, came back as a rejection and was reported to the agent as
"the knowledge service is temporarily unavailable", inviting retries of a request that can never
succeed.

**Evidence.**
- `56b627899eb` fix(knowledge-fs): address low-severity review findings — "MCP: arguments carry
  the downstream constraints, so a bad cursor is an invalid argument rather than an outage";
  "Tidy query models forbid unknown parameters".
- `aeb882288dd` — MCP argument models lost `populate_by_name=True`; only the documented alias is
  accepted (see DKB-SEC-01 for the security side).
- `services/knowledge_agent/mcp_server.py` › `_Args`, `_downstream`;
  `services/knowledge_fs/tidy_dto.py` › `KnowledgeFSTidyFindingQuery`.

**Test case.** `test_tidy_dto.py` ›
`test_list_queries_refuse_unknown_keys_and_cursors_knowledge_fs_would_refuse`;
`controllers/console/knowledge_fs/test_tidy.py` ›
`test_unknown_parameters_and_malformed_cursors_are_a_400_and_nothing_is_forwarded`;
`api/tests/unit_tests/services/knowledge_agent/test_mcp_tool_contract.py` ›
`test_arguments_the_knowledge_service_would_refuse_are_invalid_arguments_not_an_outage`,
`test_a_query_refused_after_the_tool_model_accepted_it_is_still_a_readable_argument_error`.

### DKB-PROXY-07 — Declare a set of string values once, as a StrEnum

**Rule.** A field with two or more allowed string values MUST be typed with a `StrEnum` defined
once (for Tidy: `TidyFindingKind`, `TidyFindingStatus`, `TidyScanState`, `TidyActionName` in
`tidy_dto.py`) and imported wherever the value is used, including MCP argument models. The wire
values stay the plain strings. The enum carries no docstring (pydantic would publish it as the
schema description). `Literal["a", "b"]` and repeated bare strings are not allowed; a single-value
`Literal["tag"]` for a tagged union is.

**Why.** With literals repeated per model, adding a status upstream updated one list and not the
others; the generated console schema also inlined anonymous unions, so the web could not key a
registry on a named type (DKB-UI-08).

**Evidence.**
- `33fe3ac7ac3` fix(knowledge-fs): satisfy the repository style guards and cover the agent-access
  backend — "Multi-value string Literals become StrEnums (same wire values); console schemas now
  refer to named enums. Contracts and OpenAPI markdown regenerated."
- `api/AGENTS.md` › Typing Best Practises.

**Test case.** `uv run --project api python scripts/check_no_new_multi_string_literal.py`
(CI: "Run No New Multi String Literal Guard"); `test_tidy_dto.py` ›
`test_the_enumerated_values_stay_plain_strings_on_the_wire_and_in_the_schema`.

### DKB-PROXY-08 — Generate every advertised schema from the model that validates the input

**Rule.** A schema shown to a client (the MCP `inputSchema` of a tool, the Console OpenAPI schema
of a payload) MUST be derived from the pydantic model that validates that input
(`input_schema_for(tool.args)`; `register_schema_models`). Hand-written schema dictionaries are
not allowed. The set of advertised tools and the handler table MUST be the same set, with
dispatch through an explicit table.

**Why.** Two descriptions of the same arguments drift: the advertised schema promised names and
ranges that validation did not enforce (and the reverse), so agents sent calls that failed, and a
second accepted spelling went unnoticed (DKB-SEC-01).

**Evidence.**
- `aeb882288dd` — eleven hand-written `_schema({...}, [...])` blocks removed; "Tool input schemas
  are generated from the argument models."
- `33fe3ac7ac3` — `getattr(self, f"_tool_{tool.name}")` replaced by the `_handlers()` table.

**Test case.** `test_mcp_tool_contract.py` ›
`test_the_advertised_schema_is_the_one_derived_from_the_arguments_model`,
`test_advertised_schemas_and_validation_agree_on_names_and_literals`,
`test_the_advertised_schema_carries_the_constraints_of_the_queries_the_tools_build`,
`test_every_advertised_tool_has_a_handler_and_no_handler_is_unadvertised`.

### DKB-PROXY-09 — Regenerate the console contracts with the DTO change, and never edit them by hand

**Rule.** A change to a Console request or response model MUST include, in the same commit, the
regenerated `api/openapi/markdown/console-openapi.md` and
`packages/contracts/generated/api/console/knowledge-fs/{types,zod,orpc,errors}.gen.ts`. The web
consumes only these generated types (`consoleQuery.knowledgeFs…`); a handwritten DTO or `fetch`
wrapper for a Console endpoint is not allowed. Upstream field names that are part of the wire
contract keep their spelling and are marked `# noqa: N815  # Public field name.` rather than
renamed on one side.

**Why.** The web type-checks against the generated contract: stale output compiles against an API
that no longer exists and fails at runtime, and the contract comparison in CI fails the PR after
the review is done.

**Evidence.**
- `cec42af64f3` fix(knowledge-fs): repair Tidy CI contract checks — the first Tidy commit left the
  contract comparison (`packages/openapi-content-mapper/integration/console-type-differences.json`)
  out of date and CI failed.
- `33fe3ac7ac3`, `56b627899eb`, `6e049b1ad51` — each DTO change carries the regenerated markdown
  and `*.gen.ts`.
- `d8ef845f08a` chore(knowledge-fs): mark Tidy wire field names as public for the naming lint;
  `4471b285c35` ci: enable Ruff N815 (#44118).
- `b498c4e9594` refactor(web): run new-rag mutations through contract mutation options (#47130).

**Test case.** `.github/workflows/autofix.yml` regenerates the Swagger markdown and
`pnpm --dir packages/contracts gen-api-contract-from-openapi` and pushes the difference;
`uv run --project api --dev python api/dev/lint_response_contracts.py --fail-on-mismatch`
(CI: "Run Response Contract Linter"). Gap: no blocking job fails when a commit's generated files
differ from a fresh generation — Given a PR that changes a `KnowledgeFS*Payload`, When the
generators run in check mode, Then a diff in `console-openapi.md` or `*.gen.ts` fails the job.

### DKB-PROXY-10 — A refusal the user can act on carries a machine-readable reason

**Rule.** When an action is refused for a reason the UI should explain, the reason MUST travel as
a stable code in the failure object (`details.parameters.status`, for example `document_busy`,
`passage_not_found`, `passage_ambiguous`), not as prose. The web maps the codes it knows to
translated text and MUST fall back to a generic message for a code it does not know. Endpoints
that can answer such a conflict declare it in `@error_responses(...)`.

**Why.** Free text cannot be translated or tested, and an unknown reason rendered verbatim shows
English upstream wording in a localised UI.

**Evidence.**
- `2127e0f308a` — "Refused with a named reason: source-synced documents, documents still
  processing, non-text sources, and a passage that is missing or occurs more than once."
- `6e049b1ad51` — the reasons moved to `details.parameters.status` on the 409 of the action
  endpoint (`controllers/console/knowledge_fs/tidy.py` › `KnowledgeFSTidyActionApi`);
  `web/features/new-rag/tidy/review.ts` › `REWRITE_REFUSALS`, `rewriteRefusal`.

**Test case.** `controllers/console/knowledge_fs/test_tidy.py` ›
`test_an_action_on_a_changed_or_missing_finding_is_a_conflict_or_not_found`. Gap: no web test of
the mapping — Given an adopt request answered 409 with `details.parameters.status =
"passage_ambiguous"`, When the rewrite dialog shows the failure, Then the translated reason is
shown; and Given an unlisted status, Then the generic `tidy.error` text is shown.

### DKB-PROXY-11 — Bound every upstream request and response, and send it through the SSRF-safe client

**Rule.** Each product operation MUST declare `max_request_bytes` and `max_response_bytes`; the
remote client reads the response through `ssrf_proxy.buffer_response` with
`min(client limit, operation limit)` and maps an over-limit body, a transport error or an
unexpected media type to the stable upstream-unavailable error. Outbound requests are built with
typed arguments, not `**kwargs` dictionaries.

**Why.** An unbounded or mistyped upstream call turns a misbehaving dependency into memory
pressure on the API workers or into a request with a silently dropped header.

**Evidence.**
- `7a87a44adba` refactor(knowledge-fs): type outbound HTTP request arguments (#47171).
- `services/knowledge_fs/product_remote_http.py` (`response_limit = min(...)` at each transport);
  `api/AGENTS.md` — "route outbound HTTP through the existing SSRF-safe owner".

**Test case.** `test_product_remote_http.py` ›
`test_remote_maps_network_and_response_limit_failures_to_stable_error`,
`test_json_remote_closes_and_maps_upstream_response_failures`;
`test_generate_knowledge_fs_contract.py` ›
`test_validate_declarations_rejects_invalid_response_byte_limits`.
