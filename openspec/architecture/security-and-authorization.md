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
same resolver and MUST NOT substitute its own test such as "is the owner". When a policy
requires a built-in role, verify its origin and stable tag. Display names can change
with the locale and can match a custom role. The web hides or
disables what the same permission forbids, but the server check is the authority.
For each action, specify whether RBAC replaces a legacy check or adds another
requirement. Test both modes with identities for which the two checks disagree.
Distinguish an unavailable feature from a read-only view. Gate feature-specific
queries as well as direct navigation when disabled. For a permitted reader,
keep the allowed reads and suppress management calls. Assert the actual
requests in both cases.
In a menu with several actions, derive each action from its own grant.
Opening the menu grants no default action. Check the empty state separately:
a trigger that normally lists existing items may open a creation form
directly when the list is empty.
Every registered route for a method must supply the identifier its permission
check reads. Authorise creation against the existing parent or workspace. If
one route needs a different lookup, split the handlers or resolve its parent.
Keep test-only handlers out of production blueprints. On removal, verify
the mounted method and path are gone independently of the published schema
and generated client (DIFY-EXT-05).
On ownership transfer, remove only the outgoing owner's ownership grant.
Preserve independent grants. If the remote transfer succeeds and a local
write fails, the stale local role must not authorise a second transfer.
When replacing a role list with a predicate, exercise an allowed and a denied
caller at the protected operation. Check that only the allowed call reaches the
service. A correct predicate can still be used with the wrong polarity.
If several roles qualify independently, exercise one caller from each
group. Splitting the alternatives between a decorator and the handler
can make both mandatory.
Keep target restrictions independent of the caller's permission check. Ruling
out an operation on oneself still leaves the operation on another member to authorise.
Apply a documented default only when the policy is absent. Reject a malformed
policy or a candidate missing evidence required by the active policy. Display
defaults MUST NOT stand in for verified origin.
For lists, distinguish an empty set of grants from an explicitly empty
resource allowlist. Apply ownership grants within the allowed scope.
Preserve this distinction when the caller requests specific IDs.
For copies and conversions, specify which access settings the destination
inherits. Test a source with no settings separately from a failed lookup.
Neither a committed copy nor an outbound request proves access was applied.
If one advertised action can either create or overwrite, classify it for
the strongest effect it can have. Reject calls through a weaker tool before
dispatch. The classification does not grant access or replace the overwrite
precondition (DIFY-ARCH-11).
Keep creation defaults separate from a later decision to share. When sharing
requires both a scope setting and member policies, initialise existing members
only after the automatic inclusion setting succeeds. Cover members who join later
and retries after the setting changes (DIFY-DATA-12).
Where the creator needs an explicit grant, apply it on every creation path,
including uploads and deferred import confirmations. If the grant fails after
commit, compensate the creation and keep a retryable confirmation usable.
Keep authorship separate from access. When a write credits a previous creator,
authorise the caller first, then verify that the credited author still belongs
to the workspace. A fallback author must also be eligible.
Distinguish permission to use a credential from permission to inspect its configuration.
Include detail reads in the route checks even when the response masks secrets. Check the
permission before any branch that creates a missing target. Check every item before
submitting a batch, including items served from a cache. Keep policy checks outside
cache-miss handling so that refusal cannot trigger a fallback. A test enumerates the
routes of a controller and their permissions.

**Why.** A wrong mapping lets a member with one permission perform another's action, or — the
opposite failure — locks out members who were given access through sharing because a consumer
checked ownership.

**Evidence.**

- `5943385d421` Fix: the bug that allows regular users to add unregistered users to the
  workspace. (#328) — checked the inviter's permission before creating a pending account.
- `8996c1da296` fix removing member without permission (#16332) separated the
  self-removal guard from the permission check for removing another member.
- `c1bde25bcce` fix(api): remove unsafe Bedrock test endpoint (#40742)
  removed the Console route, test service, dedicated configuration and
  generated client together. The handler had been labelled for internal testing.
- `c54fcfb45dc` extract enum type for tenant account role (#3788) inverted the billing
  guard even though the role helper tests passed. `9cbb8ddd7fd` fix: billing tenant
  account role. (#3850) restored the negation at the call site.
- `5937a66e226` Sync same logic for datasets. (#27056) restored the
  alternative of a dataset operator or an editing role for pipeline
  conversion. The preceding checks required both.
- `61d2c7402fe` fix(openapi): mark import.skill as destructive (#45314) classified
  the operation once for both creating a skill and replacing an existing draft.
- `24e4037144d` fix(api): inherit web app access mode when converting apps (#44857)
  reused the copy policy after conversion committed. Its legacy fallback requests
  public access even on read timeout. Review that exception before reusing it
  for another operation (DIFY-EXT-06).
- `6a37e1538a7` fix(rbac): grant member policies when a dataset is opened to the work… (#39735)
  scheduled policy initialisation after widening the scope. `3edbba21b4b` feat: dataset
  automatic_include_workspace_members should be false (#42430) removed automatic
  inclusion from four creation paths.
- `f295c7532c1` fix plugin installation permissions when using a local pkg (#26822) checked
  each package before submitting the installation. `1b7a132afa8` fix(api): validate
  installation scope for cached marketplace packages (#39935) applied the same policy
  on cache hits and kept a refusal out of the download path.
- `1e5e47b8892` fix: validate plugin installation scope (#39669)
  retained the unrestricted default for an omitted policy and denied installation
  for an unknown scope or a non-boolean marketplace restriction.
- `f6561d8cc0d` fix(api): enforce dataset operation permissions (#42758) — delete, use, file
  delete and download routes all required the edit permission; each now requires its own.
- `a394d044439` fix: fix list dataset not include own (#44795)
  included maintained datasets even with an empty ID set. `5d50d5fe8d9`
  refactor(api): isolate knowledge retrieval application boundaries (#44483)
  separated the ownership grant from the explicit restriction.
- `067a60e0ac8` fix(api): enforce admin and RBAC permissions on model provider model
  credential GET endpoint (#41599) (#41600) — the detail route needed the workspace
  credential management check as well as the legacy role check.
- `4303103304a` fix: debug plugin permission setting not work (#38197) — plugin
  debugging used one policy per mode. Requiring both hid the action from authorised
  managers when RBAC was disabled.
- `76e587f78a5` fix(tests): enhance toast mock and add preview-only app
  warning test (#37749) separated credential use, creation and management.
  With only management, a user could edit an existing entry but could
  neither select it for use nor add another.
- `8f6b57fe241` fix: add RBAC feature across various components (#37732)
  stopped access-policy reads when RBAC was off. `599d92ef6b5` fix: Fix
  frontend rbac issues (#37872) kept the MCP catalog readable without
  management permission and disabled authorisation actions.
- `33edf97f818` feat: RBAC (#37107) — the workspace owner check required a built-in
  system role with the `owner` tag. See `DeploymentWorkspaceMemberAccessGateway.is_owner`
  in `api/services/workspace/gateways.py`.
- `750810ea812` fix(api): keep workspace owner consistent on ownership transfer
  (#41267) read the outgoing owner from RBAC and retained their other roles,
  using `no_access` when none remained.
- `edcd3fc2e33` fix(api): allow external knowledge base creation under enterprise
  RBAC (#39930) stopped requiring a dataset ID before creating the dataset and
  added the creator binding after commit.
- `178c7f8176a` fix: guard model configuration with the configure-models permission (#47210);
  `691ef2125c4` fix(file-scan): guard scanner management with credential.manage under RBAC
  (#47192); `fd8bac57ddf` fix(api): honor network access RBAC permissions (#44477).
- `b5d3f5600f4` fix(knowledge-fs): allow shared members to use spaces in apps (#44866) — a
  consumer demanded more than the action needs ("App authors need read/query access …, not
  permission to change their sharing settings").
- `f832cff60c4` fix(api): keep creator access to datasets created via console upload
  and RAG pipeline (#42507) applied the grant to two creation paths. `51a8dba933f`
  fix(api): preserve creator RBAC access across app and RAG pipeline creation (#43941)
  extended coverage to imports.
- `e40200dcd2a` fix(api): restore Service API file document writes (#44972) —
  a dataset creator who left the workspace could no longer author the new document.

**Test case.** `api/tests/unit_tests/controllers/console/datasets/test_datasets_document.py` ›
`test_document_mutation_routes_require_operation_specific_permissions`;
`api/tests/unit_tests/controllers/service_api/test___init__.py` ›
`test_openapi_json_endpoints_render` checks the retired operation is absent
from OpenAPI. Gap: also assert its absence from the Flask URL map. A route
registered outside the schema can pass the existing assertion.
`api/tests/unit_tests/controllers/common/rbac/test_checks.py` ›
`test_resource_scoped_rbac_gates_have_a_resource_id_in_the_route`;
`api/tests/unit_tests/services/knowledge/external/test_application.py` ›
`test_external_dataset_creation_commits_before_access_sync_and_detail`;
`api/tests/unit_tests/controllers/console/datasets/rag_pipeline/test_rag_pipeline_datasets.py` ›
`test_creator_access_failure_compensates_template_and_keeps_confirmation`.
`api/tests/unit_tests/services/knowledge/datasets/test_application.py` ›
`test_restricted_whitelist_takes_precedence_over_grants`, `test_visibility_scope`.
`api/tests/unit_tests/services/knowledge/datasets/test_adapters.py` ›
`test_list_visibility_restricts_even_requested_ids` exercises the SQL branch
with `include_own=True`. Also exercise the restricted branch with it disabled.
`api/tests/unit_tests/controllers/console/billing/test_billing.py` ›
`test_get_subscription_uses_admission_context_and_response_contract` and
`test_get_invoices_uses_admission_context_and_response_contract` unwrap the methods.
Gap: in Cloud with legacy roles, exercise both decorated routes as owner, admin and
ordinary member. Only the first two should reach the billing portal.
`api/tests/unit_tests/controllers/console/datasets/rag_pipeline/test_rag_pipeline_workflow.py` ›
`test_rebound_dataset_denies_pipeline_and_transform_denies_read_only_role`.
Gap: on an editable dataset with legacy roles, check that an editor and
a dataset operator can each reach the conversion service independently.
`api/tests/unit_tests/controllers/console/workspace/test_network_access_group.py` ›
`test_all_network_access_group_routes_declare_rbac_permission`;
`api/tests/unit_tests/controllers/openapi/test__catalog.py` ›
`test_catalog_rows_carry_the_op_effect`.
`api/tests/unit_tests/controllers/openapi/test_skills.py` ›
`test_import_folder_creates_skill`, `test_import_with_skill_id_overwrites`.
Gap: use `dify_write` for both forms of `import.skill`. Expect a referral to
`dify_destructive` and no operation dispatch.
`api/tests/unit_tests/controllers/console/workspace/test_models.py` ›
`test_writes_check_configure_models_permission`;
`api/tests/unit_tests/controllers/console/workspace/test_model_providers.py` ›
`test_model_provider_credential_get_requires_admin_and_rbac`;
`api/tests/unit_tests/controllers/console/workspace/test_plugin_permission_required.py` ›
`test_explicit_debug_permission_is_enforced`;
`web/app/components/plugins/plugin-page/__tests__/use-reference-setting.spec.ts` ›
"$name" (including "legacy admin grants managers debug access" and "RBAC excludes managers without keys");
`web/app/(console)/app/[appId]/__tests__/layout-main.spec.tsx` ›
"should redirect access config pages when RBAC is disabled".
`web/app/components/tools/mcp/detail/__tests__/content.spec.tsx` ›
"keeps management and authorization read-only without permission (authorized=%s)".
`web/app/components/header/account-setting/model-provider-page/model-auth/__tests__/add-credential-in-load-balancing.spec.tsx`
› “lets manage-only users edit an existing credential without selecting or creating one”,
“opens a new credential form directly when there are no existing credentials”.
`web/app/components/plugins/plugin-auth/authorized/__tests__/index.browser.spec.tsx`
› “honors independently granted credential permissions without default access: $keys”.
Gap: with a cold policy cache and the access-config key present, toggle RBAC
for an app and a dataset. Expect no policy or whitelist requests while off.
For a read-only MCP viewer, assert a tool read for a team-authorised provider.
`api/tests/unit_tests/services/knowledge_fs/test_product_operations.py` ›
`test_every_operation_carries_the_legacy_dataset_permission_of_its_capability`.
`api/tests/unit_tests/services/errors/test_plugin.py` › `test_rejects_cached_pkg_outside_scope`
for both installation and upgrade, `test_allows_cached_official_pkg_under_official_only`.
`api/tests/unit_tests/services/test_system_feature_service.py` ›
`test_invalid_enterprise_policy_denies_all_plugin_installations`.
Gap: compare `api/tests/unit_tests/services/errors/test_plugin.py` ›
`test_official_only_rejects_third_party` with
`web/app/components/plugins/install-plugin/hooks/__tests__/use-install-plugin-limit.spec.ts` ›
"should default to langgenius when no verification info". With official-only
scope and no verification the UI check allows the candidate and the service rejects it.
`api/tests/unit_tests/services/workspace/test_member_service.py` ›
`test_self_operations_and_non_administrators_are_denied`,
`test_rbac_member_removal_uses_permissions_and_owner_protection`,
`test_rbac_owner_transfer_preserves_other_roles_and_updates_both_memberships`,
`test_rbac_owner_is_protected_after_local_transfer_commit_fails`.
Gap: vary the built-in owner's translated name and give a custom role the same name.
Only the built-in system role with the owner tag should match.
`api/tests/unit_tests/services/test_workflow_service.py` ›
`test_convert_to_workflow_inherits_webapp_access`,
`api/tests/unit_tests/services/enterprise/test_enterprise_service.py` ›
`test_read_timeout_falls_back_to_public`. Gap: verify the resulting access
mode when the write returns `false`. The transport double records the requested
mode even when it returns that result.
`api/tests/unit_tests/services/knowledge/datasets/test_adapters.py` ›
`test_created_dataset_initializes_rbac_access`,
`api/tests/unit_tests/services/rbac/test___init__.py` ›
`test_successful_whitelist_update_initializes_only_automatic_scope`,
`test_failed_whitelist_update_never_dispatches`. Gap: disable automatic inclusion
before a delayed job runs and verify that it cannot grant the superseded scope.
`api/tests/unit_tests/controllers/service_api/dataset/test_document.py` ›
`test_create_by_file_parses_multipart_input`, `test_file_update_routes_preserve_attributes`.
Gap: test `SQLAlchemyDocumentRepository.resolve_file_document_actor` after the
creator leaves, then after the fallback account also leaves. Only the first
transition permits fallback.

### DIFY-SEC-02 — Authorise the value that validation accepted, not the raw input

**Rule.** The identifier an authorisation check looks at MUST be read from the validated request
model — the same object the handler then acts on — never from the raw payload. A model accepts
one spelling of each field (alias only, no `populate_by_name`, `extra="forbid"`). The handler
receives an already-authorised scope object rather than the principal, so it has no way to
address a resource that was not checked. Carry that scope into the remote operation itself.
In a shared collection, updates and deletes by id MUST match both the authorised owner
and the requested ids, even in bulk (DIFY-DATA-01). The raw input may be read for the
audit record only.
Use the same canonical type for route and stored identifiers throughout the parent
chain. Test a valid path and a different parent in the same workspace.
For deferred imports, bind the pending record to the initiating workspace and
account. Verify both before interpreting the held document. Reject old records
missing either identity. A failed ownership check must leave the record untouched.
Recheck the caller's current permission on the target before applying the change.
Preserve the requested operation. If a pending overwrite loses its target,
fail without entering the creation path or consuming the pending record.
Keep public callback resolution separate from management of a temporary
subscription. For changes, check ownership before provider I/O and recheck
the current draft under the write lock. Carry that checked draft through
the update and build. Resolve log access through its verified endpoint.
Bind any exception to a request check to its exact route and applicable
methods. A matching prefix alone grants no exception to a child operation.
When a caller selects a published version, resolve that exact version within the
authorised parent and tenant. Apply execution policy to the selected version before
dispatch. A missing or disallowed version MUST NOT fall back to the current one.
For historical previews, resolve the snapshot through the current draft binding
before initialising any backing app or conversation. A preview may change the
version in the response without changing the stored binding.
Keep production bindings under the same publication boundary. Draft edits and
debug runs MUST NOT replace them. Reconcile bindings from the published graph in
the publication transaction. An absent graph is not a publication of an empty graph.

**Why.** When validation and authorisation read different spellings, a request that names its
target in the spelling only validation knows passes validation, the authorisation lookup finds
nothing and is skipped, and the caller reaches resources outside its grant.

**Evidence.**

- `aeb882288dd` fix(knowledge-fs): close the MCP scope bypass and address review findings — the
  check did `raw.get("knowledgeBaseId")` and ran only `if isinstance(…, str)`, while the models
  had `populate_by_name=True` and accepted `knowledge_base_id`.
- `api/services/knowledge_agent/mcp_server.py` › `_authorise`, `_Scope`.
- `a425a127f5c` fix(api): require exact match for CSRF whitelist paths (#42118)
  replaced prefix matching with a complete path match.
- `a9cb17eb6c1` fix(api): reject ownerless pending DSL imports (#40107)
  removed the temporary reader exception for records missing both identities.
- `edc805c4530` fix(api): enforce app-scoped access on indirect resources
  (#40893) resolved the overwrite target again on confirmation and stopped
  before the shared create-or-update call when the target had disappeared.
- `c9e6db5ef20` fix(api): scope temporary capabilities to owners (#39863)
  separated callback resolution from builder management and removed a fresh
  lookup after updating the draft. The current service also checks ownership
  before provider lookup (#44532).
- `0712c68a842` fix(qdrant): scope ID deletion to the dataset (#45586) — two datasets could
  share document ids. The delete filter now requires the dataset group as well.
- `8a348bea218` fix child-chunk ownership validation (#24374) checked the enclosing
  document and segment. `1ba69b8abfb` fix: child chunk API 404 due to UUID type
  comparison (#25234) restored valid paths where a UUID met its string form.
- `20f0238aabe` feat: support workflow version specification in workflow and chat APIs
  (#23188) — selected an app's published workflow by ID and rejected drafts. In
  `api/services/app_generate_service.py`, `_get_workflow` checks the selected graph
  before returning it to a Service API caller.
- `4d2a0560c24` fix(agent): support workflow composer snapshot preview (#37945)
  on the Agent branch reached main in #37915. Roster previews require a roster
  Agent. Inline previews also match the app, workflow and node before resolving
  the tenant's snapshot for that Agent.
- `b5ee943a633` fix(trigger): sync plugin relationships on publish (#41756) added
  publication handling but left the draft listener active. `5dff24671d7` fix(api):
  preserve published triggers on draft sync (#44068) removed that second writer.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_mcp_tool_contract.py` ›
`test_every_tool_but_the_listing_takes_its_knowledge_base_through_the_authorised_model`,
`test_a_base_outside_the_grant_is_refused_before_the_tool_runs`,
`test_the_snake_case_argument_name_is_rejected_as_invalid_arguments`.
`api/tests/unit_tests/services/test_app_dsl_service.py` ›
`test_pending_import_owner_is_required`, `test_pending_import_is_scoped_to_its_owner`,
`test_confirm_import_rechecks_overwrite_rbac_before_database_access`,
`test_confirm_import_does_not_create_when_overwrite_target_disappeared`.
`api/tests/unit_tests/services/rag_pipeline/dsl/test_importing.py` ›
`test_someone_elses_import_fails_as_unknown_and_stays_held`.
`api/tests/e2e_tests/containers/services/test_trigger_subscription_builder.py` ›
`test_all_owned_builder_routes_reject_foreign_capabilities_without_changing_them`,
`test_builder_ownership_is_rechecked_after_provider_lookup`.
Also change an unrelated draft field during the lookup without changing its
owner. An update to the name must preserve that field through creation.
`api/tests/unit_tests/libs/test_token.py` › `test_exact_workflow_draft_path_bypasses_csrf`,
`test_whitelist_prefix_paths_still_require_csrf`, `test_current_account_avatar_post_requires_csrf`.
`api/providers/vdb/vdb-qdrant/tests/unit_tests/src/dify_vdb_qdrant/test_qdrant_vector.py` ›
`test_delete_by_ids_preserves_other_dataset_vectors`.
`api/tests/unit_tests/controllers/service_api/dataset/test_segment.py` ›
`test_child_chunk_handlers_delegate_and_serialize`.
Gap: exercise PATCH and DELETE against stored rows, keeping the child ID fixed
and changing only the segment. The controller test substitutes the service.
`api/tests/unit_tests/services/test_workflow_service.py` ›
`test_get_published_workflow_by_id_rejects_foreign_workflow`.
`api/tests/unit_tests/services/test_app_generate_service.py` ›
`test_specific_workflow_id_not_found`, `test_selected_workflow_rechecks_service_api_personal_auth`.
`api/tests/unit_tests/controllers/console/agent/test_api_access.py` ›
`test_node_composer_get_requires_owned_snapshot_and_draft_binding`.
`api/tests/unit_tests/repositories/test_workflow_agent_composer_queries.py` ›
`test_workflow_composer_reads_active_and_historical_roster_snapshots`.
`api/tests/unit_tests/events/event_handlers/test_sync_plugin_trigger_when_app_created.py` ›
`test_draft_workflow_sync_does_not_register_plugin_trigger_handler`,
`test_binding_and_published_workflow_follow_callers_transaction`,
`test_missing_published_workflow_does_not_clear_existing_bindings` and
`test_publishing_no_subscribed_plugin_nodes_clears_bindings`.

### DIFY-SEC-03 — Recompute what a credential may reach on every request

**Rule.** Each request MUST re-read, uncached, everything its authorisation depends on: the
credential and its grant (revoked, expired), the account's status and membership, the feature
switches, and the target resource's current sharing. The result of an authorisation decision MUST
NOT be cached across requests. Within one request, identical successful checks may be shared
while the inputs remain unchanged. Record a success only after the check returns. Reduce
statement counts with lookups by id and pin the budget in a test. For a multi-step flow,
check the effective policy both when issuing a challenge and when accepting its answer.
Keep the public challenge response independent of account existence
when the flow promises that privacy. Decide separately whether to send
mail and whether a verified response permits creating an account.
Apply the policy to the selected resource version and the actual invocation
source before dispatch. An adapter may route through another entry point.
For shared admission checks, specify how each transport reports a refusal
and which bootstrap and recovery operations must stay available. Do not
clear a browser session in response to a bearer request. Give public
bootstrap responses their own field list. A sign-in screen may need
license status without needing seat counts, quotas or expiry details.

**Why.** A cached permission keeps a client reading after the member left the workspace, the
resource was unshared or an admin switched the feature off — for as long as the cache lives, with
nobody able to see or cut it.

**Evidence.**

- `afc63faa9d8` perf: check a credential's policy once per provider configuration (#46441) —
  deduplicated successful checks within one request's configuration and checked again after a
  failure or when constructing a new configuration.
- `6d09b47bc3b` fix(api): reject disabled login methods on console and web app login endpoints
  (#48251) — both surfaces gate code issuance and login on the effective method switch,
  including the enterprise override.
- `f02c2d08ab0` fix: maintenance update (#43899) issued the same kind of login
  challenge for an unknown address when registration was closed, without
  queuing a message or authorising registration.
- `762019a1609` fix(workflow): block manual runs for trigger workflows
  (#41519) checked the selected graph before execution. MCP invokes
  the workflow as Service API and relays the business code in JSON-RPC.
- `94702efbc2d` fix: gate service API, MCP and trigger surfaces on enterprise
  license (#39635) distinguished session logout, an opaque 403 for bearer
  callers and a retryable 503 for webhook senders.
- `b3a869b91b4` refactor: optimize system features response payload for unauthenticated clients
  (#31392) withheld enterprise license details before sign-in but still
  serialized default counters. The public license model now carries only status.
- `56b627899eb` fix(knowledge-fs): address low-severity review findings — "a tool call re-checks
  authorisation in two statements instead of seven": the pressure to cache was removed by making
  the check cheap.
- `api/services/knowledge_agent/authentication.py` docstring: "It is deliberately not cached:
  revocation, membership and switch changes take effect on the next request."

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_access_service.py` ›
`test_leaving_the_workspace_ends_connections_on_the_next_request`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_a_tool_call_costs_two_statements_and_two_permission_lookups`.
`api/tests/unit_tests/core/entities/test_provider_configuration.py` ›
`test_get_current_credentials_checks_the_policy_of_a_credential_once_per_configuration`,
`test_get_current_credentials_checks_a_credential_again_after_its_policy_check_failed`.
`api/tests/unit_tests/controllers/console/auth/test_login.py` ›
`test_email_code_endpoints_reject_when_email_code_login_disabled`.
`api/tests/unit_tests/services/account/test_login_service.py` ›
`test_send_email_code_returns_challenge_regardless_of_account_existence`,
`test_email_code_login_rejects_registration_when_account_is_missing`.
`api/tests/unit_tests/services/account/test_login_adapters.py` ›
`test_email_code_gateway_sends_and_maps_shared_challenge_status`.
`api/tests/unit_tests/services/test_app_generate_service.py` ›
`test_trigger_workflow_rejects_manual_service_surfaces`,
`test_specific_start_workflow_version_remains_runnable`.
`api/tests/unit_tests/controllers/mcp/test_protocol.py` ›
`test_handle_call_tool_returns_trigger_workflow_business_error`.
`api/tests/unit_tests/test_app_factory.py` ›
`test_service_api_block_does_not_clear_cookies`,
`test_trigger_block_survives_plain_blueprint_handling`,
`test_console_bootstrap_route_stays_reachable`.
`api/tests/unit_tests/controllers/console/test_feature.py` ›
`test_get_system_features_public`, `test_get_license_success`.
Gap: use one populated enterprise license for both routes. Check the exact
public keys before and after sign-in and the actual seat counts on the
authenticated detail route.
`api/tests/unit_tests/controllers/web/test_login.py` ›
`test_login_endpoints_reject_disabled_login_method`.
`api/tests/unit_tests/services/test_system_feature_service.py` ›
`test_email_code_login_policy_uses_enterprise_override`.

### DIFY-SEC-04 — Ending a credential ends everything derived from it, at once

**Rule.** Revocation is one function that every path calls (user action, revocation endpoint,
replay or reuse detection, reconnect, admin session list); it ends the grant, the access token
and the refresh tokens together and writes the audit record. No path updates one of those rows on
its own. Where tokens are cached by hash, authentication compares the presented token with the
row's current hash (`secrets.compare_digest`) and refuses when the row has none, so a stale cache
entry cannot resurrect a replaced token. Refresh tokens rotate on use, are bound to the client
they were issued to, and a reused refresh token revokes the whole grant.
Clients MUST distinguish remote revocation from local sign-out. Report
a failed best-effort revoke and continue local cleanup. An absent local
credential counts as removed. If deletion fails, preserve the information
needed to retry and do not report successful sign-out.
When membership ends, retire pending invitations for that membership.
After commit, attempt each independent cleanup even if one fails. Report
failures and allow idempotent replay only with evidence of the same
removal. A later invitation ends that replay window (DIFY-DATA-04).
For one-time proofs, define which effect each step consumes. If another
step remains valid, it MUST NOT repeat the consumed effect. When accepting
an invitation in an existing session, match the account ID to the invitee
before consuming the proof or writing membership (DIFY-SEC-05). Update the
attempt budget and terminal state atomically without renewing the expiry.
During a format migration, distinguish a missing record from a consumed
or exhausted one. Only a genuine miss can justify a legacy lookup.

**Why.** A path that revokes only the row it knows about leaves a live refresh token or cached
bearer behind: the UI says "disconnected" while the client refreshes and carries on. Without
reuse detection a copied token and the original keep refreshing side by side.

**Evidence.**

- `aeb882288dd` moved the account session list to the same revocation path.
- `603688325bc` chore(cli): upgrade native keyring and preserve deletion
  failures (#46069) distinguished a missing entry (`false`) from a rejected
  deletion. The latter now stops cleanup before the session record is lost.
- `414f211cde9` fix(auth): harden email code login verification (#40960) kept
  terminal challenge state until expiry so a legacy lookup could not
  reinterpret consumption as absence.
- `2b8e40af324` fix(auth): validate account before accepting invitations (#39438)
  checked the signed-in account before activation.
- `310ce87f9d7` fix(api): let a removed active member sign in with a re-invite
  (#43667) separated restoring membership from completing activation.
  Sign-in now leaves joining to explicit acceptance (#46679).
- `9fc2925b00c` feat: delete member delete rbac binding (#37904) added
  role-binding cleanup. Today `WorkspaceMemberService.remove` checks
  revocation state before retrying cleanup for a missing membership.
- `59bd33ea326` refactor(api): extract a shared OAuth authorization server (#48071) — the
  shared `revoke_oauth_grant` in `api/repositories/oauth_grant_repository.py` retires the
  bearer, deletes refresh tokens and returns the hashes to invalidate.
- `56b627899eb` — "a rotated access token is refused at once (cache invalidated after commit,
  bearer compared with the current hash)"; "Refresh requires client_id for OAuth grants."

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_access_service.py` ›
`test_revoking_the_row_from_the_account_session_list_ends_the_connection`,
`test_refresh_tokens_rotate_and_reuse_ends_the_connection`;
`api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_a_rotated_access_token_is_refused_even_if_its_cache_entry_comes_back`,
`test_refreshing_requires_the_client_to_name_itself`.
`api/tests/unit_tests/services/test_email_code_login_challenge.py` ›
`test_terminal_v2_challenge_blocks_pre_rollout_legacy_token_fallback`,
`test_verify_supports_unversioned_token_created_before_rollout`.
Gap: these tests supply script results. Verify expiry and single consumption
under concurrency against Redis in CI.
`api/tests/unit_tests/services/account/test_login_adapters.py` ›
`test_login_admits_invitation_under_prefixed_key_before_membership_acceptance`.
`api/tests/unit_tests/services/account/test_adapters.py` ›
`test_member_removal_after_membership_completion_still_rejects_the_token`.
`api/tests/unit_tests/services/workspace/test_member_service.py` ›
`test_member_removal_attempts_every_external_finalizer_after_a_failure`,
`test_enterprise_false_result_is_replayed_after_committed_member_removal`,
`test_removal_retry_does_not_revoke_or_clean_up_after_a_new_invitation`.
`api/tests/unit_tests/services/test_account_activation_service.py` ›
`test_rejects_authenticated_account_mismatch_before_side_effects`,
`test_account_mismatch_does_not_write_membership_or_consume_token`.
`cli/src/store/keychain-token-store.test.ts` › "reports a native deletion failure and preserves the credential".
`cli/src/commands/logout/index.test.ts` › "still clears local state and reports a failed server revoke".
Gap: cross both revoke outcomes with a missing, deleted or locked entry.
Only the locked case should keep the session record for retry.

### DIFY-SEC-05 — A credential is accepted only by the surface it was issued for, with its scope

**Rule.** A surface MUST admit only its declared credential kinds and sources. Each kind has
one resolver and a defined audience. When several sources are present, apply the declared
precedence, verify the required pair or reject ambiguity. All dependent checks use the same
identity. A session or general account token cannot substitute for a narrower grant.
When forwarding a principal, carry its kind with its ID. Distinguish
workspace accounts from end users at the issuer. Derive the kind from
an entry point only when no explicit trusted caller is available (DIFY-DATA-01).
For a bearer challenge, preserve the declared status, `WWW-Authenticate`
header and error body together. Keep independent client validation errors
distinct. Apply case folding to the scheme only, preserving the credential.
Check a required pair on renewal, status and use, based on the session's
actual binding even when the request omits the login mode. Preserve guest
behaviour when an unrelated cookie is present.
Separate the app's login requirement from the active session. A public app can
still require an app Passport and a signed-in visitor can still need logout.
Session probes and refresh MUST enforce the requested surface's prerequisites
without provisioning missing membership. Refusing a Console probe must leave
an otherwise valid account-only session usable for its own operations.
An integration's user label cannot confer personal authority. Check the
current publication before provisioning a user, then the selected graph
before execution and after reconstruction on dispatch or resume (DIFY-SEC-02).
Resolve an existing federated login by provider and stable subject before using
contact information. A rename or a change in email visibility must leave that
binding intact. If a provider permits a substitute address, derive it from a
stable identifier.
When exchanging a login token, preserve its absolute expiry as an upper bound.
Apply any shorter lifetime required for the issued credential in its declared
unit. Repeating the exchange MUST NOT restart the login session's lifetime.
When returning a form token, filter recipients by the surface receiving this response
before applying precedence. On reconnect use the current surface, even if another
surface started the run. Return no token for a noninteractive invocation or if no
eligible recipient exists. Apply the receiving endpoint's recipient policy
before reading a form, submitting it or issuing a separate upload grant.

A resource-scoped token keeps its scope through every layer, including list results, regardless
of its creator's access. A proof for one step MUST retain its actor, target and phase through
storage. Check those bindings before advancing the flow. Exercise each phase
through the actual issuer, storage codec and consuming validator. Another flow
may encode its phase under a different field. A caller's credential never leaves
the API process. Upstream calls use a credential issued for that call.
When a service authenticates both the workspace and the acting user,
send the two proofs in their designated fields. Issuing a user proof
must preserve the workspace credential. If forwarding is required and
issuance fails, stop before invoking the service.

**Why.** A read-only, resource-scoped token accepted by a general API becomes a full account
credential; a general token accepted at a scoped endpoint bypasses the grant's chosen resources.
Losing a proof's phase in storage can also strand a user who completed the previous step.

**Evidence.**

- `b5722ed5572` fix(api): enforce dataset service API token scope (#44840) — a resource access
  token could list and reach datasets outside its scope.
- `f183e0364b1` fix(api): let resource-scoped PATs discover their workspaces (#46610).
- `7c0d2e1d980` fix: handle null email in GitHub OAuth sign-in (#34043) used
  the numeric GitHub ID when neither profile nor email lookup supplied an address.
- `aff8f82bc09` fix(web): correct MCP forward-identity header copy; guard toggle
  hydration (#37176) aligned the sender and settings text on `X-Dify-SSO-Token`,
  separate from workspace `Authorization`.
- `0e14d07adb1` feat(api): forward user_type for MCP identity forwarding
  (webapp end-users) (#37347) distinguished WebApp and debugger identities
  in the request to the issuer, before forwarding the resulting token.
- `4833948da62` fix(workflow): map WEB_APP invocations to a HITL surface with web form
  tokens (#45753) (#45827) selected the recipient for both the live pause and its replay.
- `b1d2e2983b7` fix(web-api): reject internal approval tokens on public HITL
  endpoints (#44644) shared one recipient check across all three operations.
  The later Backstage exception (#46271) leaves Console tokens excluded.
- `a42d486bc0e` fix(api): prevent cookies from shadowing admin API keys (#39872) — login and
  its dependent checks now recognise the same header credential even with a console cookie.
  `openspec/specs/openapi-auth/spec.md` admits several kinds through one bearer header.
- `a9c7669c16b` chore: comply to RFC 6750 and improve bearer token split
  (#24955) changed account authentication failures from a generic bad request
  to HTTP 401 with a Bearer challenge.
- `9915a70d7f1` Fix/webapp access scope (#20109) split member and external
  sign-in but also hid logout by app mode. The later personal account flow
  (#47264) can sign out even on a public app.
- `4fd61868179` fix(api): bind account passports to WebApp cookies (#44940)
  and `194988f3a2c` fix(api): block Service API access to EndUser-auth apps
  (#45903) on `linw/snp-911-end-user-auth` reached main in #47362. The first
  required a matching WebApp login for account sessions. The second guarded
  operations that resolve an EndUser while retaining app-only access.
  See `openspec/specs/webapp-auth-and-passport/spec.md` and `api/README.md`.
- `652a9739813` fix(api): split Console and End User profile admission (#46809)
  on `linw/snp-911-end-user-auth` separated provisioning at login from the
  Console profile and refresh checks. Those checks reached main in #47362.
  The branch's separate Console end-user profile route did not.
- `e5617888091` fix(auth): enforce phase-bound change-email token flow (GHSA-4q3w-q5mc-45rq)
  (#35425) bound each transition to `email_change_phase` and the verified address.
  `3c70d280649` fix(auth): preserve `phase` field in `_TokenData` so reset-password /
  change-email phase-bound checks don't 400 (#36116) (#36117) tested `phase` for both
  flows. Only `f04d8094260` fix(api): fix invalid token error while changing email
  (#36412) preserved `email_change_phase` through the shared adapter.
- `61526c027d2` [Bug] fix misusing ACCESS_TOKEN_EXPIRE_MINUTES in jwt on exp (#21030)
  corrected the unit. `aead192743a` Fix/token exp when exchange main (#26708)
  carried the enterprise login deadline into the exchanged passport.
- `cbb90c8f9a3` feat(knowledge-fs): connect personal agents to knowledge bases over MCP — a
  separate token type and resolver; `api/services/knowledge_agent/authentication.py` ("Only the
  knowledge MCP endpoint resolves knowledge-agent bearers").

**Test case.** `api/tests/unit_tests/controllers/service_api/test_dataset_flask_admission.py` ›
`test_resource_access_token_collection_read_retains_bound_dataset_scope`;
`api/tests/unit_tests/libs/test_oauth.py` ›
`test_should_use_noreply_email_when_no_usable_email`.
`api/tests/unit_tests/services/account/test_oauth_service.py` ›
`test_existing_account_login_uses_repositories_and_runtime_gateways`.
Gap: replay one bound subject after a rename, then with an email newly visible.
Verify that all three logins resolve the same account without a new registration.
`api/tests/unit_tests/core/tools/mcp_tool/test_tool.py` ›
`test_inject_forwarded_identity_stamps_custom_header`,
`test_inject_forwarded_identity_translates_token_error_to_invoke_error`.
Gap: assert the literal header advertised in the settings alongside the
workspace header. Checking the implementation constant alone misses a rename.
`api/tests/unit_tests/services/knowledge_agent/test_access_service.py` ›
`test_knowledge_agent_bearers_and_account_bearers_never_cross`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_only_a_bearer_token_is_authenticated`.
`api/tests/unit_tests/controllers/console/auth/test_oauth_server.py` ›
`test_account_endpoint_returns_bearer_challenge_for_missing_header` and
`test_account_endpoint_preserves_client_validation_before_bearer_challenge`.
Gap: verify the challenge on the mounted route. These tests call the
unwrapped method and supply the service error.
`api/tests/unit_tests/extensions/test_ext_login.py` ›
`test_admin_api_key_header_takes_precedence_over_console_cookie`.
`api/tests/unit_tests/controllers/web/test_web_account_passport_flow.py` ›
`test_account_passport_requires_matching_webapp_cookie_after_issuance_rollback`.
`web/app/(webapp)/_components/__tests__/splash.spec.tsx` ›
"should show the app unavailable state when a public Web App passport is not found".
`web/app/components/share/text-generation/__tests__/text-generation-menu.spec.tsx` ›
"lets an authenticated personal account log out of a public app and reloads after logout".
`api/tests/unit_tests/controllers/web/test_login_handoff.py` ›
`test_login_status_checks_cookie_even_without_end_user_mode`,
`test_account_passport_renewal_requires_webapp_cookie`.
`api/tests/unit_tests/core/tools/mcp_tool/test_tool.py` ›
`test_inject_forwarded_identity_sends_end_user_type_for_webapp`,
`test_inject_forwarded_identity_sends_account_type_for_debugger`.
`api/tests/unit_tests/services/enterprise/test_enterprise_service.py` ›
`test_end_user_type_is_forwarded` verifies the request body.
`api/tests/unit_tests/controllers/service_api/test_flask_admission.py` ›
`test_end_user_auth_is_forbidden_before_identity_or_payload_resolution`,
`test_end_user_auth_preserves_app_and_account_only_access`.
`api/tests/unit_tests/tasks/app_generate/test_workflow_execute_task.py` ›
`test_worker_rechecks_reconstructed_service_api_workflow_before_dispatch`,
`test_service_api_personal_auth_resume_is_failed_without_running_nodes`.
`api/tests/unit_tests/services/test_web_passport_service.py` ›
`test_issue_exchanges_enterprise_token_after_user_resolution`,
`test_internal_account_issuance_never_exposes_account_identity` and
`test_account_passport_expiration_is_bounded_by_passport_lifetime`. The enterprise
path uses the login deadline. The account path also caps it at the local lifetime.
`api/tests/unit_tests/core/app/apps/common/test_workflow_response_converter.py` ›
`test_pause_response_selects_token_for_invocation_surface`,
`api/tests/unit_tests/services/test_workflow_event_snapshot_service.py` ›
`test_reconnect_uses_current_surface_for_web_app_run`.
`api/tests/unit_tests/controllers/web/test_human_input_form.py` ›
`test_get_form_rejects_console_tokens`,
`test_public_mutations_reject_console_tokens`,
`test_submit_form_accepts_public_tokens`.
`api/tests/unit_tests/libs/test_helper.py` ›
`test_token_manager_roundtrip_preserves_untyped_metadata_keys`.
`api/tests/unit_tests/services/test_account_change_email_service.py` ›
`test_send_new_email_code_rejects_unverified_predecessor`,
`test_reset_rejects_token_when_account_email_changed_since_verification`.
Gap: keep a round-trip regression for all four states through
`TokenManagerChangeEmailTokenGateway.issue` and `get` in `api/services/account/adapters.py`.
With SQLite and an in-memory token store, sending the first code to the new
address consumes the previous proof. Neither the consumed proof nor the new
pending token authorises a resend. Test expiry separately (DIFY-WEB-02).
`api/tests/unit_tests/controllers/console/test_flask_admission.py` ›
`test_cloud_refresh_cannot_return_an_end_user_to_an_inadmissible_console`,
`test_workspace_less_session_is_rejected_by_console_profile_without_revocation`,
`test_workspace_required_reads_do_not_provision`.

### DIFY-SEC-06 — Never use the Host header for a security decision

**Rule.** An Origin or redirect allow-list MUST contain configured origins only (with none
configured: loopback only); the request's own host is never added. A response that contains a
URL derived from the `Host` header MUST be `Cache-Control: no-store`; only a document built
entirely from configuration may be publicly cacheable. Endpoints admitting
non-browser callers without `Origin` still validate their credential.
For a browser session exchange that requires `Origin`, verify it before
consuming the grant. Issue the cookie at the receiving API. The request host
can only narrow a configured cookie domain to host-only. Apply the same
domain and path when clearing it. Test a subsequent read at the receiver.
For public discovery of a configured frontend, preserve its deployment path.
When an explicit empty string means the same-origin root, keep it distinct
from missing configuration data or a failed request. Discovery MUST NOT
require an account lookup or issue credentials.
Keep the configured endpoint separate from the switch that enables a
login method. Disabling the method need not remove the endpoint, and
an empty same-origin base says nothing about login availability.

**Why.** The allow-list is the DNS-rebinding defence: a rebinding page makes the request's host
equal to its own origin, so "allow the request host" allows the attacker. A cacheable document
built from `Host` lets one caller poison the URLs served to the next.

**Evidence.**

- `56b627899eb` — "The Origin allow-list holds configured origins only; discovery built from the
  Host header is not cacheable."
- `75dd5162777` fix(api): expose WebApp URL before authentication (#45721)
  added the Console bootstrap field `webapp_url` on the end-user auth branch.
  The configured URL and Console fallback reached main in #47362.
- `b4b37851da7` feat(api): expose Web console endpoint URL in WebApp bootstrap
  (#46590) added the reverse lookup on `linw/snp-911-end-user-auth`.
  `727eb7aa385` refactor(api): remove WebApp account login URL (#46656)
  then removed the derived sign-in link. The base URL and separate
  `account_login_enabled` in app parameters reached main in #47362.
- `39675520cf8` fix(auth): establish personal portal sessions on the Web API
  (#47018) on `linw/snp-911-end-user-auth` moved the portal code exchange to
  the receiving origin. The exchange and shared cookie scope logic reached
  main in #47362.
- `api/services/knowledge_agent/__init__.py` › `knowledge_agent_origin_allowed`;
  `api/controllers/well_known.py`.

**Test case.** `api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_the_request_host_never_enters_the_origin_allow_list`,
`test_discovery_built_from_the_host_header_is_not_cacheable`.
`api/tests/unit_tests/controllers/console/test_feature.py` ›
`test_public_system_features_exposes_webapp_url_without_authentication`,
`test_console_system_features_cannot_default_missing_webapp_url_to_same_origin`.
`api/tests/unit_tests/controllers/web/test_feature.py` ›
`test_public_system_features_exposes_web_console_url` checks both switch
values with a configured base path, an origin and the same-origin root.
`api/tests/unit_tests/controllers/web/test_app.py` ›
`test_get_returns_public_parameters`, `test_parameters_route_returns_console_web_url`.
`api/tests/unit_tests/controllers/web/test_login_handoff.py` ›
`test_oauth_personal_portal_handoff_authenticates_profile_on_web_origin`.
`api/tests/unit_tests/libs/test_token.py` ›
`test_webapp_login_and_logout_only_share_an_applicable_cookie_domain`.

### DIFY-SEC-07 — Rate-limit unauthenticated endpoints atomically, per address and globally

**Rule.** A rate counter MUST be created together with its expiry (`SET key 0 NX EX window`, then
`INCR`; a counter found without a TTL is given one). The per-caller key uses the address returned
by the shared helper `libs.helper.extract_remote_ip`, never a header read locally.
Trust forwarded addresses only when every direct caller is trusted and
the ingress replaces the header with a verified address. Test both direct
and proxied deployments. An endpoint
reachable without credentials additionally has a deployment-wide ceiling whose key cannot collide
with an address. Every attempt counts, valid or not. A refusal is 429 with `Retry-After`.
For escalation, distinguish the initial observation window from the later
penalty. Claim the first event and its expiry atomically. Define how a
concurrent caller that loses the claim is counted. An unconditional
increment or expiry update must not count the first event twice or
extend its window.
Use time to place an attempt in its window, with a separate unique
identity for each attempt. Keep attempt counts separate from delivery
slots. Reserve a slot atomically
before issuing a code or queuing mail. A retried reservation command must
recognise its own slot. If a failed send releases capacity, remove only
that reservation, even after another send starts in a later window.

**Why.** `INCR` followed by `EXPIRE` leaves a counter without expiry when the process dies in
between: that address is blocked forever. A per-address limit alone does nothing when callers
share a proxy address or an attacker rotates addresses; a 429 without `Retry-After` makes clients
hammer.

**Evidence.**

- `e7e8dde32fb` fix(knowledge-fs): group Tidy findings across pages and harden client registration
  limits — "The … counter was INCR then EXPIRE; a crash between them blocked the address for
  good. The counter is created with its expiry, a deployment-wide ceiling bounds abuse when
  callers share an address, and refusals carry Retry-After."
- `api/services/authorization_server/clients.py` › `_count_attempt`.
- `8ac58b0e405` fix: maintenance update (#43897) moved client address
  resolution into opt-in proxy middleware and aligned the bundled Nginx
  header with it. Compose and a standalone API have different defaults.
- `5671e03c877` fix: maintenance update (#43900) replaced separate checks
  and increments for password reset mail with a unique reservation per send.
- `9b2a9260efb` Feat/new saas billing (#14996) used a millisecond timestamp
  as both sorted-set score and member for knowledge requests. Two calls
  in one tick then counted as one.
- `e4dc29f98e3` fix(api): make the 10-minute email IP first-strike window
  take effect (#39479) replaced a write followed by a second increment and
  an hour-long expiry with one conditional write. A lost claim is a second event.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_a_rate_counter_never_exists_without_an_expiry`,
`test_registration_stops_deployment_wide_at_the_hourly_ceiling_whatever_the_address`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_registration_is_limited_by_the_address_the_shared_helper_reports`.
`api/tests/unit_tests/libs/test_helper.py` ›
`test_extract_remote_ip_preserves_trusted_rate_limit_buckets`,
`test_failed_reservation_releases_only_its_own_slot`,
`test_rate_limiter_counts_attempts_within_same_second`.
Gap: freeze the clock and count two distinct requests through each of
`api/services/knowledge_rate_limit_service.py` and the Console's
`check_knowledge_rate_limit` in `api/controllers/console/wraps.py`.
Both still collapse the pair. The shared rate limiter counts both.
`api/tests/e2e_tests/containers/libs/test_rate_limiter_integration.py` ›
`test_expired_reservation_failure_does_not_remove_later_send`,
`test_reservation_command_retry_is_idempotent`.
`api/tests/unit_tests/services/test_account_security_gateway.py` ›
`test_frozen_ip_and_concurrent_hour_claim_remain_limited`.
Gap: use a controlled clock. Check the stored count and expiry after
the first event and compare a second event immediately before expiry
with one at expiry. Only the former should trigger the longer penalty.

### DIFY-SEC-08 — Send outbound requests through the SSRF-safe client and cap what is read while reading

**Rule.** Every outbound HTTP request to a caller-influenced or third-party URL goes through
`core.helper.ssrf_proxy`. Bodies read from the network — inbound request bodies on endpoints
without a session, and outbound responses — are capped while reading: a declared length over the
cap is refused outright and at most cap + 1 bytes are taken from the stream; checking `len(body)`
after a full read is not a cap. Use the smallest applicable framework or operation limit.
If a precheck consumes a stream, give the parser those same bounded bytes. A body exactly
at the limit must still reach the parser intact. Size and media limits are applied before
the download starts. A 4xx/5xx response is an error, never content, and a body that cannot
be bounded is refused.
Choose the client by operation. Only the file fetcher may resolve a signed
file read against local storage after checking the origin, path and signature.
A missing local record then ends the lookup. A generic HTTP node still makes
a proxied request, even for the same URL.
When a metadata probe falls back to GET, close the response without consuming
the body for metadata alone. For an upload, reuse that bounded GET. If HEAD
succeeds, check the subsequent download independently.
If a bounded reader requires identity encoding, request it on the metadata
probe, the download and any fallback. Verify the negotiated representation
after redirects and reject an unsupported encoding before storing content.
For chunked files, check the declared size before reserving a buffer and cap each
chunk and the running byte count. Where a complete file is required, track sequence
and declared length per file. Require a final marker at the exact length and reject
an unfinished file at end of stream.
Request arguments are typed, not `**kwargs` dictionaries.

**Why.** Reading first and measuring afterwards lets one request, or one hostile host, allocate
arbitrary memory in a worker; an error page stored as "the file" poisons everything downstream;
an unproxied request reaches internal addresses.

**Evidence.**

- `api/AGENTS.md` — "route outbound HTTP through the existing SSRF-safe owner in
  `core.helper.ssrf_proxy`".
- `56b627899eb` — "Request bodies and client metadata documents are capped while reading."
- `9af60816e16` fix: enforce webhook body limits and trigger OAuth permissions (#47806) —
  bounded reads without a declared length by the stricter limit and retained the body
  for form parsing.
- `dca4024e577` fix: reject 4xx/5xx responses in download_with_size_limit instead of returning
  the error page (#44333).
- `61e284681bd` fix(files): apply media limits to remote upload preflight (#44273).
- `823ae03a088` fix(remote-files): fallback to get when remote server not support head method
  (#10370) reused the fallback body but left the separate GET after a successful HEAD
  unchecked. `RemoteFileService._read_upload_response` checks both paths.
- `71ffaacb584` fix(api): centralize remote file retrieval (#36399) separated
  file reads from HTTP requests in the workflow node factory.
- `8b0b3f2b670` fix(api): negotiate identity encoding for bounded remote file reads
  (#48215) overrode the pooled client's compression offer on both HEAD and GET.
- `75f203cdb99` fix: validate declared blob size before allocating buffer in chunk merger
  (#42021) moved the size check ahead of allocation. `44b073df57a` fix(rag): reassemble
  chunked online drive downloads (#46126) required ordered, complete files for that
  consumer while retaining support for whole blobs.
- `d8c9889616e` fix(api): only treat Squid-generated 401/403 as SSRF blocks (#44841).
- `7a87a44adba` refactor(knowledge-fs): type outbound HTTP request arguments (#47171).

**Test case.** `api/tests/unit_tests/core/helper/test_download.py` ›
`test_download_with_size_limit_raises_for_error_status`;
`api/tests/unit_tests/services/test_remote_file_service.py` ›
`test_fetch_info_fallback_closes_get_without_reading_body`,
`test_upload_reuses_get_fallback_content_and_returns_signed_result`,
`test_upload_rejects_failed_content_download`,
`test_upload_rejects_body_larger_than_successful_head_claim`,
`test_upload_negotiates_identity_with_compressing_origin`,
`test_upload_rejects_origin_that_ignores_identity`.
`api/tests/unit_tests/core/file/test_remote_fetcher.py` ›
`test_signed_upload_file_url_returns_404_when_record_missing`,
`test_duplicate_signature_query_value_delegates_to_ssrf_proxy`.
`api/tests/unit_tests/core/workflow/test_node_factory.py` › `test_creates_specialized_nodes`.
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_oversized_bodies_are_refused_without_being_loaded`;
`api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_an_oversized_client_metadata_document_is_refused_without_being_read_to_the_end`.
`api/tests/unit_tests/controllers/trigger/test_webhook.py` › `test_streamed_body_limit_returns_413`.
`api/tests/unit_tests/controllers/trigger/test_webhook_request.py` ›
`test_accepts_streamed_form_at_body_limit`.
`api/tests/unit_tests/core/plugin/utils/test_chunk_merger.py` ›
`test_merge_blob_chunks_rejects_declared_size_above_limit`,
`test_merge_blob_chunks_rejects_incomplete_or_invalid_streams_when_required`.
`api/tests/unit_tests/core/datasource/test_datasource_manager.py` ›
`test_stream_online_results_yields_messages_and_returns_empty_dict_online_drive`.

### DIFY-SEC-09 — Never name a resource the caller cannot read

**Rule.** Any list, count or error returned to a caller ("these items are blocked", "some items
are not available") MUST be intersected with what that caller can read before it leaves the
service. Lookups are narrowed to the caller's own set before anything else is asked; ids outside
it are never looked up or echoed.
Apply the same scope inside aggregate queries. Derive both a usage count
and its boolean flag from the same filtered rows.

**Why.** A workspace-wide list in an error or a consent page tells any member the ids and names
of resources they have no access to — an enumeration of other teams' data.

**Evidence.**

- `56b627899eb` — "The blocked knowledge bases shown to a member are limited to those the member
  can read."
- `api/services/knowledge_agent/policy.py` › `blocked_knowledge_bases`.
- `b90fe73c965` fix(api): prevent cross-tenant external API use-check disclosure (#34744)
  scoped the binding count to the current workspace. `template_usage` in
  `api/repositories/knowledge/external_repository.py` returns both values.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_blocked_knowledge_bases_are_only_those_the_member_can_read`;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_agent_access.py` ›
`test_the_consent_page_names_only_blocked_bases_the_member_can_read`.
`api/tests/unit_tests/services/knowledge/external/test_service.py` ›
`test_external_knowledge_api_use_check_in_use_single`,
`test_external_knowledge_api_use_check_not_in_use` check a shared identifier
with both local and foreign bindings, then with only foreign bindings.

### DIFY-SEC-10 — Clients get a fixed, safe message; exception text and secrets stay out of responses and logs

**Rule.** A response MUST NOT contain `str(exc)`, an upstream diagnostic message or a stack
detail: log the exception server-side and answer with a fixed message or a validated public error
object. Streams sent to public callers redact internal detail (retry reasons, provider errors)
according to who is listening. Logs carry allowlisted metadata only (operation id, trace id,
status, error code); tokens, authorisation codes, environment values, query text and document
content are redacted before logging.
A truncated input still discloses its prefix. Inspect the formatted record
with a marker at the start of the input as well as one at the end.
Validate the value of an SDK error code before logging it. A client can put
the entire upstream response in that field when decoding fails. Fall back
to the operation, status and a local reason.
Treat every reversible wire representation of a secret as sensitive.
Base64 provides neither transport confidentiality nor redaction. Check both
the original body and any decoded request object available to observers.
When parsing fails, record a bounded reason and the operation identifier.
Avoid echoing the rejected input. Normal filtering and redaction may
never run on that path.
Check each formatter and exporter with the same exception. A fixed message
can still carry the original error through `exc_info`. Enabling debug logs
must not turn a handled failure into a failed parent span (DIFY-OPS-08).
Use the same safe route label in request, retry and response logs.
Enabling SDK diagnostics MUST NOT opt the caller into logging full URLs.
External trace exports MUST respect the caller's visibility. Scope node selection by
tenant, application, run and invocation origin. A shared run ID or even a matching
application ID does not grant access to a called workflow's internal steps. Keep the
permitted tool inputs and outputs visible at the call boundary.
A destination configured for one application MUST NOT subscribe to all
spans in the process. Pass the selected trace to the exporter or isolate
the subscription and close it when its owner is retired.
Including secrets in an export requires both permission and an explicit request.
Parse the documented opt-in value before loading sensitive fields. For shared
exports, remove credential references from nested tools as well as direct nodes.
When more users need to see whether a service is configured, give the status
list its own field allowlist. Select only the columns needed for display and
identity. Keep credentials out of the read model and the response. Check
the complete response for a populated binding, including nested fields.

**Why.** Exception text carries hosts, SQL, file paths and provider messages to the browser or to
an anonymous webhook caller; logs that echo tokens or environment values turn the log store into
the leak.

**Evidence.**

- `cc4a4ec7963` feat: permission and security fixes (#5266) widened access to
  data source status. The old binding serialiser decoded the credentials.
  The new list returned six fields. #40452 also limited the database read
  to those six columns.
- `d51f52a649b` fix: http authorization leakage (#4146) — masked the configured credential
  header when rendering a request for inspection.
- `b7649f61f84` fix: Login secret text transmission (#29659) used Base64
  for two login fields. The decoder updates Flask's cached JSON in place
  while the request bytes retain the encoded value.
- `76467063181` refactor(tooling,sdk): converge SDK and workspace type-aware
  lint rules (#47723) moved three SDK messages from info to warn.
  All three retained the full URL.
- `d2fe62a9fd7` fix: replace str(e) with generic messages in error responses (#43049) —
  `InternalServerError(str(e))` replaced by logging plus a generic error.
- `50454ab9bd3` fix(trigger): stop leaking internal exception text from webhook 500 responses
  (#44395).
- `b8cceef9618` fix(workflow): redact retry details from public streams (#46517).
- `def04941957` fix(agent): redact shell env values from logged agent backend request (#47394).
- `4ba1292455d` refactor: replace print statements with proper logging
  (#25773) moved invalid OceanBase metadata to a warning. The warning
  still includes the raw value and precedes score filtering.
- `51db59622c9` chore(lint): cleanup repeated cause exception in
  logging.exception replaced by helpful message (#10425) removed redundant
  exception text but added query prefixes to embedding failure logs.
- `ff3cf5681f6` fix(api): attach exc_info=True to 11 logger.debug/info('...: %s', str(e)) sites — sibling of #41066 (DEBUG/INFO level) (#41077)
  moved the exception out of the message and into the log record.
- `f0e0ff79106` fix(hitl): log IM message send rejection codes (#46949)
  separated send stages and HTTP status from the provider code. Slack's
  SDK can synthesise the latter from a non-JSON body.
- `bb01c31f302` fix(api): enhance data handling in RagPipelineDslService to filter credentials
  (#25926) — the non-empty query string `"false"` used to enable secret export. The
  fix required `"true"` and removed tool references inside agent parameters too.
- `4ac22a7316d` fix(tracing): exclude called tool internals from external exports
  (#42823) scoped the MLflow query and checked both export paths with a recursive
  call where the caller and callee shared the same application.
- `301a470e7ab` fix: isolate Langfuse v3 SDK TracerProvider to prevent
  cross-task interference (#36136) supplied a private provider to the SDK.
  The current Langfuse adapter encodes the supplied trace directly (DIFY-EXT-09).
- `26d1e365848` fix(workflow): reject SecretSegment in Knowledge Retrieval and mask sensitive
  segments in OTel/SSE (#47861) (#47862) — preserved the sensitive type until the shared
  converter could mask it for both traces and streamed events.
- `03fe4879a43` fix(knowledge-fs): preserve model settings failure details (#44971) — the allowed
  alternative: a validated failure object with safe copy (DIFY-EXT-03).

**Test case.** `api/tests/unit_tests/controllers/console/auth/test_data_source_bearer_auth.py` ›
`test_list_data_source_auth_passes_context_and_serializes_application_result`
checks the exact response with a service double.
`api/tests/unit_tests/repositories/data_source/test_api_key_auth_repository.py` ›
`test_list_enabled_is_scoped_and_returns_detached_records` checks the selected IDs.
Gap: capture the list query on populated rows and verify its projected columns.
A response check alone would miss a return to loading the whole binding.
`api/tests/unit_tests/core/app/apps/workflow/test_generate_response_converter.py` ›
`test_retry_details_follow_response_visibility`;
`api/tests/unit_tests/clients/agent_backend/test_request_builder.py` ›
`test_agent_backend_log_redacts_shell_env_values_without_over_redacting_metadata`;
`api/tests/unit_tests/controllers/console/auth/test_login.py` ›
`test_password_login_parses_input_and_serializes_cookies` and
`test_email_code_login_decodes_code_and_serializes_tokens`.
Gap: use a synthetic marker and assert neither spelling occurs in captured logs
on a decode error or a later application refusal.
`sdks/nodejs-client/src/http/client.test.ts` ›
"logs requests and responses when enableLogging is true",
"logs retry attempts when enableLogging is true".
Gap: list datasets with a synthetic keyword, retry once and inspect all
three messages. With logging enabled, each currently contains the keyword.
`api/tests/unit_tests/core/rag/embedding/test_cached_embedding.py` ›
`test_embed_query_api_error_debug_mode` and `test_embed_query_redis_set_error_debug_mode`.
Gap: both errors currently put the first ten characters of the query into
the JSON message when debug logging is enabled. Check the message and
stack trace separately.
`api/providers/vdb/vdb-oceanbase/tests/unit_tests/src/dify_vdb_oceanbase/test_oceanbase_vector.py` ›
`test_process_search_results_handles_json_and_score_threshold`.
Gap: use a malformed value with a synthetic marker above and below the
score cutoff. Both warnings currently contain it, even for zero results.
`api/tests/unit_tests/extensions/logstore/test_aliyun_logstore_pg.py` ›
`test_check_port_connectivity_captures_traceback_on_exception`,
`api/tests/unit_tests/extensions/otel/test_redaction.py` ›
`test_logged_exception_keeps_log_location`.
Gap: repeat the handled socket error at INFO and DEBUG with
`ExceptionLoggingHandler` attached. At DEBUG a synthetic marker appears
in text output and the raw span, but is absent from JSON and the redacted
span. The enclosing span changes from `UNSET` to `ERROR`.
`api/tests/unit_tests/core/human_input_v2/im_provider/test_slack_sdk_boundary.py` ›
`test_real_web_client_logs_send_rejection_without_replay`,
`test_real_web_client_preserves_sdk_error_for_non_json_send_rejection`.
Gap: format the captured adapter records with `StructuredJSONFormatter`.
The JSON rejection detail appears in `stack_trace`. The HTML rejection
body also appears in `message` and `attributes`.
`api/tests/unit_tests/services/knowledge_fs/test_product_remote_http.py` ›
`test_json_remote_masks_unregistered_upstream_failure_metadata`.
`api/tests/unit_tests/core/app/apps/common/test_workflow_response_converter.py` ›
`test_stream_responses_mask_sensitive_segments`. See DIFY-SEC-16 for bearer redaction.
`api/tests/unit_tests/services/rag_pipeline/dsl/test_exporting.py` ›
`test_secrets_are_kept_only_on_request`. Gap: compare the exported YAML for omitted,
`false` and `true` query values with a credential on both a tool and an agent's tool.
`api/tests/unit_tests/services/tracing/test_runtime_bridge.py` ›
`test_hidden_child_never_reserves_source_policy_or_changes_root_freeze` and
`test_hidden_child_skip_keeps_normal_root_agent_trace_assemblable` check a separate
source application. Gap: add a recursive call in the same application. Inspect the
delivered spans for the permitted outer call and the absence of both child payloads.
`api/providers/trace/trace-langfuse/tests/unit_tests/src/dify_trace_langfuse/test_provider.py` ›
`test_message_trace_becomes_a_root_observation_and_a_generation`.
Gap: while recording an unrelated process span, export two applications'
traces in turn. Decode the requests and verify that each carries only the
supplied spans and that the process recorder still receives its own span.
Gap: capture records from a failed authorisation callback and assert that the code is absent
from both the message and structured fields.

### DIFY-SEC-11 — Escape or validate caller-supplied values for the syntax they land in

**Rule.** A value from a request MUST be encoded for its destination before use: a `LIKE`/`ILIKE`
term through `libs.helper.escape_like_pattern` with an explicit `escape`; a path or query
component percent-encoded; a path argument that selects a file or asset validated against a
closed set or a UUID type before any lookup.
At a forwarding boundary, check the path segments the receiver will
interpret. Bound both input length and decoding work. Reject a path
if its interpretation is still changing at the limit. Keep this check
inside the registered client (DIFY-EXT-01).
Stored identifiers used in cleanup predicates need the same protection.
For a prefix match, escape the literal identifier before adding the separator
and the one intended wildcard. Use that scope for every affected table.
Bind filter values, including each member of a list, wherever the adapter
accepts parameters. Validate structural names separately against the
destination grammar. Check every search mode at the driver boundary.
Sharing a result mapper says nothing about how each mode built its filter.
Binding a SQL parameter still leaves the search parser to interpret its value.
For plain-text searches use the same plain-text parser and query for matching
and ranking. Accept a query language only where the operation declares one.
When assembling a template, replace only slots in the original template.
Inserted source or data can contain the same markers. Never expand them again.
Reordering the input mapping MUST leave the rendered text unchanged.
When a generated runner embeds a template in another language, serialize it
separately from its inputs and decode it at the renderer. Encoding preserves
quotes and line breaks. Enforce the renderer's sandbox independently.
Check generated links after the final rendering step. A URL-safe identifier
can still be parsed as formatting in a Markdown email.
For spreadsheet exports, protect text cells from formula interpretation
separately from CSV quoting. Apply that protection to a format-specific
projection. Keep stored values and other exports lossless. A reader cannot
tell an escape prefix from a literal one after the values have been merged.
Keep the selected upload category separate from the detected file type. Enforce the
category's extension policy even when the detected type is otherwise permitted.
On strict entry points, reject conflicts between a declared concrete type and
the detected type across transfer methods, for both attachments and file inputs.
An omitted type or a custom extension bucket makes no concrete type claim.
Retain the detected type for downstream processing of accepted custom uploads.
If an extension comes from an object key, derive it from the final component
and agree on whether it includes a leading dot. Check the value passed to
the classifier even if that classifier tolerates extra dots.
Where extensions are case-insensitive, apply the same comparison at
admission, preview and final parser selection, including fallbacks when
content detection is unavailable. Preserve the original object key.
Before storing a shortened name, budget for the final extension and its
separator. Check the complete name and storage key against their respective
limits before writing the blob. Keep a name without a suffix extensionless.
Apply the current extension policy to new uploads. Only when replaying references
from trusted conversation records, restore previously accepted attachments without
rerunning upload validation. Enforce current tenant and file access on every read.
If attachments are disabled, replay may retain just the text.
After transcoding, derive the extension from the actual output type. The server
still validates the upload independently.
Treat a download name as metadata. Allocate a separate storage key for
each generated file, even when two tools return the same display name.
Encode non-ASCII names in `filename*`.
Prefer valid UTF-8 `filename*` over `filename`. Decode the former before taking
and validating the basename. Keep the latter literal. Only an explicit caller
path may authorize replacing a local file.
For browser previews, check the response and stored media types, filename and
extension together. Preserve safe media types.
Default to a download for active content. Only endpoints that explicitly allow inline
SVG may serve it under a script-free sandbox. Use the shared response helper.
For user-supplied graphics in Markdown, sanitise at the point of insertion
into the document. Check the representation used by each preview and export
independently. A thumbnail and its enlarged view can use different sources.

**Why.** An unescaped `%` or `_` turns a search into a table scan or matches everything; an
unencoded token or path parameter changes the URL it was put into; a stored file served inline
runs script in the application's origin.

**Evidence.**

- `0af8a7b958d` feat: enhance OceanBase vector database with SQL injection
  fixes, unified processing, and improved error handling (#28951) bound
  metadata values and full-text document IDs. Vector search validated IDs
  before building its predicate. #39901 tightened both whole-string checks.
- `d33a269548c` refactor(file extractor): file extractor (#1059) folded
  extension case in the browser, both console endpoints and extractor
  dispatch. A later Word fallback still compares the original suffix.
- `07387e9586c` add the filename length limit (#5326) capped the stem
  before appending the extension. Generated import names have the same
  constraint (DIFY-EXT-12).
- `0e92c72ad9d` fix(api): escape LIKE wildcards in snippet keyword search (#44708);
  `85ae1eb1647` fix: fix skill search not escape (#44922).
- `62116c1944b` fix(api): preserve human input approval links in Markdown emails
  (#46722) kept the token's byte length and changed its encoding so emphasis
  markers could no longer split a form URL.
- `bd7b1fc6fbb` fix: csv injection in annotations export (#29462) prefixed
  formula-like questions and answers. The current API transforms a detached
  response, which the browser reuses for both CSV and JSONL.
- `4585cffce1a` fix: Compatible with special characters in pg full-text search.
  (#8921) changed the ranking expression to match the filter's `plainto_tsquery`.
- `7f9884e7a1d` feat: Add option to delete or keep API keys when uninstalling
  plugin (#28201) introduced credential cleanup by plugin prefix. The current
  `PluginService.uninstall` still interpolates that identifier into a pattern.
- `f57fca6430e` fix(api): percent-encode custom tool path parameters (#45965);
  `068b4b8e346` fix(web): encode SSO invite tokens and drop the dead forgot-password page (#47047).
- `0ce0127e7e4` fix(security): reject path traversal sequences before plugin
  daemon forward (GHSA-gvc6-fh3x-89xh) (#35796) checked the decoded path
  before preparing the daemon request.
- `eb0b4fd94c3` fix(code-executor): preserve `{{inputs}}` literals in user code
  (substitute placeholder before code insertion) (#43438) filled the encoded input
  slot first, leaving the inserted source untouched.
- `0b1439fee43` fix(template-transform): use base64 encoding for Jinja2 templates
  to fix #26818 (#30223) kept embedded triple quotes out of the Python syntax.
- `e1a9e0ac294` fix: missing variables in agent prompt (#2395) added sequential
  replacements. The current CoT runner still reinterprets a marker supplied
  by an earlier value when it reaches the corresponding key.
- `52ae152e008` fix(api): reject invalid model provider icon paths (#45445) — "Invalid path
  arguments fail before provider discovery or asset access."
- `cac0d3c33e0` fix: implement robust file type checks to align with existing logic (#17557)
  selected strict checks for both upload paths of workflow Service API calls.
- `b3c326793d4` fix(api): keep detected type for Other File Types uploads (#41292) —
  the custom extension check still applied, but a permitted PDF reached the prompt
  builder as a document instead of being skipped as unknown.
- `70eb98d6c5f` fix(file_factory): drop doubled dot when standardizing
  datasource file extension (#35808) corrected the argument before classification.
- `e8dc7064144` fix(api): "File validation failed" on Chatflow follow-up with custom
  file type + memory (#35891) removed the upload configuration from message file
  restoration while retaining the tenant and access controller.
- `7664ad7149d` fix(web): align avatar file extension with output type (#41662) —
  a browser asked for WebP could return PNG.
- `2524f165252` support config filename in meta for create_blob_message
  (#15605) separated the presented filename from the generated storage
  key. The metadata field changed from `file_name` to `filename` in #19183.
- `22f5af9987c` fix: support non-ascii charactors in filename of the tool files (#19228)
  encoded the attachment name. `79bcc616a75` fix(cli): honor UTF-8 extended download
  filenames (#44313) handled encoded separators and malformed values at the receiver.
- `c903e93e8b5` fix: preserve file preview content type (#37211) kept the PDF type
  while treating each SVG indicator independently. `13ff05db59d` fix(api): harden
  file previews and signed URL renewal (#46505) distinguished sandboxed SVG display
  from general downloads.
- `e61415223b6` fix: xss in render svg (#16433) escaped matching SVG blocks
  before Markdown rendering and disabled SVG code previews. `16b6ffd9156`
  fix: sanitizer svg to avoid xss (#16606) restored the renderer and applied
  DOMPurify at the drawing call.

**Test case.** `api/tests/unit_tests/services/test_snippet_service.py` ›
`test_get_snippets_keyword_treats_like_wildcards_literally`;
`api/tests/unit_tests/core/plugin/impl/test_base.py` ›
`test_prepare_request_rejects_encoded_traversal_with_encoded_separator`,
`test_prepare_request_rejects_path_exceeding_max_length`,
`test_prepare_request_rejects_excessively_encoded_path`.
`api/tests/unit_tests/services/human_input_v2/test_form_delivery_runtime.py` ›
`test_public_email_links_use_the_v2_form_page` resolves the URL extracted
from the rendered email and verifies the original form ID.
`api/tests/e2e_tests/contracts/controllers/console/app/test_annotation_queries.py` ›
`test_export_sanitizes_question_and_answer_without_persisting_changes`.
Gap: pass `+1` and `'+1` through `AnnotationExportApi` and both download
functions in `web/app/components/app/annotation/header-opts/index.tsx`.
Both inputs currently become `'+1` even in the parsed JSONL messages.
`api/tests/unit_tests/services/errors/test_plugin.py` ›
`test_cleans_credentials_when_plugin_found`. Gap: for an ID containing an
underscore, verify that a similarly named plugin in the same workspace retains
its credential, provider binding and model preference. A SQLite check lost all three.
`api/providers/vdb/vdb-oceanbase/tests/unit_tests/src/dify_vdb_oceanbase/test_oceanbase_vector.py` ›
`test_search_by_full_text_paths`, `test_search_by_vector_paths`.
Gap: pass two IDs and inspect the statement and parameters sent to each
driver. Verify both IDs constrain each search and a rejected key prevents
dispatch. A canned result can pass even if the filter is absent.
`api/providers/vdb/vdb-pgvector/tests/unit_tests/src/dify_vdb_pgvector/test_pgvector.py` ›
`test_search_by_full_text_branches_for_bigm_and_standard` checks the standard filter.
Gap: assert both parser calls and bound values, then verify multiword and punctuated
queries against PostgreSQL. A filter-only check would pass before this fix.
`api/tests/unit_tests/core/helper/code_executor/python3/test_python3_transformer.py` ›
`test_inputs_placeholder_inside_user_code_is_preserved`.
`api/tests/unit_tests/core/helper/code_executor/jinja2/test_jinja2_transformer.py` ›
`test_renders_template_with_special_characters` checks the rendered output.
`api/tests/unit_tests/core/agent/test_cot_agent_runner.py` › `test_fill_in_inputs`.
Gap: render `A={{first}} B={{second}}` with `first` set to the literal
`{{second}}` and `second` to `B`. Both key orders should preserve the
literal. Supplying `first` first currently yields `A=B B=B`.
`api/tests/unit_tests/core/llm_generator/test_llm_generator.py` ›
`test_instruction_modify_workflow_uses_last_run`. Gap: compare the stored input
with its copy in the outgoing instruction. For `{{#last_run#}}`, the input
`{{#current#}}` survives in `last_run` but becomes `draft-null` inside
`instruction` when the draft is `draft-{{#error_message#}}` and no error is set.
`web/app/(auth)/signin/_components/__tests__/sso-auth.spec.tsx` ›
"should forward the invite token for %s when present".
`api/tests/unit_tests/controllers/console/workspace/test_model_providers.py` ›
`test_invalid_icon_path_returns_bad_request`;
`api/tests/unit_tests/factories/file_factory/test_builders.py` ›
`test_build_from_local_file_strict_validation`, `test_build_from_tool_file_strict_validation`,
`test_build_from_remote_url_strict_validation`, `test_resolve_file_type_custom_bucket_keeps_detected_type`,
`test_custom_bucket_rejects_disallowed_extension_for_detected_document`,
`test_custom_bucket_document_is_attached_to_llm_prompt`,
`test_custom_bucket_pdf_converts_to_document_prompt_content`.
`api/tests/unit_tests/core/rag/extractor/unstructured/test_unstructured_doc_extractor.py` ›
`test_word_extractor_magic_import_error_fallback_to_extension` covers
lowercase. Gap: fetch identical content from links ending in `.doc`,
`.DOC` and `.Doc` with the same query string. Without `magic`, the latter
two currently reach the DOCX parser. Check the final parser in both modes.
`api/tests/unit_tests/factories/file_factory/test_remote.py` ›
`test_extension_passed_without_doubled_dot`,
`test_extension_falls_back_to_bin_when_key_has_no_dot`.
Gap: with synthetic keys, `folder/data` yields `.bin` but `folder.v2/data`
yields `.v2/data`. The parent directory must not change the result.
`api/tests/unit_tests/services/test_file_service.py` ›
`test_upload_file_publishes_detached_metadata_after_blob_write`.
Gap: check long names with multiple dots, no suffix and a long extension.
With storage and repository doubles, a 200-character stem and 55-character
extension reached the writer as 256 characters. `UploadFile.name` allows 255.
`api/tests/unit_tests/core/memory/test_token_buffer_memory.py` ›
`test_load_detaches_history_before_attachment_and_token_io` checks that restoration
omits upload configuration. Gap: accept a custom JPG, then allow only PDF. Reject
a new JPG, restore the stored image, omit it when attachments are disabled and
reject a mismatched tenant.
`web/app/account/account-page/__tests__/avatar-image.spec.ts` ›
"matches the file extension to the browser output type".
Gap: repeat the format change in `web/app/components/base/icon-picker/index.tsx`,
which still pairs the draft name with the cropped blob's type.
`api/tests/unit_tests/controllers/files/test_tool_files.py` ›
`test_as_attachment_preserves_mime_type`.
`api/tests/unit_tests/core/tools/test_tool_file_manager.py` ›
`test_create_file_by_raw_stores_file_and_persists_record`.
Gap: pass two blobs named `report.txt` through the message transformer.
With SQLite and a storage double both kept the name, with distinct keys
pointing to their respective bytes.
`cli/src/call/render/render.test.ts` › "file resolves download names from %s",
"file refuses to overwrite an existing file it named itself, and keeps the old bytes",
"file overwrites an existing file when --output names it".
Gap: define whether remote imports use the same naming policy. Given a URL
ending in `a.pdf` and a valid `filename*` naming a ZIP, `guess_file_info_from_response`
uses `a.pdf`, while `extract_filename` uses the ZIP name.
`api/tests/unit_tests/controllers/common/test_file_response.py` ›
`test_unsafe_document_forces_download`;
`api/tests/unit_tests/controllers/files/test_upload_file_delivery.py` ›
`test_inline_preview_uses_file_metadata`, `test_active_content_preview_forces_download`,
`test_svg_image_and_logo_responses_remain_displayable_with_scripts_sandboxed`.
`web/app/components/base/svg-gallery/__tests__/index.browser.spec.tsx` ›
"renders safe SVG geometry after removing scripts and event handlers",
"opens and closes a rendered SVG preview".
Gap: assert the input to each view. A harmless `review-label` on a circle
is absent from the inline drawing but survives in the preview image's data URL.
Gap: no guard finds `.ilike(f"%{…}%")` without
`escape=`; proposed: an ast-grep rule in the style of `scripts/check_no_new_*.py`.

### DIFY-SEC-12 — Keep display masks out of secret storage and execution

**Rule.** A secret edit MUST distinguish keeping, replacing and clearing a value. When the
contract accepts a placeholder for an unchanged field, resolve it against the same authorised
record and field. Two absent values do not identify a stored secret. Leave
an omitted optional field absent and reject a keep marker with no stored
counterpart before encryption.
Encrypt replacements with the owning tenant's key. If only a redacted copy
exists, refuse restoration and ask for a new value. Use the field's type and origin
to make this decision. A plain string can legitimately contain asterisks. If a rerun
can change the type, recheck it under the write lock before applying a parsed value.
When validating a masked edit remotely, supply the stored secret on a private
copy. Keep the caller's request masked. At publication, check that the secret
used for validation has not changed (DIFY-DATA-03).
In read-only summaries, derive visible text, tooltips and accessible labels from the
same redacted value. Keep that presentation separate from the editable state.
Where a field promises full masking, use a fixed placeholder independent of
the secret's length and contents. Specify whether it means the field is
secret or a value is present. A caller cannot infer both from the same mask.
For a list response, project each nested item onto its public fields. Copy
credential IDs and names where required without clearing or sharing the
credentials on the runtime object.
If a provider supplies the masking rules, start with an empty parameter
map on the response copy. Populate it only after validation and masking
succeed. An unavailable provider must leave that map empty without
altering the stored configuration or hiding other tools.
Offer a copy action only when the caller is authorised to receive the full value
and the response supplies it. A masked list and a creation result can differ here.

**Why.** Saving an unrelated setting can replace a working credential with asterisks. Restoring
a masked output from history can silently feed that same placeholder into the next run.

**Evidence.**

- `bdbe078630d` fix(mcp): prevent masked headers from overwriting real values (#25722) —
  matched unchanged headers by key against their stored masks before encrypting the update.
- `0633aae7dc3` feat: allow to use IAM Role for Bedrock (#5188) excluded
  `undefined` from the model form's unchanged-secret check. The load
  balancing entry encoder still compares the two values without that guard.
- `f7ac1192ae1` replace the secret field from obfuscated to full-masked value
  (#24800) stopped retaining the ends of longer workflow secrets in responses.
- `badf9baf9bb` Fix/external api update (#9955) restored the stored key in the
  request itself. `api/services/knowledge/external/application.py` now builds
  separate probe settings and passes the expected key to the repository.
- `b501b64f825` refactor(api): isolate trigger OAuth client configuration (#44469) — the
  update resolves hidden fields from the original client and encrypts the resulting parameters.
- `6eb0e834c93` fix(workflow): prevent restoring secret outputs from masked logs (#47770) —
  rejected the reset before reading outputs that hold only a display value.
- `91db2207b33` fix: tool's number and secet input display issue (#16834) masked the
  visible string for a secret tool parameter. The title still read the supplied value.
- `5a8dd147627` fix(web): remove copy action for masked Knowledge API keys (#43868) —
  copying the list response gave users an unusable placeholder.
- `266d1c70ac1` fix: fix custom model credentials display as plaintext (#29425)
  rebuilt each custom model in the provider list with `credentials=None`.
- `f8951d7f57a` fix: api tool provider not found (#2782) let a read continue
  on failure but skipped replacing the original parameters. `2da0db7df5c`
  refactor(api): isolate trial app and workflow detail previews (#42659)
  cleared the response copy before looking up the provider.

**Test case.** `api/tests/unit_tests/controllers/console/workspace/test_trigger_oauth_client.py` ›
`test_credentials_encrypt_mask_and_preserve_hidden_secret`.
`api/tests/unit_tests/controllers/console/app/test_workflow.py` ›
`test_workflow_response_masks_secret_environment_variables` and
`api/tests/unit_tests/controllers/openapi/test_app_workflow.py` ›
`test_env_variable_view_masks_only_secrets_that_have_a_value`.
Gap: project the same saved workflow through both views. Both fully mask
short and long secrets. Console also masks an empty secret while the
OpenAPI view preserves the empty string. Check the editor's interpretation
before reusing either representation.
`web/app/components/header/account-setting/model-provider-page/provider-added-card/__tests__/model-load-balancing-modal.spec.tsx`
› "masks unchanged secrets in the request without changing cached credentials".
`api/tests/unit_tests/services/test_model_load_balancing_service.py` ›
`test_custom_credentials_validate_skips_hidden_secret_without_stored_string`.
Gap: save two existing entries with an optional secret present in only one.
The modal submits keep markers for both. The service test currently expects
the test cipher to encrypt the marker itself when the stored field is missing.
`api/tests/unit_tests/services/model_provider/test_service.py` ›
`test_get_provider_list_strips_credentials`. Gap: serialize the whole list
with two custom models. Require both selected IDs, no secret from either
model anywhere in the response and unchanged credentials on the source objects.
`api/tests/unit_tests/services/app/test_response_gateway.py` ›
`test_mask_record_omits_unverified_tool_parameters_without_mutating_record`.
`api/tests/unit_tests/controllers/console/explore/test_trial.py` ›
`test_unmaskable_tool_parameters_are_removed_from_detail_without_changing_storage`.
`api/tests/unit_tests/services/knowledge/external/test_adapters.py` ›
`test_masked_update_preserves_secret_without_mutating_request`,
`test_masked_update_rejects_secret_rotation_between_probe_and_publication`.
`api/tests/unit_tests/repositories/workflow/test_draft_variable_repository.py` ›
`test_reset_rejects_a_secret_output_before_loading_it`,
`test_update_reports_a_type_changed_by_a_rerun_while_the_value_was_built`.
Gap: assert that a rejected reset never loads the masked output and that an ordinary
string with the same visible pattern round-trips unchanged.
Gap: render `web/app/components/workflow/nodes/tool/node.tsx` with a synthetic secret
and a plain string. Verify that only the plain value appears in text or title attributes,
even when the secret reaches the component without a mask.
In `web/app/components/api-key/__tests__/dataset-api-key-dialog-content.spec.tsx`,
assert that masked rows offer no copy action and only the creation dialog copies
the newly issued key.

### DIFY-SEC-13 — Preserve an explicit credential binding through every handoff

**Rule.** Formatting, queuing and later execution MUST carry the selected credential reference
and resolve it under the original owner and provider. Scope cached values and helpers
bound to a credential by its ID, even for two credentials of the same type.
Scope each layer separately. A per-tenant helper may be shared within
one manager, but a manager can serve several tenants. A row cache also
needs the record kind and ID.
Limit reuse of resolved credentials to the request or run that selected them.
Isolate mutable values on cache insertion and retrieval. When a rotation
must take effect, refresh every layer holding a resolved copy.
Resolve the allowed credential source before consulting a cache. A workspace-only
request MUST NOT use a hosted entry for the same tenant, provider and model,
fall back to hosting or change the provider preference for other calls.
If that binding has disappeared or is no longer permitted, fail closed. A default is
eligible only when the contract permits an unbound request and no credential was selected.
Discover providers using the caller's visible grants, without decrypting or
refreshing secrets for a list. Check every supported authentication mode.
An empty credentials form can still require OAuth. A visible grant does
not prove the credential will work at execution time.
If a provider check is optional, recognise “unsupported” only at that
check. The same error while loading the runtime leaves readiness unknown.
Recheck access after external calls even when the check is unsupported.
Keep transient failures distinct from invalid credentials in both
preflight and execution.
Include a legacy provider name in a credential lookup only if expanding it under
the same provider kind recovers the full identity, including organisation and plugin.
If a shared credential requires a trusted implementation, bind it to the exact package
verified during preparation (DIFY-SEC-15). Reuse that identifier at dispatch. Keep
schema caches and clients separate across package versions and legacy unbound calls.

**Why.** A background refresh can silently start reading a different account's data when a
saved reference is dropped or a deleted credential is replaced with the first available one.

**Evidence.**

- `471fc944551` fix: update Notion credential retrieval in document indexing sync task (#29933) —
  replaced a first-match lookup with the credential id saved on the source.
- `d5a8ace1c4c` fix(rag-pipeline): mark credential-free datasources as authorized
  (#39772) skipped lookup only with no credential fields and no OAuth declaration.
  The catalog now checks visibility instead of fetching secrets (#47780).
- `e3995925d1c` fix(api): align Installed App credential checks with WebApp
  (#45911) on `linw/snp-911-end-user-auth` confined the exception handler to
  the provider check. The distinction reached main in #47362.
- `faaca822e44` fix bug 26613: get wrong credentials with multiple authorizations plugin
  (#26615) — each row needed its own cache-bound helper even when the schema was identical.
- `3fa5204b0cd` feat: optimize performance (#1928) keyed entries by
  tenant, record kind and ID. `296bf443a8c` feat: reuse decoding_rsa_key & decoding_cipher_rsa & optimize construct
  (#1937) kept a single context on the manager. #39933 split contexts by tenant.
- `a9e4f345e9b` fix: ensure correct provider ID comparison in tool provider query (#14527)
  looked up a canonical ID alongside its short name. `resolve_tool_credentials` in
  `api/extensions/application_services/tools.py` now admits the short name only
  after checking that it maps back to the same provider.
- `9400832b2b2` fix: correct plugin indentation (#23228) checked the resolved tool provider
  where a name had been tested as if it were a controller. `bb3aa0178d4` fix: update
  plugin verification logic to use unique identifier instea… (#28608) verified the
  installed package before offering system OAuth credentials to a trigger.
- `a67cd87eb02` refactor(api): establish dataset application boundaries (#41729) — the stored
  document lookup checked the credential against the source and confined the default lookup to
  legacy unbound documents.
- `8d37aeabf59` fix(api): preserve online-drive credential_id in pipeline datasource formatting
  (#46114) — retained the selection when converting both individual files and folder entries.
- `110ed838fce` fix(api): restore tenant OpenAI moderation for non-credit calls (#46671)
  used a per-call provider selection and keyed the model credential cache by source.
- `48e13f65dce` fix: sync 35528 (#35539) cached deep copies in the LLM
  credentials provider and model manager. Clearing a provider catalog
  alone leaves a warm model manager's copy intact.

**Test case.** `api/tests/unit_tests/core/app/apps/pipeline/test_pipeline_generator.py` ›
`test_format_datasource_info_list_online_drive_file_preserves_credential_id`.
`api/tests/unit_tests/services/rag_pipeline/test_rag_pipeline_manage_service.py` ›
`test_catalog_advertises_only_credentials_visible_to_the_actor`.
Gap: use the real credential repository with a private, expired grant. Its
owner can see the grant and another member cannot. Neither read should refresh it.
`api/tests/unit_tests/services/test_installed_app_connections.py` ›
`test_unimplemented_runtime_resolution_is_not_an_unsupported_check`,
`test_unsupported_check_does_not_bypass_permission_revalidation`,
`test_run_and_runtime_reject_failed_provider_checks_like_end_user`.
`api/tests/unit_tests/core/test_provider_manager.py` ›
`test_invalid_credentials_are_not_decrypted_or_cached`.
Gap: use synthetic contexts for tenants A, B, A on one manager and A on
a fresh manager. Only the first and third should share an object. Delete
one model cache entry and verify that the provider entry with the same
ID, a second ID and the other tenant all survive.
`api/tests/unit_tests/core/test_model_manager.py` ›
`test_tenant_only_model_does_not_reuse_system_credentials_from_cache`,
`test_missing_tenant_credentials_do_not_fall_back_to_system`.
Gap: extend `test_model_manager_with_cache_enabled_reuses_stored_credentials`.
Mutate nested data on the first result and on a cache hit. Replace the
catalog for the same tenant and source. A fresh manager must see the
replacement even when the existing run retains the earlier snapshot.
`api/tests/unit_tests/extensions/application_services/test_app_moderation.py` ›
`test_direct_app_routes_input_and_output_to_exactly_one_openai_backend`.
`api/tests/unit_tests/repositories/data_source/test_credential_repository.py` ›
`test_get_for_stored_document_rejects_deleted_or_different_stored_credential`,
`test_get_for_legacy_stored_document_uses_tenant_default_credential`.
`api/tests/unit_tests/domain/plugins/test_provider_id.py` ›
`test_tool_aliases_preserve_organization_and_provider_boundaries`.
Gap: capture the actual lookup candidates for two plugins sharing a provider name.
Only the one identified by the shorthand should search for a legacy credential.
`api/tests/unit_tests/services/tools/test_builtin_tools_manage_service.py` ›
`test_system_client_binds_verified_package_and_reads_rotated_credentials`,
`test_returns_tenant_scoped_credential_entities`.
`api/tests/unit_tests/services/trigger/test_oauth_client_service.py` ›
`test_unverified_plugin_cannot_read_system_credentials`.
`api/tests/unit_tests/core/plugin/impl/test_model.py` ›
`test_model_schema_cache_is_scoped_to_prepared_package`.
`dify-agent/tests/local/dify_agent/layers/dify_plugin/test_layers.py` ›
`test_tools_with_different_package_bindings_do_not_share_a_daemon_client`.
Gap: the tool service listing test returns one row.
Exercise two credentials of the same type for one provider and tenant,
then reverse the listing order with a warm cache and verify both masked results by ID.

### DIFY-SEC-14 — Establish authority before issuing or renewing a file link

**Rule.** Derive the owning tenant from the authorised resource and retain the acting user's
identity separately. Check each limit against the workspace it governs.
On shared upload routes, use one source parser and the same precedence for
quota, permission and storage policy. A source with different extension
rules may still share the editor, quota and size requirements.
Before issuing a private file grant, verify the persisted file kind,
owner and applicable role against that context. An author-selected default
can grant access to a file the caller does not own. At launch and resume,
take these grants only from the execution scope and recheck file existence
and tenant membership. Request fields cannot extend the grant set.
When assembling a prompt from retrieval
results, preview references may select only files already granted to the current run.
Even a file owned by the caller needs that grant. Renewal from embedded links MUST verify the
original signature under the current key. A contract that allows renewal after expiry still
requires an authentic link. Bind the signed path to the configured address for its
recipient. A client-facing preview MUST use the public file endpoint even when the
worker uses an internal endpoint for the same file.
For an account-owned avatar, changing the active workspace alone must not
invalidate ownership. Check uploader identity, role, media type and any
active file scope independently.
Keep an owner's signed preview before assignment separate from the stable
avatar URL. On server revalidation, authenticate and check the current
assignment before returning 304. Neither a 304 nor a HEAD needs to read
the stored image.

**Why.** The caller's active workspace can differ from the one that owns a file. Re-signing
arbitrary references in stored content can give a reader access that nobody granted.

**Evidence.**

- `f93a5b95c65` fix(api, web): scope trial app file uploads to the app tenant (#39149) —
  local and remote uploads retained the caller while using the app owner's tenant.
  Trial uploads check the caller's workspace for document quota and the app owner's
  workspace for the knowledge file size limit.
- `40bf682bea4` fix(console): allow knowledge pipeline local-file uploads with dedicated source
  (#48442) used `FileUploadSource.from_request` for both quota admission and
  persistence. Only the dataset source requires the document extension list.
- `6679e54ceaa` test(file-grants): enforce persisted file ownership boundaries (#46096) —
  varied one owner dimension at a time against committed uploads and tool files.
- `b47d6676f0a` fix(api): preserve default file grants in Web workflow admission
  (#46252) on `linw/snp-911-end-user-auth` passed the trusted grants separately
  from the requested IDs into the admission transaction, retained in #47362.
- `6add64a44d5` fix(api): allow account avatars across workspaces (#40055)
  kept the account check while removing the active-workspace comparison.
- `0677daebd86` fix: serve stable account avatars with Console sessions (#46930)
  validates the assigned upload before evaluating the request's ETag. A fresh
  private cache entry can still be served locally for up to 300 seconds.
- `dc8dd09450a` feat: pass image file to llm (#39848) granted access to images
  identified in tool output. `5d50d5fe8d9` refactor(api): isolate knowledge retrieval
  application boundaries (#44483) restricted the lookup to previously granted IDs.
- `bec4ef6ac70` fix: fix upload for plugin (#41133) — a plugin upload response
  explicitly requested an external preview URL from the file signer.
- `13ff05db59d` fix(api): harden file previews and signed URL renewal (#46505) — extended the
  signature check to message links that previously bypassed it during URL rewriting.

**Test case.** `api/tests/unit_tests/controllers/console/explore/test_trial.py` ›
`test_remote_upload_fetches_once_and_preserves_response_and_actor`,
`test_query_source_takes_precedence_over_form_before_active_workspace_permission`,
`test_knowledge_file_size_limit_comes_from_app_owner_tenant`.
`api/tests/unit_tests/controllers/console/test_files.py` › `test_upload_extension_policy`,
`test_pipeline_upload_counts_against_cloud_document_quota`, `test_pipeline_enforces_knowledge_size_limit`.
`api/tests/unit_tests/repositories/test_file_grant_repository.py` ›
`test_resolve_owned_files_rejects_each_mismatched_owner_dimension`.
`api/tests/unit_tests/services/test_web_workflow_admission.py` ›
`test_author_file_defaults_are_admitted_with_trusted_execution_grants`,
`test_granted_default_files_still_require_current_tenant_scoped_records`,
`test_request_file_ids_cannot_extend_trusted_default_grants`.
`api/tests/unit_tests/services/test_account_avatar_service.py` ›
`test_resolve_still_previews_unassigned_uploads_with_a_signed_url`,
`test_resolve_rejects_missing_or_unowned_file`, `test_avatar_url_builders_respect_the_active_file_scope`.
`api/tests/unit_tests/controllers/console/workspace/test_current_account_avatar.py` ›
`test_matching_etag_returns_304_after_auth_without_reading_storage`,
`test_changing_avatar_invalidates_the_old_url_even_with_its_etag`.
`api/tests/unit_tests/core/agent/test_fc_agent_runner.py` ›
`test_preview_text_cannot_expand_end_user_file_access`, including `owned-but-ungranted`.
`api/tests/unit_tests/services/test_plugin_file_upload_gateway.py` ›
`test_store_adapts_tool_file_to_transport_neutral_result`.
`api/tests/unit_tests/core/tools/test_signature.py` ›
`test_sign_tool_file_for_external_uses_files_url`, `test_sign_tool_file_uri_has_no_origin`.
`api/tests/unit_tests/factories/test_file_url_factory.py` ›
`test_message_refresh_retains_external_host_and_legacy_preview_conversion`,
`test_refresh_expired_preview_urls_preserves_target_and_download_options`,
`test_refresh_never_grants_access_from_forged_urls`,
`test_refresh_does_not_renew_links_signed_with_a_previous_key`.

### DIFY-SEC-15 — Bind a callback to the authorisation that initiated it

**Rule.** A callback using a one-time context MUST claim it atomically before exchanging
credentials. Verify the provider and any pinned implementation against that context. For a
post-login return path, resolve the final target against the allowed application origin
(DIFY-SEC-06) even when the target arrived in saved state. Fall back to a trusted local page
when the target is invalid.
Choose the configured frontend for each step. A sign-in continuation can
belong to Console even when the final destination belongs to the WebApp.
Apply the selected base path once to relative returns and preserve opaque
query values and fragments.
Send authorisation results to the intended opener origin. Before accepting a popup
message, match both its origin and its source window to the pending operation, then
validate the result. A message type alone does not identify the sender.
Protected authorisation pages must retain their framing policy even when
embedding is enabled globally. Match embeddable routes by whole path segment.
Compose `frame-ancestors` and `X-Frame-Options` on the final document response
without replacing unrelated CSP directives. Check allowed child frames
separately through `frame-src`.

**Why.** Concurrent callbacks can both complete the same authorisation. A changed provider can
receive another provider's response, and an unchecked return path can send a signed-in user
outside the deployment.

**Evidence.**

- `a7fe0e3f87a` fix(oauth): redis compatibility (#23959) split the claim into a read and a
  delete. `d7e47538d87` fix: consume OAuth proxy contexts atomically (#46001) restored a single
  operation so concurrent callbacks have one winner.
- `4e5424ed43a` fix(plugin): pin daemon dispatches to package identifiers (#44396) — refused
  the callback when the provider or pinned package changed during authorisation.
- `c68e5e5ed3e` fix(auth): prevent open redirects in post-login flows (#38864) — centralised
  target resolution for sign-in flows. `e5b7281eb94` fix(auth): keep login redirects
  on current deployment (#39013) replaced a fixed Cloud fallback with the local
  root on the client and a path including the deployment's `basePath` on the server.
- `3234b860d86` fix(auth): resolve relative sign-in returns by login mode (#46956)
  on `linw/snp-911-end-user-auth` separated Console sign-in from portal
  returns. Both resolution paths reached main in #47362.
- `b2cbeeae929` fix(web): restrict postMessage targetOrigin from wildcard to specific
  origins (#30690) narrowed the sender's target but retained a wildcard fallback.
  `web/app/components/share/connections/oauth-popup.ts` also checks the sender on receipt.
- `924d787e41c` fix(web): enforce frame ancestors on protected routes (#40124)
  moved device approval into the proxy's response policy and distinguished
  published app paths from siblings with the same prefix.

**Test case.** `api/tests/e2e_tests/containers/services/plugin/test_oauth_proxy_context.py` ›
`test_oauth_context_can_only_be_consumed_once_concurrently`.
`api/tests/unit_tests/services/plugin/test_oauth_service.py` ›
`test_oauth_context_rejects_provider_or_package_changes`.
`api/tests/unit_tests/controllers/console/auth/test_oauth.py` ›
`test_callback_serializes_safe_redirect_target`,
`test_end_user_oauth_resumes_relative_signin_on_console`.
`api/tests/unit_tests/services/test_web_login_redirect.py` ›
`test_personal_redirect_preserves_query_fragment_and_configured_base_path`.
`web/utils/__tests__/login-redirect.spec.ts` ›
"should keep the client fallback on the current deployment",
"should include basePath %s in the server deployment fallback".
`web/app/components/share/connections/__tests__/oauth-popup.spec.ts` ›
"ignores unrelated windows, origins and callbacks without a successful connection ID".
Gap: apply the same sender checks to the generic `openOAuthPopup` in
`web/hooks/use-oauth.ts`. Test that an unrelated message leaves the pending callback intact.
`web/__tests__/proxy-frame-options.spec.ts` ›
"should protect device routes when global embedding is enabled",
"should keep published app routes embeddable",
"should enforce frame ancestors on protected document routes".

### DIFY-SEC-16 — Record the outcome of each delegated request without recording its credential

**Rule.** Once a delegate is identified, the service MUST audit the operation, actor,
non-secret grant or token identifier and outcome, including refusals and failures. Include
only reviewed target fields (DIFY-SEC-10). Opening a stream records admission. Report
completion only when the underlying action has finished.

**Why.** An operator needs to distinguish a refused call from a completed change and identify
the connection responsible. Logging a raw route or request can expose secrets in the audit
trail itself.

**Evidence.**

- `d80a16f715c` feat(knowledge-fs): add Tidy review and agent connections over MCP (#45514) —
  recorded argument errors, denied access, upstream failures and successful tool calls.
- `583615e412f` feat: support personal access token (#45540) — allowlisted target identifiers
  and distinguished an opened stream from a completed operation.
- `e95f4b09b07` feat(api): file transfers, and files over the openapi MCP endpoint (#46847) —
  attributed transfers by id and omitted the token-bearing query from logs.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_mcp_tools.py` ›
`test_every_tool_call_is_written_to_the_audit_log_even_without_a_listener`.
`api/tests/unit_tests/controllers/console/test_personal_access_token.py` ›
`test_pat_business_audit_attributes_success_and_denial_without_secrets`.
`api/tests/unit_tests/controllers/openapi/test__audit.py` ›
`test_personal_audit_targets_exclude_unreviewed_fields_even_with_uuid_values`.
