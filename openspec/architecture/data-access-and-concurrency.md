# Data access, transactions and concurrency

Scope: backend code that reads or writes shared state, including database migrations, caches,
background work, retained events and storage cleanup. These rules apply across requests,
workers and deployments.

Read with `docs/BACKEND_SQLALCHEMY.md`, `docs/BACKEND_DATABASE_SCHEMA.md` and the Consistency
section of `docs/BACKEND_ARCHITECTURE.md`.

## Rules

### DIFY-DATA-01 — Every statement on owned data filters by the complete owner chain

**Rule.** A read or write of tenant-owned rows MUST carry the owner predicates (`tenant_id`, and
the parent resource when rows hang under one) in the statement itself; looking a row up by id and
checking ownership afterwards in Python is not allowed. Owner identifiers are explicit arguments
of every port and repository call. Compose SQLAlchemy predicates with separate `where`
arguments or SQL expression builders. Python `and` and `or` evaluate operands in Python
and can silently drop a predicate. Check the SQL or execute it against mismatched owners.
A file, upload or other artefact created on behalf of a caller
is stored under that caller's identity. Carry the resolved caller's role and record id
through dispatch and resume. A channel can serve several roles, and an external session
id can differ from the owner id. Infer a missing role only when decoding a legacy payload.
For deliberately shared resources, resolve the access grant and resource together.
Use the resource's actual owner for subsequent queries. The caller's workspace and the
workspace on a listing can both differ from that owner. When splitting a read into
phases, specify which admission decisions hold for the request and which facts each
phase must recheck. Moving a check can change when a removal takes effect.
Distinguish fields owned by a reference from fields on its shared target. For an
edit through one reference, specify which changes other consumers should see.
Tenant isolation alone does not confine a change to one document.
For delayed work, carry and revalidate the resource's workspace. A creator can switch
workspaces after dispatch. The worker MUST NOT infer ownership from the creator's current
selection or change that selection. When a large value moves out of its
parent row, pass the same owner explicitly to the storage key builder,
the file record and the reference back to the parent. Crossing a size
threshold must not change who owns the value or who created it.
A typed reference carries lookup coordinates. If a request repeats a mutable name
alongside an id, derive the write key and validation rules from the same scoped row.
An old name may already belong to another id.
After routing among a restricted set of resources, check both original membership
and current availability before using the selection. Validate a provider, resource
kind and name as one catalogue entry, even within a single tenant.
After dispatch, revalidate both the replacement and any original it can modify or
remove. Scope failure writes the same way. Resolve a destination id returned by an
import or copy in the caller's scope **before** sending it to other services.
For a batch spanning owners, match the allowed (owner, resource) pairs before aggregation
or mutation. Separate `IN` lists can admit combinations that were never authorised.
If any required id is missing, abort the whole write. Where the contract permits a subset,
derive mutations, totals and follow-up work only from the matched rows.
If any eligible reference grants access, test for one in scope before applying a row
limit. A single unscoped reference cannot establish that none of the others qualifies.
When checking only new references, compare the required relationship as well as the id.
A change from an optional preview to a required attachment MUST trigger validation
even if the id stays the same. Keep the strongest requirement when deduplicating.

**Why.** An id-only lookup lets a caller who knows or guesses an id read or change another
workspace's data; an artefact stored under the wrong owner is later invisible to the person it
belongs to or visible to someone else.

**Evidence.**

- `docs/BACKEND_SQLALCHEMY.md` › "Enforce tenant_id scoping on shared-resource queries";
  `docs/BACKEND_ARCHITECTURE.md` › Adapters ("Every statement filters by the complete owner
  chain") and Review checks.
- `6c233e05a9f` minor fix: wrong and (#22242) separated the MCP server and tenant
  filters. Python `and` in #22170 could leave only the server id in the SQL.
- `cb4d8ab5eaf` perf(api): batch dataset list detail fields (#42279) grouped documents
  by dataset without checking the tenant. `a67cd87eb02` refactor(api): establish dataset
  application boundaries (#41729) matched tenant and dataset together before counting.
- `ac403098500` perf: optimize save_document_with_dataset_id (#29550) — the batch upload
  lookup required a tenant-owned match for every distinct input id.
- `8e5b0970113` fix(api): remove omitted tenant default models (#42572) —
  the replacement validates all entries before writing. But `_validate_default_model`
  checks provider membership and model availability separately. A model active
  only on provider A can be saved under B and copied into a new Agent snapshot.
- `6a511da325b` fix(api): bind scoped lookups to nested owner refs (#38470) —
  a valid pipeline document said nothing about the original document whose index
  would be replaced. The runner checks each distinct id in the pipeline's dataset.
- `c17a96f02f5` refactor(service-api): extract file preview application service
  (#41732) — a single upload can appear in messages from several apps. Ranking the
  requesting app first fixed false denials. The repository still returns file metadata
  from SQL before checking the tenant in Python.
- `2b5ce196ada` test: migrate test_document_service_rename_document SQL tests to
  testcontainers (#32542) checks the linked upload name. Today renaming one document
  changes the source file name read by another document sharing that upload. The
  second document keeps its own display name.
- `141dadb787c` fix(api): resolve tool file references in workflow results (#48373) —
  text in a result can refer to either a tool file or an upload. The workflow writer
  rechecks an explicit upload even if that id already appeared in the text.
- `ef8544b173f` fix(api): bind dataset operations to owners (#40149) keyed document
  metadata by the field resolved from its id. Today `api/repositories/knowledge/metadata_repository.py`
  uses that same definition to validate values.
- `af382be837b` fix(api): bind remaining RAG resources to owners (#40503) checked the
  router's choice against the supplied datasets and workspace. Since #44483,
  `api/services/knowledge/retrieval/application.py` also rechecks availability.
- `e7380865d86` fix(api): scope segment batch deletes (#38217) — the final delete reused
  the full request after a scoped lookup. It now uses the matched ids and checks ownership.
- `8e0d10bf5e5` fix(api): require trial app registration for reads (#38858) joined the
  trial listing. Today `TrialAppRepository.resolve` returns the joined app's tenant and
  checks usage for the requesting account.
- `a0621558414` test: migrate console app response sessions and ORM models to SQLite
  (#40562) added a scoped reread after copying access settings. Its mismatched-id test
  disabled that external step. Since #42671 the scoped reread precedes inheritance.
- `9d4629c946d` refactor(api): share installed app suggested questions runtime (#42933)
  kept the admitted installation for the request while rechecking the app owner,
  mode and actor. A message page rechecks the installation too.
- `678ce2ab379` refactor(api): pass tenant_id explicitly to workflow
  repositories (#39042) kept the creator separate from the owner across
  synchronous and queued writes, including large node outputs. Draft
  variables still used the creator's active workspace for the file
  reference until #39307.
- `ebb27061390` fix(ops): bind tracing service accounts to the app workspace (#44208)
  resolved the creator's role in the app's workspace. Since #44673, trace recovery
  uses the run's ownership and no longer depends on the creator's membership.
- `99683fe2e89` fix(trigger): store webhook uploads under the trigger end user (#44995).
  `b336b679457` fix(workflow): preserve caller identity for scheduled Agent files (#44796) —
  a scheduled account also uses `SERVICE_API`. Treating it as an end user made upload
  and download disagree on the owner.
- `6679e54ceaa` test(file-grants): enforce persisted file ownership boundaries (#46096);
  `9dbb3edf631` test(api): verify segment ownership rejection with unbound session (#45148).

**Test case.** `api/tests/unit_tests/repositories/trigger/test_app_repository.py` ›
`test_webhook_lookup_requires_complete_owner_chain_and_node`,
`api/tests/unit_tests/repositories/app/test_mcp_server_repository.py` ›
`test_foreign_servers_are_invisible`,
`api/tests/unit_tests/controllers/trigger/test_webhook.py` ›
`test_uploaded_files_use_real_tool_file_storage_and_detached_workflow_inputs`,
`api/tests/unit_tests/core/app/apps/workflow/test_app_generator.py` ›
`test_service_api_preserves_caller_identity_and_file_access`,
`api/tests/unit_tests/core/app/entities/test_rag_pipeline_invoke_entities.py` ›
`test_queue_does_not_repair_invalid_explicit_identity`,
`api/tests/unit_tests/repositories/knowledge/test_document_repository.py` ›
`test_missing_or_foreign_upload_rolls_back_all_creation_writes`,
`api/tests/unit_tests/services/knowledge/metadata/test_application.py` ›
`test_update_uses_canonical_names_and_preserves_partial_values`,
`test_update_rejects_values_that_do_not_match_the_persisted_field_type`,
`api/tests/unit_tests/services/knowledge/segments/test_adapters.py` ›
`test_batch_status_and_delete_only_modify_scoped_segments`,
`test_segment_update_state_enforces_complete_owner_chain`,
`api/tests/unit_tests/repositories/test_trial_app_repository.py` ›
`test_resolve_requires_both_trial_listing_and_app`,
`test_resolve_returns_actual_app_owner_and_account_usage`,
`api/tests/unit_tests/services/app/test_console_gateway.py` ›
`test_copy_rejects_foreign_import_result_before_external_effects`,
`test_copy_finishes_transactions_before_external_access`,
`api/tests/e2e_tests/contracts/controllers/console/explore/test_message_suggested_questions.py` ›
`test_removed_installation_takes_effect_on_next_request`, `test_stale_admitted_resource_is_revalidated`,
`api/tests/unit_tests/repositories/test_message_repository.py` ›
`test_read_revalidates_installation_after_admission`,
`api/tests/unit_tests/core/repositories/test_sqlalchemy_workflow_node_execution_repository.py` ›
`test_init_uses_resource_tenant_when_account_has_no_current_tenant`,
`test_truncate_and_upload_keeps_file_boundary_mocked`,
`api/tests/unit_tests/services/test_workflow_draft_variable_service.py` ›
`test_try_offload_large_variable_uses_resource_tenant`.
Gap: queue the same write on either side of the size threshold. Switch
the creator to another workspace before consuming it. Reopen the parent
and the file reference in a fresh session and check the stored object
key, workspace and creator against the original write.
`api/tests/unit_tests/services/tracing/test_recovery.py` ›
`test_workflow_recovery_does_not_depend_on_the_app_creator`,
`api/tests/unit_tests/services/tracing/test_delivery.py` ›
`test_retry_reads_the_destination_through_the_jobs_workspace`.
`api/tests/unit_tests/core/test_provider_manager.py` ›
`test_replace_default_model_records_preserves_defaults_when_validation_fails`.
Gap: submit two valid providers with their model names swapped. Verify rejection
before any omitted default disappears and check the next Agent snapshot.
`api/tests/unit_tests/core/app/apps/pipeline/test_pipeline_runner.py` ›
`test_run_rejects_original_document_outside_pipeline_dataset_after_async_boundary`
uses a missing original. Gap: persist it in a different dataset and verify both rejection
before the workflow lookup and no change on failure.
`api/tests/unit_tests/repositories/test_message_file_preview_repository.py` ›
`test_get_for_app_accepts_any_message_reference_owned_by_the_app`,
`test_get_for_app_enforces_tenant_isolation` check the repository result. Gap: verify
that the query itself returns no file key for a mismatched tenant.
`api/tests/unit_tests/repositories/workflow/test_upload_file_references.py` ›
`test_explicit_upload_cannot_reuse_a_previous_tool_file_reference`.
Gap: promote a preview to a required upload. Compare the workflow writer with
`lock_added_upload_file_references` in `api/repositories/file/upload_file_repository.py`.
The latter currently subtracts ids alone and skips the lookup.
`api/tests/e2e_tests/containers/services/test_document_service_rename_document.py` ›
`test_rename_document_updates_upload_file_when_present`. Gap: create two documents
in different datasets with one upload and a third with a separate upload of the same
name. Rename each of the first two in turn. Reload display and source names for all three.
Gap: in single retrieval, route to an available dataset outside the supplied set,
then to one whose last document was disabled during routing. Neither should reach
the selected dataset search. Compare with an unchanged candidate.
Gap: batch two owners and their resources with a child whose owner and parent come from
different pairs. Assert that neither aggregate includes it.
Gap: no static check finds a `select(Model).where(Model.id == …)` on a
tenant-owned model without a tenant predicate; proposed: an ast-grep guard over `api/repositories`
with a list of tenant-owned models.

### DIFY-DATA-02 — A helper works inside its caller's transaction; the caller owns the commit

**Rule.** A function that receives a `Session` MUST NOT commit, roll back or open its own
transaction. Stage the rows and `flush()` when generated values are needed. Read any
server defaults needed for the response while the session is open. Without `RETURNING`,
that read may issue a separate query. The unit that made the decision commits once, so
the decision and all its effects persist or fail together. Use an explicit commit or a
transaction context. A commit flushes only objects tracked by that session. Verify both
insert and update paths through a fresh session, including changes to related rows.
Exiting a plain `Session` context discards uncommitted writes. If a legacy
operation commits internally, a later rollback cannot undo that phase. Check compatibility
reads for upgrade writes. State whether an upgrade survives failure of the requested edit
and verify both outcomes separately. One `Session` can span several transactions.
A caught flush failure leaves that session unusable until its owner rolls it back
or discards it. If an operation returns a fallback, isolate any subsequent work
from the failed transaction without resetting the caller's session.
If a signal both initialises related rows and announces success, move the required
writes into the owner's transaction and notify after commit (DIFY-DATA-04). Check
that legacy receivers skip initialisation when the owner has already done it.
For a batch edit, inject a failure after at least one item has succeeded. Check which
edits and batch settings survived before retrying.
When changing connection pools, verify transaction mode on the driver connection.
Check what another connection sees after the first is returned and after reuse.
If a batch continues after a group fails, isolate each independently committed group.
Resolve or roll back its pending writes before processing the next group. Report
committed counts separately from staged or attempted work.
Resolve skip and conflict decisions before committing changes to dependencies
on behalf of that item. If a dependency must change independently, report that
effect even when its consumer is skipped or fails.
For a multi-commit operation that needs compensation, assign a stable attempt id before
the first write. After a lost acknowledgement, reconcile committed state by that identity in
a fresh transaction. Undo only effects attributable to that attempt.
Writes that must be atomic (a parent and its dependants, a batch delete with its
cascade) run in one transaction. For a stored aggregate, compute the old contribution
from the protected row and the replacement from the complete post-edit value. Apply
the difference with the edit, including when only a secondary field changed.
If refusal requires a change (such as a revocation), return the refusal as a value so
that change can commit. If rejection must discard staged writes, propagate it through
the transaction owner's rollback path. A write handler decorated with `@with_session`
commits on every normal return, including a 400 response. `write=False` skips the
decorator's commit. It does not stop a helper from committing. Keep failures serialising
a committed result outside the code that handles rejected edits.
A record
that must survive the caller's rollback needs a separate transaction owner. It MUST describe
facts that remain true if the pending write fails. Never wait for that second transaction
to modify a row still locked by the first. Stage the change with the original write or
finish the first transaction before persisting the outcome independently.
When combining writes, preserve fields owned by other writers and evaluate size limits on the
merged value before writing. Verify that a fresh read sees the same row and related records
as the original sequence. Also check the replacement itself. If a value moves between
inline and external storage, its preview, full read and reference must describe the
same revision. Distinguish a state-only update that preserves the value from a
replacement that must retire a stale reference.
After a bulk update, synchronise or refresh affected ORM instances before reusing them.
Assigning an already loaded value may emit no SQL even when the database now differs.
For columns without deep change tracking, build a replacement before editing nested
values. A frozen model can still hold mutable containers. Copying it after modifying
them can leave the replacement equal to the ORM's original value.

**Why.** A helper that commits ends the caller's transaction early: the next statement runs
outside it or on a closed transaction, a failure in between leaves half of the decision
persisted, and a "missing" row is reported for data the same request just wrote. Replacing
the whole row with an incoming snapshot can erase a binding added independently.

**Evidence.**

- `138c56bd6e4` fix(logstore): prevent SQL injection, fix serialization issues, and
  optimize initialization (#30697) moved `autocommit` assignment from a driver connection
  to the proxy returned by SQLAlchemy's `raw_connection()`. With SQLite the proxy reports
  `True` while the driver retains its original transaction mode.
- `25da7ae0d9e` chore: dep inject for sql session (#36545) — an inner commit
  originally prevented further work in the write context.
- `ab3e4daa958` refactor: explicit DB session propagation across backend paths
  (#38559) allowed a new transaction on that session. In `AppService.create_app`,
  failing a later receiver rolls back the site and installation together but leaves
  the app. Since #42671 the Console creates all three before notifying receivers.
- `46c5364e3c3` refactor(api): migrate console workspace model handlers to with_session
  (#47852) — `update_load_balancing_configs` still commits each configuration.
  Failure inserting the second leaves the first stored without the model setting.
- `d8f3be4bcdb` fix(api): isolate side-effect database writes (#37895) — logging a rejected
  request could commit unrelated changes. The rate limit log now has its own transaction.
- `efaaa82b6f5` fix(api): stage hit-testing query log with flush instead of committing caller
  session (#44084) — a logging helper's `session.commit()` closed the caller's transaction before
  its next lookup.
- `4713c3853b1` refactor(api): bound suggested question runtime sessions (#42968)
  cleared the generation session before tracing. A failed flush during invocation
  could still look like a successful empty result.
- `8023189566d` fix: use caller session for Qdrant annotation bindings (#43543) — vector backends
  now receive the caller's session, which "belongs to the caller and must not be committed,
  rolled back, or closed here" (`api/core/rag/datasource/vdb/vector_factory.py`).
- `77be115f093` critical! insert_explore_app_list_api (#21277) — new recommendations
  joined the app transaction. Edits stayed on objects loaded in a second session, so
  committing the app left the old description in place. #35637 removed the route.
- `2c26f77a255` fix(api): handle missing upload_file_id for tool_file messages (#9756) —
  a compatibility read added an unconditional commit. In `api/models/model.py`,
  `Message.message_files_with_session` still commits unrelated edits even with no files.
- `dc9dd9c5591` refactor(models): remove the App.bound_agent_id and App.is_agent wrappers
  (#41998) kept the legacy `is_agent_with_session` upgrade. It commits the mode change
  before the configuration update, including any other pending writes in that session.
- `906857b28ae` fix: couldn't log in or resetup after a failed setup (#5739) — failure
  cleanup deleted every account, workspace, membership and setup marker. Since #44483,
  `AccountSetupProvisioner` allocates the attempt and account ids before creating either row.
- `60656a60cf3` fix(api): fix tencent summary vector deadlock (#41916) — a second session
  could block on the summary its caller had flushed. The fix staged the error in the caller's
  transaction. Today `SummaryIndexAdapter` commits the attempt before vector I/O and records
  failures separately.
- `4f1a56f0f03` update document and segment word count (#10449) — editing just the
  answer committed the segment before staging the document total. Editing both fields
  counted tokens using the old answer. The segment application now counts the merged
  text and the repository adjusts the parent total in the segment transaction.
- `2738bad1fed` fix(api): keep workflow log cleanup in one transaction (#37897).
- `cd40cde7906` fix tenant not exist (#26066) skipped missing tenants and continued
  after conversion errors. In `api/commands/plugin.py`, an error on the second record
  leaves the first pending. The next tenant's commit can persist both tenants' rows.
- `9c948cdc106` perf(api): write a finished node execution once (#46266) — the combined save
  retains stored binding ids and falls back to separate payload storage if the merged data
  needs truncation. `a45f862fb29` test: use sqlite3 session in
  test_workflow_node_execution_offload (#38728) showed that a linked file takes
  precedence over the inline field on a full read. Both save paths can retain
  that link after a shorter replacement.
- `4ef67fef3a2` refactor(services): migrate builtin_tools_manage_service to SQLAlchemy
  2.0 select() API (#34973) disabled session synchronisation on the reset. Reapplying
  the default clears it because the loaded target still reads `True`. `29f34848cd9`
  fix(tools): scope builtin tool default-credential clear to tenant (#35887) corrected
  the group of users affected. The same selection still alternates between unset and set.
- `d9e90d0fa0c` feat: add new agent (#36284) introduced `JSONModelColumn` for agent
  configuration. Changing a loaded draft's prompt in place and then assigning a deep
  copy emits no update. `api/repositories/agent/agent_drafts.py` assigns a replacement.
- `2df92204e94` refactor(models): pass session into CustomizedSnippet accessors (#40379)
  — an invalid edit raises `BadRequest` through the session decorator. Validation of
  the response runs separately, after the handler's explicit commit.
- `bc675eb0e06` fix(api): populate snippet defaults before response (#45496) — flushing
  the new snippet made version, use count and publication state available for serialisation
  while preserving the caller’s ability to roll back.
- `cbae427a5b1` test(api): bring the data migration import service tests under strict
  pyrefly (#47431) exercised real publication separately from the skip path.
  `_import_workflow_tools` can commit publication before checking for a tool conflict.
- `44a91e344ce` fix(plugin): persist tenant plugin auto-upgrade strategy changes (#35464) —
  the strategy and exclusion writes needed a transaction context to survive session close.
- `fad500af448` fix(api): let MCP chatflow generation commit its session (#44636) — a
  `sessions.begin()` block failed on the next statement after generation committed. A plain
  session lets the controller continue in a new transaction. These phases commit separately.
- `aeb882288dd` — issuing and revoking share the caller's session. Returning a refusal lets
  revocations commit. See `api/services/authorization_server/tokens.py` and
  `api/services/authorization_server/authorization.py` after the extraction in #48071.

**Test case.** `api/tests/unit_tests/models/test_pydantic_model_json.py` ›
`test_frozen_models_remain_shallow_and_nested_mutation_is_not_tracked` and
`test_replacing_the_whole_model_marks_the_attribute_dirty_and_persists`.
Gap: edit `AgentConfigDraft.config_snapshot` on a deep copy made before vs after the
nested change. Check the SQL emitted and reload in another session.
Gap: use `AliyunLogStorePG._get_connection` against the supported backend.
On both a fresh and a reused connection, check driver mode and read each acknowledged
append independently after pool return. SQLite only demonstrates the proxy behaviour.
`api/tests/unit_tests/schedule/test_clean_workflow_runlogs_precise.py` ›
`test_delete_batch_keeps_cascade_in_caller_transaction`.
`api/tests/unit_tests/services/test_message_suggested_questions_generator.py` ›
`test_prepare_isolates_a_caller_transaction_failed_by_a_real_constraint`.
Gap: fail the invocation's flush instead. Inspect the scoped session before tracing.
The trace policy now uses its own session, so a trace can succeed even when the
failed scope survives. Check that the caller's pending edits remain uncommitted.
`api/tests/unit_tests/services/data_migration/test_import_service.py` ›
`test_ensure_workflow_app_is_published_updates_current_workflow`,
`test_workflow_tool_skip_records_id_mapping`. Gap: combine a previously unpublished
draft with a tool name already used by another app. In SQLite with publication
signals muted, the import reported both resources skipped but a fresh session saw
a published version after caller rollback. Repeat with a tool-only import set to fail.
`api/tests/unit_tests/repositories/app/test_mcp_server_repository.py` ›
`test_update_inactive_server_changes_status_only_when_requested`,
`api/tests/unit_tests/services/knowledge/segments/test_adapters.py` ›
`test_partial_qa_update_preserves_answer_and_document_word_count`,
`api/providers/vdb/vdb-qdrant/tests/unit_tests/src/dify_vdb_qdrant/test_qdrant_vector.py` ›
`test_vector_reads_uncommitted_annotation_binding` checks both backend selection paths.
A second connection cannot see the binding before or after initialisation.
`api/tests/unit_tests/services/knowledge/summaries/test_adapters.py` ›
`test_provided_session_is_committed_before_independent_error_persistence`,
`api/tests/unit_tests/controllers/console/workspace/test_snippets.py` ›
`test_create_snippet_returns_database_defaults_without_committing`,
`test_patch_snippet_does_not_persist_a_rejected_update`,
`test_patch_snippet_does_not_report_a_committed_write_as_a_bad_request`,
`api/tests/unit_tests/controllers/console/workspace/test_plugin.py` ›
`test_auto_upgrade_change_and_exclude_persist_through_with_session`,
`api/tests/unit_tests/services/app/test_console_service.py` ›
`test_lifecycle_runs_after_atomic_creation_and_session_close`,
`api/tests/unit_tests/events/test_app_event.py` ›
`test_initialized_app_creation_event_dispatches_without_a_session`.
Gap: fail after staging the installation and separately in a later signal receiver.
Check the app, site and installation by app id through a fresh session in each case.
`api/tests/unit_tests/controllers/mcp/test_mcp.py` ›
`test_execution_reloads_attached_orm_objects_after_identity_preflight` also passes with
`sessions.begin()`. Gap: restore the #44636 case removed in #44483. Commit during generation,
refresh the app, edit it again, and verify both writes through a fresh session.
`api/tests/unit_tests/controllers/common/test_session.py` ›
`test_with_session_write_allows_commit_then_more_database_work`,
`test_with_session_read_mode_does_not_commit`. Gap: stage a change before a legacy
helper commits, then fail after a second change. Check each row in a fresh session
with both decorator settings.
`api/tests/unit_tests/controllers/console/workspace/test_models.py` ›
`test_post_rolls_back_injected_session_on_error` fails the first insert. Gap: fail
only the second, reload both configurations and the setting, then replay the edit.
`api/tests/unit_tests/services/knowledge/admission/test_limits.py` ›
`test_exceeded_rate_limit_is_logged_before_rejection`;
`api/tests/unit_tests/services/knowledge/test_hit_testing_retrieval.py` ›
`test_real_metadata_filter_preserves_retrieval_and_query_history_behavior`;
`api/tests/unit_tests/core/repositories/test_sqlalchemy_workflow_node_execution_repository.py` ›
`test_save_with_execution_data_stores_what_save_then_save_execution_data_stores`,
`test_save_with_execution_data_offloads_values_that_need_truncation`.
`api/tests/unit_tests/models/test_workflow.py` › `test_load_full_process_data_with_file`.
Gap: replace an offloaded result with a small value under the same execution id.
Read the preview and full value in a fresh session after both the combined and split saves.
`api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_a_second_redemption_is_refused_and_revokes_the_grant_and_its_tokens`;
`api/tests/unit_tests/services/account/test_setup_compensation.py` ›
`test_workspace_commit_with_lost_ack_is_reconciled_from_attempt_account`,
`api/tests/unit_tests/repositories/test_installation_state_repository.py` ›
`test_reset_setup_removes_only_the_created_account_workspace_aggregate`.
`api/tests/unit_tests/services/tools/test_builtin_tools_manage_service.py` ›
`test_sets_target_and_clears_only_same_tenant_defaults` switches once. Gap: repeat the same
selection and verify exactly one default through a fresh session after each commit.
For comparison, `api/tests/unit_tests/services/data_source/auth/test_provider_service.py`
› `test_api_key_lifecycle_uses_actor_and_owner_scoped_defaults` repeats the selection.
That repository sets the desired value for each row in a single statement.
`api/tests/unit_tests/controllers/console/app/test_model_config.py` ›
`test_post_uses_one_session_and_rolls_back_when_signal_fails` starts in `agent-chat`.
Gap: start in `chat` with the legacy `react` strategy enabled. After the same signal
failure the configuration pointer stays unchanged and the mode advances to `agent-chat`.
Gap: stage an unrelated edit, read message files and roll back. Verify through another session
that the edit did not persist, both for an empty list and a legacy tool file.
Gap: give one tenant a malformed second Firecrawl record. Process another valid tenant
before and after it in separate runs. Verify identical committed rows and counts.

### DIFY-DATA-03 — Release database connections and write locks before slow work

**Rule.** Network calls (model providers, external APIs, credential validation), long
computation and waiting on a stream MUST run outside open database transactions and write locks.
Read what the work needs, release the connection, do the work, then open a short transaction for
the result. If the result depends on values read earlier, guard the write against changes
to those values (DIFY-DATA-05). Rechecking the row's identity alone cannot detect a
credential rotation during validation.
Before replacing remote state, reject locally detectable conflicts. Repeat the decisive
check in the final write and plan recovery if a conflict arose during the remote call.
A lease and SQL rollback cannot reverse a provider operation.
Once a connection is borrowed, its owner MUST return or discard it even if opening or
closing the cursor, committing or rolling back fails. Commit only on success. A local
exception after a successful statement can leave that statement ready to commit.
Consume cursor-backed results while their connection is still owned. For a batch
consumer that makes remote calls, materialise a bounded page and close its cursor and session
before handing it off. `yield_per` limits fetch size but a
suspended generator can retain both the connection and an entire group of rows.
Check which session actually executes each statement. Exiting a local session context
does not release a connection borrowed by a request-scoped session inside it.
Only the session owner may release it. A helper MUST NOT close its caller's session to free
capacity. A request MUST NOT hold one pooled connection while it opens a second session.
A repository built with the same `Engine` can still borrow a second connection. Check peak
simultaneous checkouts through the configured repository, including optional lookups.
If a response includes staged changes, check that dependent fields see them too.
Measure actual pool use at invocation and at the first provider read. Detaching an ORM
object does not prove that the connection is free. A shared read-only session can still
hold a connection through stream preparation, even if subsequent iteration is detached.
For queued work check both the producer and the worker at each external call.
A write lock covers only the check and the write it protects, including commit. When moving
commit to context exit, trace the exit order. A transaction context outside an external lock
can commit after release, even on an early return. Recheck invalidation order (DIFY-DATA-04).
For exclusive ownership across calls, use a scoped lease (DIFY-DATA-18).
DIFY-DATA-04 defines the exception for broker publication under a claim.

**Why.** Each in-flight request then needs a connection for as long as an external service takes
to answer; at pool capacity every connection is held by a request waiting for a second one and
all of them time out. A lock held across a slow call expires before the work ends and stops
protecting anything.

**Evidence.**

- `docs/BACKEND_SQLALCHEMY.md` › "Keep transaction windows short: avoid network I/O, heavy
  computation, or unrelated work inside the transaction"; `docs/BACKEND_ARCHITECTURE.md` ›
  "Keep external I/O outside open transactions."
- `2b018fade21` fix: transaction hangs due to message commit block during long LLM calls
  (#1206) — flushing alone left the transaction open through generation. Today the transaction
  owner closes the unit of work before the call (DIFY-DATA-02).
- `3c0fbf3a6a2` fix sql transaction error in statistic API (#1586) — the statistics handlers
  moved result iteration inside the connection scope. Today `AppStatisticQueryRepository`
  materialises the mappings before returning them.
- `875249eb00d` Feat/vector db pgvector (#3879) — `_get_cursor` commits in
  `finally`, even on a Python exception. Opening the cursor precedes the protected
  block. Failure there, at cursor close or at commit skips `putconn`. The OpenGauss
  and Vastbase adapters share this sequence.
- `1f58f15bff9` feat: optimize db connections in thread (#1601) — background threads began
  removing their scoped sessions in cleanup. `f073dca22aa` feat: optimize db connection when llm
  invoking (#2774) — generation released database sessions around model work.
- `f2dfa462e14` test: migrate agent runtime sessions and ORM models to SQLite (#40587)
  used the message's `persistent_to_detached` event as the close signal in two runners.
- `be3af1e234d` Migrate SQLAlchemy from 1.x to 2.0 with automated and manual adjustments
  (#23224) switched a dataset lookup from the local session to `db.session`. In SQLite
  the row stayed attached and one connection remained checked out after the block.
  `8fcc864fb76` Post fix of #23224 (#25007) restored the local receiver.
- `49a92f096fc` perf: make command rbac-migrate-member-roles use less mem and make it…
  (#38151) — the iterator buffered one tenant's batches and yielded inside the session.
  The consumer called a remote service while the connection remained checked out.
- `81fd7041297` fix(api): release the request session before Service API handlers run (#46244) —
  the docstring of `_release_request_session_connection` in
  `api/controllers/service_api/wraps.py` states the pool-exhaustion invariant.
- `c2b9c300636` fix(api): stop blocking workflow runs from pinning and exhausting DB connections
  (#46254) — blocking Workflow releases the caller's read transaction before invoking
  the generator. Worker preparation failures reach the waiting caller through the queue.
- `fcfc96ca052` chore: remove stale mypy suppressions and align dataset service tests
  (#34130) captured Advanced Chat response fields before closing the session. In
  `api/core/app/apps/advanced_chat/app_generator.py`, this still happens after
  thread start and before the caller waits. These are distinct points to measure.
- `e6fa1a1dd01` refactor(models): pass session into Conversation.app (#42975) made
  uncommitted app edits visible to history loading. `96f444e3c60` refactor(api): separate
  history queries from prompt rendering (#42967) reused one repository for workflow
  attachments. Its SQLAlchemy implementation still opens a new session for each run lookup.
- `8265d479e07` refactor(api): read API tool providers through short-lived sessions
  (#47418) — `ToolManager.user_get_api_provider` reads the description in the caller's
  session. `ToolLabelManager.get_tool_labels` borrows a second connection, so the same
  response can pair an edited description with the old labels.
- `552817f54cf` refactor(api): migrate console audio handlers to with_session (#47666)
  — Console App audio shares a read session across app and message lookup. The first
  provider read still runs inside it. Agent audio releases its read connection earlier.
- `3b05b5e553c` refactor(api): move account lifecycle into application services (#40438)
  closed the membership read before synchronising workspaces and scheduling deletion.
  `api/tasks/delete_account_task.py` opens its own read transaction and still holds
  it through the Cloud billing call and success email dispatch.
- `150a8276b9d` fix: avoid closing shared session during embeddings (#26830) — the caller
  could still have pending writes. `a8eeb467cc1` refactor(api): stop holding a database
  session across embedding model calls (#45788) separated cache reads and writes into
  short sessions on either side of the model call.
- `a74e12809bc` fix: move remote credential validation outside DB session to prevent …
  (#35350) — `ProviderConfiguration.update_provider_credential` releases the connection
  before validation. A rename that reuses a hidden secret can still restore an old value
  if the secret changes during validation.
- `9f5a7033c60` fix(api): validate builtin tool credentials outside the create lock (#44371) —
  validation "may call external services, so it runs before the lock is taken"; the count and
  name checks stay inside it.
- `a00ac1b5b16` fix(api): fix credential type handling and rebuild subscription transaction
  safety (#30242) checked the new name after replacing the remote subscription. Even
  with the shorter transactions in #44541, a combined rename and rebuild can still
  reach both provider calls before reporting an existing name conflict.
- `4c70bfa8b8c` refactor(api): use sessionmaker in trigger provider service & dataset… (#34774)
  moved subscription commit outside the lock and after cache invalidation. Today the
  subscription service holds the lease while the repository checks and commits the update,
  then invalidates the cache.

**Test case.** `api/tests/unit_tests/controllers/service_api/test_wraps.py` ›
`test_account_admission_releases_request_session_before_handler`;
`api/tests/unit_tests/services/test_app_generate_service.py` ›
`test_workflow_blocking_releases_caller_session_before_the_run`;
`api/tests/unit_tests/services/knowledge/retrieval/test_attachments.py` ›
`test_workflow_retrieval_releases_owned_connections_and_preserves_caller_transaction`;
`api/tests/unit_tests/core/app/apps/advanced_chat/test_app_generator.py` ›
`test_generate_internal_flow_initial_conversation_with_pause_layer`.
Gap: track the same pool at thread start, first worker read and response wait. In
this SQLite test the thread stub starts with one caller connection still checked out.
`api/tests/unit_tests/services/test_account_deletion_service.py` ›
`test_request_deletion_reads_memberships_before_external_sync_and_always_schedules`.
Gap: run the scheduled task too. In a SQLite probe the producer held zero connections
at dispatch. Billing and mail doubles each observed one in the worker, zero after return.
`api/tests/unit_tests/core/rag/embedding/test_cached_embedding.py` ›
`test_model_call_holds_no_database_connection`.
`api/tests/unit_tests/core/agent/test_cot_agent_runner.py` › `test_run_when_no_action_branch` and
`api/tests/unit_tests/core/agent/test_fc_agent_runner.py` › `test_run_streaming_branch`.
Gap: observe pool checkouts as well as detachment. Both SQLite tests still pass if
`close()` is replaced with `expunge_all()` followed by a query. In this control, one
connection remains checked out at model invocation and the first chunk instead of zero.
`api/tests/unit_tests/services/tools/test_builtin_tools_manage_service.py` ›
`test_validates_credentials_before_acquiring_lock`,
`test_commits_credential_before_releasing_lock`.
`api/tests/unit_tests/services/trigger/test_subscription_mutation_serialization.py` ›
`test_concurrent_mutations_wait_for_provider_and_reload_committed_snapshot`.
Gap: compare a rename alone with a rename plus a rebuild. An already taken name
should prevent remote changes. Also introduce the conflict after the provider call
and verify reconciliation against both systems.
Gap: observe the held lease at commit. Force commit to fail and verify the cache
was never invalidated and the lease was released.
`api/tests/unit_tests/controllers/console/app/test_audio.py` ›
`test_text_to_audio_shares_request_session_and_scopes_owned_message`,
`test_agent_tts_keeps_same_account_messages_within_their_app`.
Gap: record pool checkouts when the provider first yields audio on each route and
while consuming the rest. Both routes can release everything by response close.
`api/tests/unit_tests/core/memory/test_token_buffer_memory.py` ›
`test_workflow_history_uses_callers_uncommitted_app`,
`test_configured_workflow_repository_is_reused_for_history`.
Gap: run `TokenBufferMemory.load_history` against the SQLAlchemy workflow repository with
one pooled connection and no overflow. A text turn succeeds. Adding an attachment to
the same turn currently times out before rendering.
`api/tests/unit_tests/core/tools/test_tool_manager.py` ›
`test_user_get_api_provider_masks_credentials_and_adds_labels` stubs the label lookup.
Gap: flush a description and a label change together. Read the detail before commit
using the real lookup and record the peak number of checked-out connections.
Gap: rotate a credential from a second session during a rename's remote validation.
Verify that the rename preserves the new secret or reports a conflict.
`api/providers/vdb/vdb-pgvector/tests/unit_tests/src/dify_vdb_pgvector/test_pgvector.py` ›
`test_get_cursor_context_manager` covers success.
Gap: raise a local error after the first insert and check visibility from another
connection. Separately fail cursor creation, cursor close and transaction completion.
Verify the pool recovers its capacity with no pending writes on the next checkout.
Gap: exercise `api/repositories/app_statistic_query_repository.py` with a connection
that closes on return. Read every result after the repository has returned.
Gap: run the membership migration with the real batch iterator and a one-connection pool.
Assert that the first remote call can borrow that connection before processing the next page.

### DIFY-DATA-04 — Dispatch side effects after commit by default

**Rule.** Cache invalidation, task dispatch and notifications, including signals that trigger
these effects, MUST follow a successful commit, subject to the claim exception below.
Use an `after_commit` hook or dispatch from the caller with values captured before deletion
or expiry. Bind a hook to the transaction that staged the change. Releasing a
savepoint cannot authorise dispatch, and a rolled-back change MUST NOT trigger a
callback when the session later commits unrelated work. Rolling back a later savepoint
MUST NOT cancel an earlier change that the outer transaction commits.
A failed best-effort effect MUST preserve the committed result. If a second
transaction enriches that result, replace the response only after the second commit.
An exception on context exit can leave a locally built response intact. If the contract
surfaces a delivery failure, distinguish it from a rolled-back write. Recheck stored state
before retrying. For required delivery, store the intent in the same transaction and
dispatch afterwards with retries. Distinguish an item removed from the pending set
from a confirmed delivery. A skip may also remove it. Conversely the recipient can
accept the effect before the dispatcher commits its acknowledgement. Define how retries
identify that same delivery (DIFY-DATA-12). If a sender records a dispatch failure,
condition the write on the same attempt still awaiting delivery. A lost acknowledgement
cannot revoke a worker's claim or overwrite a committed result.
For required per-item effects, track which items remain undelivered even after
the source rows disappear. Retry the outstanding work without repeating the
selection. Replaying a bulk delete can find no rows or select newly added ones.
A success report also depends on commit. When moving a transaction boundary outside
an item loop, defer success reports until the enclosing commit. Identify external writes
that can survive failure of a later item and how to reconcile them (DIFY-DATA-17).
In a multi-stage operation, tie each invalidation to the stage that changes its source.
Once that change is durable, a later independent cleanup failure must not suppress the
refresh. Retrying the cleanup may trigger the refresh again.
Trace response construction on both sides of the commit. A projection failure inside
an atomic write must suppress dispatch. An error rendering a committed result cannot
undo a dispatch or establish that replaying the command is safe.

When moving a commit from a helper to its caller, check each signal,
trace and response separately. An unchanged signal inside the helper
can now run before commit. Exercise normal completion and cancellation
with the same forced rollback.

For work triggered by a change, decide from the resolved values
and the snapshot that won the write. A request can resolve to the
existing value, fall back to it or lose a race to the same change.
Recompute the decision on retry. Test the stored value and the
outgoing calls separately, including the case of zero calls.

A synchronous signal receiver that stages rows required for the same atomic change belongs
inside the transaction (DIFY-DATA-02). Pass the caller's session, propagate failures and
keep external effects out of that receiver.

When an existing contract requires rollback of a claim's progress on enqueue failure, the
exception to this rule and DIFY-DATA-03 covers only publication of the claimed batch. Keep
the batch bounded, hold the claim through publication and propagate broker errors. Run the
work outside this transaction. Document which messages can be redelivered after rollback.

**Why.** An effect fired before the commit races it: a concurrent reader re-populates the cache
with the old value for its whole lifetime, or a cleanup task runs before the deletion is visible
and leaves orphans. An effect that fails the call after the commit loses a result that cannot be
asked for again. Rolling back a claim cannot recall messages already accepted by a broker.

**Evidence.**

- `docs/BACKEND_ARCHITECTURE.md` › Business rules ("Trigger side effects after the write commits")
  and the outbox paragraph.
- `ee50a2bcd5c` feat: clear all annotation (#22878) deleted annotations and
  hit histories but omitted the index cleanup performed on single deletes.
  `51a6b9dc576` hotfix: clear_all_annotations should also execute
  delete_annotation_index_task just like delete_app_annotation (#23093)
  restored cleanup before commit. Since #43807, the command sends one task
  per matched ID after commit. A failure partway through leaves the remaining
  IDs only in memory. Repeating the delete cannot recover them.
- `56b627899eb` — "a rotated access token is refused at once (cache invalidated after commit,
  bearer compared with the current hash)"; `api/services/authorization_server/tokens.py` ›
  `_invalidate_after_commit`.
- `669c8c3cca7` some optimization for admin api key, create tenant and reset-encrypt-key-pair
  command (#3013) committed each workspace separately. `25c69ac5408` one example of Session
  (#24135) moved the transaction around the loop. `api/commands/system.py` still generates
  each key pair and prints success before a later workspace can abort the whole transaction.
- `bdd8a35b9de` feat: add mcp tool display directly (#30019) fetches tools after
  creating the provider. `ToolProviderMCPApi.post` builds its updated response inside
  the second transaction. A failed commit can return tools absent from storage.
- `cf00ee42f53` send knowledge base auto disable notification (#12126) added the
  `notified` update, retained by `b9c300d5701` chore(api): migrate mail task and OAuth
  data source to use Session(db… (#35235). It also marks skipped sandbox entries. For an
  eligible workspace it calls the sender first. If the flag update rolls back, the
  next sweep sends the same notification again.
- `c5aadfe5572` fix(api,billing): invalidate vector space cache after cleanup (#39404)
  scheduled a usage refresh after vector cleanup. Since #44483, document cleanup requests
  it before a later relational commit can fail. A retry may see fewer index entries.
- `8857292ad7b` fix(dify): retry failed archive deletion instead of reporting success (#44061)
  — the service persisted `FAILED`, but a normal return signalled success to Celery. The task
  now raises `ArchiveStorageError` so the configured backoff applies.
- `a67cd87eb02` refactor(api): establish dataset application boundaries (#41729) kept
  dispatching indexing jobs if response loading failed after document creation committed.
  Since #44483, the repository builds the projection before commit. The application
  formats it after dispatch.
- `06b8640c4ae` fix(api): discard index entries of documents deleted during indexing (#44364) —
  the service captured ids and sent the signal after commit. Since #44483, the repository
  returns a cleanup job after commit and the application service dispatches it.
- `94f8e486478` Refactor update dataset (fix #21401) (#21402)
  preserved the old embedding model on provider failure but still
  queued an index update, as its predecessor did. The test for no
  task counted database updates. Since #44483, the application
  compares the resolved model with the snapshot on each attempt.
- `83ea931e3cf` refactor: optimize database usage (#12071) moved
  message commit to the stream handler. The helper still emitted
  `message_was_created`. The trace now follows commit, but the signal
  timing still depends on the completion path.
- `013b328555d` fix(agent): complete ownership-aware deletion lifecycle (#40888)
  scheduled retirement checks after snippet deletion. A one-shot `after_commit`
  listener in `api/services/snippet_service.py` can still run on savepoint release
  or a later transaction if the caller reuses the session. Retirement checks for
  surviving owners again (DIFY-DATA-17).
- `68609e1b093` feat(evaluation): add Evaluation workspaces and execution (#46141) —
  the worker checks its lease before publishing a result. Both start and manual retry
  in `api/services/evaluation_service.py` can still mark that run failed after the
  worker commits if the sender then reports a timeout.
- `e3ab88f6dea` feat: dispatch New Agent Beta eligibility checks (#40725) paired
  one-shot commit and rollback listeners. The campaign was retired in #43918.
  `EvaluationService.stage_target_evaluation_cleanup` still uses that pattern.
  A later savepoint rollback can suppress file cleanup even when deletion commits.
- `40b63445c13` fix(evaluation): pass session when converting workflow kind (#46681) —
  the conversion now passes its session to the same receivers that write trigger bindings
  during publication.
- `17686733f7d` refactor(api): isolate trigger schedule runtime (#45941) — the poller holds
  `SKIP LOCKED` claims through publication. A failed send can leave a prefix of the
  batch queued. A failed SQL commit can leave the whole batch queued and due again. See `openspec/specs/trigger-schedules/spec.md`.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_the_old_bearer_leaves_the_cache_only_after_the_rotation_is_committed`,
`test_a_cache_outage_after_the_rotation_committed_neither_loses_the_new_tokens_nor_keeps_the_old_one`;
`api/tests/unit_tests/services/knowledge/datasets/test_adapters.py` ›
`test_update_model_provider_calls_run_after_snapshot_session_is_released`,
`api/tests/unit_tests/services/knowledge/test_dataset_task_gateway.py` ›
`test_dataset_index_tasks_publish_only_after_commit`.
Gap: wire the task adapter into the update test. Have a concurrent
writer install the requested model during resolution. Verify the
retry queues neither vector nor summary work. Without the competing
writer, verify one call to each task for a model change.
`api/tests/unit_tests/services/knowledge/indexing/adapters/test_execution.py` ›
`test_document_deleted_during_its_keyword_write_leaves_no_orphan_keywords`;
`api/tests/unit_tests/repositories/knowledge/test_document_repository.py` ›
`test_response_materialization_failure_rolls_back_the_creation_transaction`.
`api/tests/unit_tests/core/app/task_pipeline/test_easy_ui_based_generate_task_pipeline.py` ›
`test_stopped_message_trace_follows_commit_unless_agent_worker_owns_it`.
Gap: fail after flush and read the answer from a new session. The old
answer remains. With the Web ownership check off, Chat completion,
Chat stop and Agent completion have already sent the signal. Agent
stop and Chat with the check enabled have not. Verify the signal,
trace and terminal response independently.
Gap: also fail `DocumentResponsePresentationAdapter.creation` after dispatch. Replay the
same upload with `duplicate=False` and check the stored document ids and dispatched ids.
This path can create and dispatch a second document.
`api/tests/unit_tests/services/knowledge/indexing/adapters/test_cleanup.py` ›
`test_parent_child_cleanup_refreshes_billing_before_relational_commit_failure_and_retry`;
`api/tests/unit_tests/services/test_annotation_command_service.py` ›
`test_publish_failure_propagates_without_rolling_back_committed_write`.
Gap: enable indexing and delete three rows. Fail publication of the second task
before the broker accepts it. Check the queue after recovery for the two missing
IDs and for duplicates of the first. Repeating either bulk command currently
adds no messages.
`api/tests/unit_tests/services/test_evaluation_service.py` ›
`test_stage_target_cleanup_does_not_stop_tasks_after_rollback` commits again
on the same session.
`test_retry_failed_run_redispatches_snapshot_and_keeps_checkpoints` records the send.
Gap: on first dispatch and retry, commit the worker's result in a separate session
before raising a sender timeout. Re-read the run, its result link and the file count.
Gap: use the fixture in
`api/tests/unit_tests/controllers/console/datasets/rag_pipeline/test_rag_pipeline_runs.py`
with a published local file source. Leave the dataset's nullable `chunk_structure`
unset. Retry after the 400 and count the documents, execution logs and dispatches.
In this fixture each attempt commits and dispatches before response validation fails.
`api/tests/unit_tests/services/test_snippet_service.py` ›
`test_delete_snippet_releases_last_owner_and_retries_archived_agent_cleanup_after_commit`
covers a successful commit. Gap: repeat with rollback followed by session reuse,
then with savepoint release followed by outer rollback. Verify both the callback
count and the persisted owner binding.
`api/tests/unit_tests/services/test_evaluation_service.py` ›
`test_stage_target_cleanup_deletes_result_file_after_target_deletion_commits`.
Gap: after staging cleanup, roll back a new savepoint and commit the outer transaction,
then reverse the two outcomes. Check the run, file row and storage calls separately.
`api/tests/unit_tests/services/test_evaluation_workflow_service.py` ›
`test_convert_published_workflow_kind_updates_only_active_version`,
`api/tests/unit_tests/events/event_handlers/test_app_trigger_publication.py` ›
`test_publication_and_registration_share_callers_transaction`;
`api/tests/unit_tests/services/trigger/test_schedule_runtime.py` ›
`test_publish_failure_rolls_back_next_run_and_releases_claims`.
Gap: fail the second send, then separately fail the commit after both sends. Check
both plans are due again and count queued copies per plan after the next poll.
`api/tests/unit_tests/schedule/test_mail_clean_document_notify_task.py` ›
`test_mail_clean_document_notify_task_uses_owner_locale_and_dataset_counts`.
Gap: compare sender calls and stored flags for a skipped workspace and a send followed by
a failed commit. Run the task again and check which notifications can be repeated.
`api/tests/unit_tests/commands/test_system.py` › `test_reset_iterates_all_tenants` covers success.
Gap: in `api/controllers/console/workspace/tool_providers.py`, fail the second
commit after successful tool discovery. Compare the Console response to a fresh read.
Separately, change the URL during discovery. Tools from the old URL must not replace
those saved for the new one (DIFY-DATA-05).
Gap: fail key generation for the second workspace. Compare the first workspace's stored key
material, committed public key and CLI output after rollback.

### DIFY-DATA-05 — A check and the write it guards are atomic, by a named mechanism

**Rule.** When a write depends on state another writer can change (still exists, still owned,
count below a limit, name unused, value unchanged, token unspent), the check and the write MUST
be made atomic by one of: a database constraint translated into the slice's error; a conditional
write that checks whether the condition still holds; a suitable row, file or distributed lock
held across both, with the state re-read after the lock is taken. A one-time value (authorisation
code, OAuth state, proxy context) is consumed with a single atomic operation (`GETDEL`,
`SET … NX`), never read and then deleted. The port's documentation names the mechanism.
Check whether the driver retries writes after a lost reply. A single atomic command
may then run twice. Where correctness depends on a count or on knowing which caller
won, use a stable operation identity to reconcile the result or disable ambiguous
retries and handle the unknown outcome.
When replacing a lookup and edit with one `UPDATE`, preserve the missing-row contract.
If a match is required, distinguish a missing target from a matched row already holding
that value. Check what the driver counts before relying on `rowcount`. An unknown count
is neither success nor a known miss. For an idempotent assignment, a scoped read of
all required values in the same transaction can confirm the desired state. It cannot
prove this attempt made the transition or earned the right to dispatch a one-time effect.
A required transition that lost its precondition is a conflict. For a refresh, a newer value
can make the write unnecessary. Keep the condition on the write even when a cache normally
suppresses competing refreshes. When the write is skipped, a caller reporting persisted
state MUST NOT present its rejected proposal as the stored value. If only the latest
attempt may publish, its version MUST survive storage and distinguish successive attempts
even when the payload is unchanged.
A timestamp can round-trip correctly and still collide at the database's precision.
Check ownership independently for a late database compensation and for lease release.
A token protecting the lock cannot distinguish two database writes by the same actor.
For first or last activity, define the qualifying event and compare its occurrence
time in the write. Retries and late delivery can reverse commit order. Where a
removal hides earlier activity, preserve the newest removal time across delayed
duplicate removals too.
For delayed writes, specify whether a successful result may replace an intervening edit.
Rechecking ownership and deletion does not decide precedence. Test a change of target
separately from a new revision of the same target. If the edit invalidates pending
work, check the relevant revision when applying the result.
For optimistic updates, compare the fields covered by the version token with those
that the request can replace. Protect independently edited fields missing from the
token by preserving or merging their current values, or checking their own revisions.
Use the version of the snapshot the writer edited. A background refresh cannot
safely advance the token on an unsaved draft. If a multi-step save requires a new
revision, distinguish changes from the completed step from intervening edits.
A draft hash need not cover everything that invalidates prepared work. At publication,
also recheck the active binding and any settings used during preparation. Define whether
re-encoding an unchanged object invalidates the preparation.
For a delegated save, distinguish the selected writer, its readiness and acknowledgement
of the persisted revision. Define whether the next operation takes the latest committed
state or exactly that revision. If it requires the latter, bind the revision to that
operation and verify it under the write guard.
Check the equality used by the guard on each database. A case-insensitive collation
can equate distinct opaque tokens. Compare them exactly in the predicate or under
the lock. Use structural equality for JSON when the contract compares objects.

For a batch subject to a quota, count the net increase in each limited resource under the
same guard as admission. Deduplicate by the write's identity rules. Include live reservations
in usage without charging a resend twice. Creating a membership need not create an account.
When work is charged after it starts, check admission and accounting separately. An atomic
increment can record two uses accurately even when only one slot remained. For a hard limit,
reserve capacity before starting and release it on failures the contract does not charge.
Distinguish a first use with no counter row from an existing counter at zero.

A lock protecting a count or `MAX + 1` allocation MUST cover a stable key shared by all writers,
even for an empty set. For example, lock the parent `FOR UPDATE` before counting its children.
If a committed number must survive deletion, a locked maximum over surviving rows
still permits reuse. Retain the highest number issued per owner. For transactional
numbering, advance it with the insert and roll both back on failure. Keep legacy
unnumbered rows distinct from a counter at zero.
Explicit and generated names share the same uniqueness constraint. After remote
validation, resolve conflicts at the write. Retry allocation only for a generated name.
Distinguish competitors from writers that only share prerequisites. On databases where
shared row locks block invalidation through commit, use them to protect read-only ownership
or publication checks. Arbitrate conflicting writes at the actual target, including the first
insert. Verify both that invalidation waits and that independent saves can finish.
When disjoint batches update one shared index, serialise the merge at the index key
or use a conditional write and recompute on conflict. Source row locks alone cannot
protect the combined result. For a shared file, hold one lock from reading the latest
document through replacing or deleting it. An atomic rename alone can still lose another
writer's changes. In asynchronous code, wait for the protected work to finish or fail
before releasing the lock in `finally`.
After a wait, read current values under the lock. Use a fresh session and transaction after acquiring an
external lock, or a current locking read that projects the columns or refreshes cached ORM
objects. Preserve the caller's transaction (DIFY-DATA-02).
Recompute the required writes from the complete request and the rows read under the
lock. A cache hit before waiting must not exclude an item from reconciliation.
For a partial update, carry the supplied fields into the transaction. Write only those
fields or merge them into the locked row. A fresh read cannot protect omitted fields
if the write still replaces them with values copied before the lock.
Writers locking overlapping sets MUST acquire locks in a consistent order or partition
work by the keys actually written. Different parents may share a child. If separate
workers can still write it, coordinate that write or make it idempotent.
If the database aborts a transaction, retry only recognised transient conflicts in a fresh
transaction with a bounded attempt count. End the write retry at commit. A later failure
refreshing the result belongs to a new transaction. Replaying even an idempotent assignment
can overwrite an intervening edit. Test rollback after a write has executed inside
the transaction. A failure before the first write can exercise the retry without testing
rollback.

**Why.** Check-then-write across two statements lets two requests both pass: a one-time code is
redeemed twice, a revoked record is written to again, a per-tenant limit is exceeded. Writers
that take locks in opposite orders can deadlock even when each update is atomic. A repeated
query can still return pre-lock values from an earlier snapshot or the ORM identity map.

**Evidence.**

- `docs/BACKEND_ARCHITECTURE.md` › Consistency; `docs/BACKEND_SQLALCHEMY.md` › "Protect write
  paths with concurrency safeguards".
- `7aba539e820` feat: app deployment v2 (#39829) — atomically advanced a per-app
  counter when publishing and constrained non-null version numbers to be unique
  within the app. PostgreSQL returns the number directly. MySQL reads it under
  the upsert's lock in the same transaction.
- `d315ae3b809` fix: change store apis to async (#37329) — `withLock` uses
  `return await body()`. Returning the promise directly starts the unlock while
  the file operation is still pending.
- `3adc3398146` fix(cli): serialize token file updates (#44329) and `b2455705bf8`
  fix(cli): change local YAML files only through a locked update (#44375) — separate
  stores writing different accounts could replace each other's tokens. `YamlStore.update`
  passes the latest content to a synchronous callback while holding the file lock.
- `9fbd9dcd337` refactor(api): isolate native webhook runtime (#45912) — a publisher
  could delete a binding between a cache hit and lock acquisition. The waiter reread
  the table but only created bindings for earlier cache misses. The repository now
  locks the app and compares every requested node id with the stored bindings.
- `d7e47538d87` fix: consume OAuth proxy contexts atomically (#46001) — `redis.get` followed by
  `redis.delete` became `redis.getdel`.
- `27e484e7f83` feat: redis add retry logic (#34566) — the client can retry after a
  response timeout. Replaying `INCRBY` can count one request twice. A repeated
  `SET … NX` can report failure even when the first send acquired the claim.
- `aeb882288dd` — "An authorization code redeemed twice at the same moment is now refused and the
  grant revoked": the "used" marker is reserved with `SET … NX EX` before anything is issued.
- `56b627899eb` — "A grant update checks and writes under one row lock"; `aeb882288dd` — "updating
  an expired grant is a 404, not a crash".
- `9f5a7033c60` — the count limit and the name are checked inside the lock.
- `3a467d1d63b` fix: member invite limits with dedup, locking, and accurate new-member counting
  (#36512) — invitations began counting new members under the workspace lock. The current
  service also distinguishes pending invitations from new memberships and new accounts.
- `b09691e5d23` refactor(api): isolate trial app usage writes (#40208) separated the counter
  from the caller's transaction. `TrialAppRepository.record` still reads then writes the count.
  [Trial execution](../specs/explore-recommendations-and-trials/spec.md) allows an unrecorded
  first use even at a zero limit and calls out the non-atomic increment.
- `82186946916` fix: improve workflow run archive idempotency and batching (#38027)
  added a run index per shard. Two archivers can lock different runs, read the same
  index and each publish a replacement that omits the other's bundle.
- `5d50d5fe8d9` refactor(api): isolate knowledge retrieval application boundaries
  (#44483) — document retries use a unique lock token but truncate `processing_started_at`
  to seconds. In a controlled replay, the first worker failed and released its lease.
  An old dispatch timeout then marked a second accepted retry in that second as failed.
  Its message found no active retry, leaving its producer lock and owner marker in Redis.
- `ca7065e69b6` fix(api): compare datasource credentials as JSON on MySQL (#44039) — an
  "update if unchanged" guard compared a JSON document with a string on MySQL.
- `b501b64f825` refactor(api): isolate trigger OAuth client configuration (#44469) —
  `TriggerOAuthClientRepository.save` locks the scoped row and compares the stored
  ciphertext exactly in Python, alongside the enabled flag.
- `5081e0ce3e6` fix(runtime): collect shared Agent, shellctl, and API fixes (#47230) —
  on `rowcount == -1`, the tool credential repository checks the ciphertext and expiry
  under the original ownership predicates before committing. A mismatch raises an error.
- `48eb5900653` feat: optimize last_active_at update (#1083) checked the loaded account's
  activity time to skip frequent updates. `888483a2f80` fix: user token (#36930) also checks
  the cutoff in SQL. During a Redis outage, a delayed writer can still set its detached
  account's timestamp even when the database retains a newer one.
- `2c0f0493b95` feat(api): record End User onboarding at login handoff (#47019) —
  the branch recorded the earliest successful handoff, independent of redemption
  and subsequent App use. Mainline #47362 kept the conditional write but added a
  nullable column directly instead of renaming the branch's earlier usage column.
- `55501cf62bf` refactor(api): share conversation rename service and repository (#43991) —
  automatic rename rereads the title on generation failure. On success it checks scope again
  and can replace a title manually saved during generation.
- `27b084c4d4e` fix: reduce db roundtrips of message update (#36213) — the direct update
  dropped a missing-message error. In `api/core/app/apps/advanced_chat/generate_task_pipeline.py`,
  the start handler still emits a response when no message matches.
- `6b1ad634f15` fix(workflow_run): sequence_number race. (#21228) — removed a redundant
  per-app sequence computed from the maximum in a separate session. Where positions are
  required, `api/repositories/knowledge/segment_repository.py` locks the document first.
- `eeff2c01b13` fix(dataset_service): refresh session snapshot before UploadFile lookup
  (#41840) — a repeatable-read snapshot hid a committed upload. The current
  `api/repositories/knowledge/document_repository.py` uses a locking read so the caller
  keeps its lifecycle lock through commit.
- `9547c33067f` feat: add end-user authentication and connections (SNP-911) (#47362) —
  `api/repositories/installed_app_connection_repository.py` takes shared locks on the owner
  chain and published graph in a fixed order. A unique key and a fully scoped update protect
  the member's configuration without serialising every writer in the workspace.
  In `api/repositories/app/console_repository.py`, usage advances monotonically,
  but a delayed removal can overwrite a newer removal time under the row lock.
- `b673560b92c` feat: improve multi model credentials (#25009) generated names
  by incrementing the largest suffix. Today `ProviderConfiguration` checks or
  generates the name before validation. A competing save during validation can
  take the name before the insert, leaving two rows with that name for one provider.
- `c8ed584c0e8` fix: adding a restore API for version control on workflow draft (#33582)
  restores stored variables along with the graph. An App draft's `unique_hash` covers
  the graph alone. After a variable-only restore a delayed full sync can overwrite the
  restored conversation variables. A graph-only sync preserves them.
- `f63dcf2385f` refactor(rag): isolate console workflow use cases and secure DSL imports
  and shared templates (#47780) includes variables in the RAG draft hash. Publication
  checks the serialized draft and active workflow under lock. A competing publication
  or reordering graph object keys can invalidate preparation without changing the hash.
- `12c1b4b2d6a` refactor(agent): migrate workflow composer saves and remove gateway
  (#47635) — a save to roster compares the prepared source again under lock.
  A version save checks the publication App id. This protects the destination
  of authorised bindings but allows a new revision on the same App.
- `fd2db631842` feat: KnowledgeFS and New Knowledge (#44165) — the upload editor
  keeps the opening snapshot required by [source editing](../specs/knowledge-sources/spec.md).
  The connected source editor pairs the old name with a refreshed version in its PATCH.
- `6022939bf0f` fix: prevent hidden-tab collaboration leader from saving stale drafts
  (#38997) — a connected editor can have a frozen canvas. A directed save imports
  the requesting editor's snapshot and acknowledges the saved hash. Publication
  waits for success, then locks and copies the current draft without checking that hash.
- `485fc2c416c` refactor(api): type Tenant custom config with TypedDict and tighten MCP
  headers type (#34670) — an omitted branding flag kept its previous value. Today
  `WorkspaceService.update_custom_config` fills omitted fields before the repository
  locks the workspace. Saving a flag can restore a logo another request just cleared.
- `b0b0cc045f6` add mutil-thread document embedding (#3016) split documents into fixed
  batches. `e84bf35e2ac` fix: same chunk insert deadlock (#12502) grouped equal text
  hashes on one worker. Today two different texts can still send the same attachment
  to two workers. Each deduplicates upload ids only within its own call.
- `bb2945a1a3a` fix: dataset hitcount deadlock (#41979) — the order of ids in `IN` did not
  determine lock order. The fix locked rows in id order before the batch update.
  `8ba1adfbc41` test(rag): exercise dataset retrieval allowlist and deadlock retry with
  SQLite (#45194) checked the final hit count but injected the error before the update.
- `d25e2b51fcf` refactor(api): decouple onboarding and notification services (#40759) — the
  repository retries recognised MySQL lock failures with a fresh session per attempt.
  Its retry also covers `refresh` after commit. A timeout there can replay a completed
  task after another request marked it incomplete.

**Test case.** `api/tests/e2e_tests/containers/services/plugin/test_oauth_proxy_context.py` ›
`test_oauth_context_can_only_be_consumed_once_concurrently`.
`api/tests/unit_tests/services/test_workflow_service.py` ›
`test_publish_workflow_does_not_reuse_a_deleted_version_number` and
`test_publish_workflow_numbers_each_app_independently`.
Gap: roll back version 2, publish 2 again, commit, delete 2 and commit. The next
publication must be 3. Keep the draft and a legacy version unnumbered. Race two
publishers on each supported database and verify distinct committed numbers.
`cli/src/store/token-store.test.ts` › `preserves parallel writes from separate stores`,
`cli/src/store/local-file.test.ts` › `changes the latest document, not one read earlier`,
`cli/src/store/store.test.ts` › `parallel updates from separate stores all land`.
Gap: suspend the file operation and check that unlock waits for both the success
and rejection cases.
`api/tests/e2e_tests/containers/repositories/test_installed_app_connection_repository.py` ›
`test_independent_scope_commits_while_first_save_remains_open`,
`test_invalidation_waits_for_configuration_commit`,
`test_concurrent_first_or_existing_saves_commit_one_complete_configuration`.
`api/tests/unit_tests/repositories/trigger/test_webhook_runtime.py` ›
`test_draft_undo_keeps_url_and_published_delete_joins_caller_transaction`.
Gap: hold the app lock while removing a published webhook. Start a draft sync that
needs that node, commit the removal and check for exactly one binding when the
waiter finishes, without another sync.
`api/tests/unit_tests/extensions/test_ext_redis.py` › `test_includes_all_health_params`
checks retry configuration. Gap: drop the first reply after applying each write.
With retries enabled and disabled, compare the caller's outcome with the stored
count and claim owner.
`api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_a_concurrent_second_redemption_cannot_slip_between_the_code_and_its_marker`,
`test_a_connection_revoked_while_its_bases_are_being_checked_is_not_written_to`;
`api/tests/unit_tests/services/tools/test_builtin_tools_manage_service.py` ›
`test_checks_count_limit_inside_lock`.
`api/tests/unit_tests/core/entities/test_provider_configuration.py` ›
`test_generate_credential_names_from_real_rows_and_tenant_isolation`,
`test_create_provider_credential_persists_provider_and_rejects_duplicate`.
Gap: pause validation after choosing a name. Save the same name explicitly or by
allocation. Resume and check for distinct names or a conflict in a new session.
`api/tests/e2e_tests/containers/repositories/knowledge/test_dataset_creation.py` ›
`test_empty_creation_waits_for_an_uncommitted_pipeline_dataset_name` covers two
allocators using the workspace lock. Gap: interleave an explicit `create_dataset`
after the allocator checks the name. That writer skips the workspace lock.
A two-connection SQLite replay stored two datasets named `Untitled 1`.
Verify the same schedule on each supported database.
`api/tests/unit_tests/repositories/credentials/test_query_repository.py` ›
`test_unknown_refresh_rowcount_commits_when_values_match`,
`test_unknown_refresh_rowcount_rejects_stale_snapshot`.
`api/tests/unit_tests/repositories/account/test_repository.py` ›
`test_end_user_handoffs_preserve_earliest_time_for_only_the_verified_account`,
`api/tests/unit_tests/controllers/web/test_login_handoff.py` ›
`test_handoff_storage_failure_has_documented_retryable_error`.
`api/tests/unit_tests/services/test_account_webapp_preferences.py` ›
`test_removal_precedes_the_first_delayed_usage_write`.
Gap: sample two removals at seconds 5 and 7. Commit them in reverse order, then
persist usage from second 6. The current SQLite path keeps second 5 and shows
the app again. With only the second removal it stays hidden.
`api/tests/unit_tests/repositories/test_trigger_oauth_client_repository.py` ›
`test_save_rejects_changed_snapshot_without_overwriting_current_values` changes
only letter case in the ciphertext or only the enabled flag.
`api/tests/unit_tests/services/test_workflow_service.py` ›
`test_sync_draft_workflow_graph_only_preserves_independently_updated_draft_fields`,
`test_restore_published_workflow_to_draft_keeps_source_features_unmodified`.
Gap: restore a different conversation variable with and without changing the graph.
Replay both forms of sync using the earlier hash and reread the draft and source.
`api/tests/unit_tests/controllers/console/datasets/rag_pipeline/test_rag_pipeline_workflow.py` ›
`test_stale_variable_only_edits_and_publication_preserve_latest_draft`.
Gap: prepare publication, then repeat an identical save, reorder object keys, relabel
the active version or publish it again. Compare both the hash and the active binding.
`api/tests/unit_tests/controllers/console/agent/test_api_access.py` ›
`test_node_composer_rejects_a_changed_version_publication_app`.
Gap: after preflight, save a second version on the same App. On both Workflow and
Snippet, a request still naming version 1 appends version 3 after version 2 and
replaces the intervening job. Verify the intended precedence.
`web/features/new-rag/sources/__tests__/edit-metadata.browser.spec.tsx` ›
“keeps the opening edit snapshot when the source refreshes in the background”.
Gap: repeat in `web/features/new-rag/sources/__tests__/edit-connected.browser.spec.tsx` ›
“submits an online document selection in the source PATCH”. Change the name and version
from another editor after preview. In a browser with a simulated refresh from version
3 to 4, the request carried 4 for the old draft. Check the service response separately.
`api/tests/unit_tests/services/test_workflow_collaboration_service.py` ›
`test_graph_view_state_serializes_visibility_write_with_leader_demotion`,
`test_relay_collaboration_event_sync_request_reroutes_from_hidden_leader`.
`web/app/components/workflow-app/components/__tests__/workflow-publishing.spec.tsx` ›
“waits for the current graph to save before publishing and updates the publication state”.
Gap: save A, commit B from another editor between acknowledgement and publication,
then inspect the published graph. The current service publishes B.
`api/tests/unit_tests/services/test_conversation_name_service.py` ›
`test_generation_failure_returns_fresh_record_and_does_not_overwrite_concurrent_name`.
Gap: repeat with successful generation for both an end user and an installed app account.
Verify the chosen precedence in a fresh session. Check response order separately (DIFY-WEB-14).
`api/tests/unit_tests/services/workspace/test_service.py` ›
`test_config_patch_preserves_omitted_fields_and_honors_false_and_empty` covers one patch.
Gap: commit a logo clear between the branding patch's read and write. Verify both changes
in a fresh session.
`api/tests/unit_tests/services/workspace/test_member_service.py` ›
`test_bulk_invitation_counts_new_accounts_and_members_before_writing`,
`test_bulk_invitation_reserves_seats_for_live_invitations`.
`api/tests/unit_tests/repositories/test_trial_app_repository.py` ›
`test_access_enforces_limits_only_for_existing_usage`, `test_record_increments_existing_usage`.
Gap: admit two uses at two of three and record them serially. The counter reaches four.
Separately interleave the increments after both reads. Check for a lost increment on
an existing row and a unique conflict on first insertion.
`api/tests/unit_tests/core/rag/datasource/vdb/test_vector_factory.py` ›
`test_create_multimodal_supports_image_only_first_write_and_shared_replay` runs serially.
Gap: in `api/repositories/knowledge/retrieval_source_repository.py`, simulate `40P01`
after executing the hit count update and before commit. Check one increment on recovery
and none on exhaustion, using an independent session.
Gap: index two chunks sharing an upload in different worker groups. Let both existence
checks finish before the first insert. Verify the outcome on an insert-only backend.
`api/tests/mysql_integration_tests/test_segment_position_allocation.py` ›
`test_concurrent_segment_creates_allocate_distinct_positions`,
`api/tests/mysql_integration_tests/test_keyword_table_snapshot.py` ›
`test_keyword_read_current_reads_after_repeatable_read_snapshot`,
`api/tests/unit_tests/repositories/test_step_by_step_tour_repository.py` ›
`test_mutate_retries_mysql_deadlock_with_fresh_session`, CI workflow
`.github/workflows/mysql-transaction-tests.yml`.
Gap: inject a lock timeout on the refresh after commit. Between commit and refresh,
apply the opposite action. Verify that the first write never runs a second time.
`api/tests/unit_tests/services/account/test_adapters.py` ›
`test_activity_refresh_is_gated_but_fails_open` checks Redis failure. Gap: commit a newer
activity time during that failure. Verify it in a fresh session and compare it with
`load_account`'s result before relying on that result as persisted activity.
`api/tests/unit_tests/core/app/apps/advanced_chat/test_generate_task_pipeline.py` ›
`test_handle_workflow_started_event_sets_run_id` checks two existing messages.
Gap: repeat the same binding and then try a missing message. Assert that only the latter
fails before emitting the start response.
`api/tests/unit_tests/repositories/knowledge/test_summary_repository_cas.py` ›
`test_saved_summary_token_owns_its_row_with_second_precision_storage` checks one attempt.
Gap: save the same summary twice within one stored second. The first attempt's late failure
must leave the second free to publish.
`api/tests/unit_tests/repositories/knowledge/test_document_repository.py` ›
`test_retry_dispatch_failure_compensates_only_the_same_generation` uses different seconds.
Gap: accept the second retry before the first publisher sees a timeout. Deliver both
messages, compare same-second and next-second retries, and check the final row,
indexing calls, lock and handoff owner separately.
`api/tests/unit_tests/services/retention/workflow_run/test_archive_paid_plan_workflow_run.py`
› `test_index_filters_duplicate_runs_before_archive`. Gap: interleave two archivers of
A and B on one shard. Retry B alongside C in a fresh process. Verify the manifests
contain each run exactly once.

### DIFY-DATA-06 — Choose one winner for first use of shared state

**Rule.** Concurrent creators MUST preserve the winner. Reuse its result if the caller
asked to ensure existence. Before reuse, load the same local metadata the creator
needs, even on a cache hit (DIFY-EXT-06). Report a conflict if the caller required
a new resource. Scope a readiness marker to the actual storage target, including the
selected database (DIFY-DATA-15). Its absence does not prove the resource is absent.
Initialisation MUST preserve existing data. Reserve replacement for an explicit rebuild.
Check each required capability before reporting readiness. Table creation can succeed
while an index is still building or has failed. A retry MUST verify or finish the
remaining work even when the table already exists and the cache is empty.
Validate local index options before creating the table. Test a corrected
retry against the catalog state left by the first attempt.
If users can clear a default, an absent row can be intentional. Initialise at the
specified lifecycle event. An ordinary lookup MUST NOT persist a new selection.
For delayed setup, distinguish a preset allowed to replace a saved choice from a
fallback that only fills a gap. Check intervening user edits and partial failures.
Where a default seeds a new record, capture it during creation. Opening an existing
record with an empty field MUST NOT silently apply today's default.
Protect the logical key when reserving work as well as the row id when publishing
its result. A conditional update by id cannot prevent two reservations for the same
item. Check the final number of rows and the parent status after competing attempts.
When a lookup creates a missing child, compare both successful callers' ids with
the final parent reference. Count children left behind by the losing write.
For a single transactional insert, a unique constraint on the full ownership key can
decide the winner. Defer side effects until commit. Before mapping an integrity error
to a duplicate, identify the violated constraint or, after rollback, confirm a winner
under that key in a fresh transaction. Keep unrelated failures visible.
If retrying a generated id collision, distinguish the replaceable id from the logical
identity. Keep candidate ids local until commit. An exhausted retry MUST NOT expose
an untried id as the result.

When duplicate work itself is unsafe (schema initialisation or token rotation), take
a resource-scoped lock with a bounded wait. Recheck state and permissions after
acquisition, protect the write through commit or rollback, and release before normal
use. Guard against other writers and lost leases (DIFY-DATA-05, DIFY-DATA-18).
For costly remote creation, commit a reservation before sending the request. Distinguish
waiting on a known remote id from an unknown creation outcome. Give an abandoned
reservation a reconciliation path that cannot repeat a potentially successful create.
Mark a resource ready only when the consumer's required connection details are
available. A fallback allowed for existing resources may not apply to new ones.
Apply the same checks to scheduled replenishment. Account for pending batches and
bound retries when the recorded supply stops growing.
If coordination is temporarily unavailable, return the documented retryable error,
including `Retry-After` where promised.

**Why.** Two writers can both observe absence. A pre-check cannot prevent a duplicate,
and a collision on an unrelated generated code says nothing about who owns the row.

**Evidence.**

- `08d3c547ecb` fix(api): initialize default LLMs during onboarding (#44350) moved
  automatic selection out of model lookup. Onboarding rechecks after discovery and
  preserves a selection made concurrently.
  `61b07ab17de` feat: default plugins for new user (#39167) introduced a separate
  path for explicit presets. The setup task can still overwrite an existing choice
  before reporting that plugin installation failed.
- `4af693ccef7` fix(agent): initialize model in new agent snapshot (#42781)
  moved initialisation from the editor into creation. A new Agent can use the
  first active model without restoring a cleared workspace default. An existing
  model-less draft still requires an explicit selection.
- `0c5f2507d0b` refactor(api): separate app MCP server service and persistence (#42850) —
  after a failed insert, the repository checks for a committed server for the same
  tenant and app. A `server_code` collision alone still raises the original error.
- `483d170194c` feat(agent): back inline agents with hidden apps (#37969)
  on the Agent v2 branch, carried into main by #37915. Reading an inline
  Agent can create its missing runtime App before opening a Build conversation.
- `d201dc1f097` test: migrate summary index sessions and ORM models to SQLite
  (#40505) covers an existing and a missing summary in one batch. Today two tasks
  can both read absence for the same segment. Both can finish while an extra
  `not_started` row keeps the document `SUMMARIZING` (DIFY-DATA-13).
- `a32dde5428c` Fix: Resolve workflow_node_execution primary key conflicts with UUID v7
  (#24643) — the repository regenerates the id on any PostgreSQL unique violation.
  Three failed inserts leave the caller's execution pointing to a fourth, untried id.
- `9c01bcb3e50` feat: support setting database used in Milvus (#3003) made the database
  configurable. `84d118de074` add redis lock on create collection in multiple thread mode
  (#3054) serialised keyword table creation by dataset. Its Milvus readiness key uses
  only the collection name, which two databases can share.
- `33397836a5d` feat: support relyt vector database (#3367) — a cache miss under the
  collection lock triggers `DROP TABLE` before creation. Losing the marker between
  batches can erase the rows from the first batch.
- `7b6523e54de` Update Oracle db connection library and change connection pool to
  single connection (#18466) kept the cache write between table and index creation.
  An index failure leaves a marker that suppresses the next attempt.
- `208fe3d7de5` feat:support selecting different ftparser for OceanBase.
  (#25970) checked the full-text parser after table creation. An existing
  table skips both the check and the index statement.
- `345ac8333cd` Add Full-Text & Hybrid Search Support to Baidu Vector DB and
  Update SDK, Closes #25982 (#25983) adds indexes for new tables. Existing tables
  bypass setup. Since #33280, even a fresh table can take that path after its
  initial index build times out.
- `d04f40c2749` Fix empty results issue in full-text search with Milvus vector database
  (#14885) — a new client opening an existing collection had to load its fields before
  it could recognise full-text support.
- `c6a3bdb00d9` fix(workflow): serialize concurrent draft initialization (#47178) —
  `api/services/workflow/draft_creation_lock.py`; competing first saves create one draft and the
  loser is told about the conflict.
- `18106a4fc6c` add tidb on qdrant type (#9831) — the scheduled pool refill catches
  a batch failure inside the helper. An unchanged count triggers another request
  for twenty clusters, even when the previous outcome is unknown.
- `bbed1d4a7c5` fix: update endpoint when update tidb status (#35854) — a remote
  `ACTIVE` cluster stays pending locally until its account and endpoint are known.
  An already active pool entry can still use a configured legacy endpoint.
- `039694b1d31` fix(knowledge): provision TiDB vector clusters for new tenants
  (#42810) on the KnowledgeFS branch, merged in `fd2db631842` feat: KnowledgeFS and New
  Knowledge (#44165) — `api/services/tidb_binding_service.py` keeps the reservation
  after a timeout. An interruption before saving the cluster id
  can leave the same pending state as an interruption before sending the request.
- `c0fa7b26c46` fix(knowledge-fs): serialize TiDB vector initialization (#44845) — contenders get
  `VectorCollectionPendingError`, mapped to 503 with `Retry-After`.
- `5907db83b0d` fix(oauth): serialize and persist provider credential refreshes (#32195) —
  waiters recheck access and expiry. A conditional write protects concurrent edits by
  callers outside the refresh lock.

**Test case.** `api/tests/unit_tests/repositories/app/test_mcp_server_repository.py` ›
`test_concurrent_insert_loser_gets_domain_error`,
`test_server_code_collision_is_not_reported_as_duplicate`.
`api/tests/unit_tests/controllers/console/agent/test_agent_app_detail.py` ›
`test_workflow_only_detail_materializes_one_hidden_app` repeats the GET serially.
Gap: in SQLite pause A before creating the App, finish B in a second session,
then resume A. Both GETs return 200 with different ids. Two Apps, configurations
and conversations remain. The Agent and its debug mapping now point only to A.
`api/tests/unit_tests/services/knowledge/summaries/test_adapters.py` ›
`test_batch_create_inserts_updates_reenables_and_scopes`.
Gap: pause one `generate_summary_index_task` before its first insert. Complete a
second for the same segment, resume the first and retry. Compare with serial calls
using a fresh session, including the rows omitted by a `LIMIT 1` lookup.
`api/tests/unit_tests/core/test_provider_manager.py` ›
`test_replace_default_model_records_removes_omitted_types_only_for_current_tenant`
reads the omitted type twice with an active model available.
`api/tests/unit_tests/services/model_provider/test_service.py` ›
`test_initialize_default_llm_preserves_concurrent_selection`,
`test_initialize_default_llm_propagates_database_failure`.
`api/tests/unit_tests/tasks/test_install_default_plugins_task.py` ›
`test_configure_default_models_task_sets_each_explicit_model`.
Gap: save a choice before the worker runs. Check the stored selection with and without
an explicit LLM for both successful and failed installation of another plugin.
`api/tests/unit_tests/services/app/test_console_service.py` ›
`test_lifecycle_agent_creation_seeds_workspace_default_model`,
`web/features/agent-v2/agent-editor/__tests__/page-build-session.spec.tsx` ›
“requires an explicitly selected model despite a workspace default”.
Gap: clear the default, create an Agent, change the default and create another.
Reload both snapshots. Check database connections at the fallback discovery call
(DIFY-DATA-03). The Console currently calls it after inserting the app.
`api/tests/unit_tests/core/repositories/test_sqlalchemy_workflow_node_execution_repository.py` ›
`test_save_with_duplicate_key_retries_with_new_uuid`, `test_save_exceeds_max_retries_raises_error`.
Gap: compare attempted ids with the caller's id and cache after rollback. Violate an
unrelated unique constraint and check that the id is never regenerated.
`api/tests/unit_tests/services/data_source/test_credential_gateway.py` ›
`test_visibility_is_rechecked_after_waiting_for_the_refresh_lock`.
`api/tests/unit_tests/repositories/credentials/test_query_repository.py` ›
`test_refresh_preserves_concurrent_changes`.
`api/tests/e2e_tests/containers/services/test_workflow_service.py` ›
`test_competing_first_saves_create_one_draft`;
`api/tests/unit_tests/services/app/test_console_gateway.py` ›
`test_create_draft_keeps_an_existing_first_save`;
`api/tests/unit_tests/services/knowledge_fs/test_vector_store.py` ›
`test_tidb_first_writer_rechecks_schema_after_acquiring_initialization_lock`;
`api/tests/unit_tests/controllers/inner_api/knowledge_fs/test_vectors.py` ›
`test_http_pending_response_preserves_retry_after_header`.
`api/providers/vdb/vdb-tidb-on-qdrant/tests/unit_tests/src/dify_vdb_tidb_on_qdrant/test_tidb_service.py` ›
`test_keeps_creating_when_endpoint_is_not_ready`.
`api/tests/unit_tests/services/test_tidb_binding_service.py` ›
`test_pending_cluster_is_not_marked_ready_until_endpoint_and_account_exist`,
`test_legacy_global_endpoint_fallback_can_claim_idle_cluster`,
`test_creation_reserves_before_cloud_call_and_resumes_same_cluster`,
`test_uncertain_create_is_not_reissued_on_retry`. Gap: interrupt before and during the
create call. Verify an abandoned reservation can be reconciled without a second charge.
In `api/schedule/create_tidb_serverless_task.py`, also test a timeout after remote
acceptance and an empty batch reply. Verify bounded attempts and no duplicate order.
`api/providers/vdb/vdb-relyt/tests/unit_tests/src/dify_vdb_relyt/test_relyt_vector.py` ›
`test_create_collection_cache_and_sql_execution` checks row preservation on a cache hit.
Gap: use `Vector.create` with 1,001 documents. Clear the marker between the two batches
and verify all 1,001 rows survive, as they do with a warm cache.
`api/providers/vdb/vdb-oracle/tests/unit_tests/src/dify_vdb_oracle/test_oraclevector.py` ›
`test_create_collection_cache_and_execute_path`,
`api/providers/vdb/vdb-baidu/tests/unit_tests/src/dify_vdb_baidu/test_baidu_vector.py` ›
`test_create_table_handles_cache_and_validation_paths`.
Gap: fail index creation or time out waiting for it. Retry with and without
the marker and verify the required index before accepting the collection.
`api/providers/vdb/vdb-oceanbase/tests/unit_tests/src/dify_vdb_oceanbase/test_oceanbase_vector.py` ›
`test_create_collection_error_paths`,
`test_create_collection_fulltext_and_metadata_index_exceptions`.
Gap: retain the created table after a bad parser or a failed index
statement. Retry with a working parser. The current path can proceed
to insertion without issuing the missing index statement.
Gap: extend `api/providers/vdb/vdb-milvus/tests/unit_tests/src/dify_vdb_milvus/test_milvus_vector.py`
› `test_create_collection_cache_and_existing_collection`. Open a client before a second
writer creates a collection with a sparse index. With and without the cache marker,
verify that the original client can search it just like a newly opened client.
With the same cache, initialise that name in an empty second database and check that
creation still runs.
Gap: block the draft creation lease and check pool availability during the wait.
In `api/tests/unit_tests/services/test_workflow_service.py` ›
`test_first_draft_save_rechecks_after_taking_the_redis_lock`, the preliminary query's
connection remains checked out across acquisition. On conflict, rollback returns it
before the lease is released (DIFY-DATA-03).

### DIFY-DATA-07 — Ask about known ids by id; a page is never the whole collection

**Rule.** To learn something about known ids (names, readability, membership) the code MUST
query by those ids, in batches of the callee's limit. When an owner points to the active
revision, follow that id under the owner predicates (DIFY-DATA-01). Where publication
is required, verify it for that revision before pagination and on direct lookup. A draft
can differ from its active snapshot both before first publication and after a later edit.
Use the same publication evidence when listing a resource, describing its
public inputs and starting a new run. A snapshot created during setup
can exist before any publication. Editing a draft cannot by itself withdraw
an earlier publication.
Preserve external identifiers across undoable draft removals. For bindings owned by
publication, remove stale entries in the transaction that publishes their removal.
For a retained id, separate user-controlled state from metadata derived from the graph.
If a change of kind is unsupported, reject it before updating any derived binding.
For continuing work, resolve the version pinned by the execution first, then any pin
held by an eligible session. Use the current version only in the absence of a pin.
An incomplete or unavailable pin MUST NOT silently select a newer version. Recheck
that the resource is still available. Historical results keep their recorded configuration
(DIFY-WEB-17). Copying a definition may preserve shared references
but MUST give the copy its own session identity (DIFY-EXT-12).
Keep in-memory overrides separate from persistent clones. Allocate new keys for
owned rows in a clone and remap their owner links. For each supported copy path,
compare the effective configuration after reload, including nondefault values and
their types. A field added to one serializer can still be missing from another.
Version a reusable decision by its inputs, independently of the execution version.
Canonicalise only collections whose order carries no meaning. Preserve the original
basis of a decision on replay, including the source of inherited approval.
On import, preserve the destination's ownership model. One packaged value may supply
several independent copies or one shared resource. Resolve live links in the destination.
When missing ids matter, compare the requested set with the scoped results. An
`IN` query returns no placeholder for a missing row. For an all-of filter, compare
distinct matches per target against the full distinct request. A missing or out-of-scope
condition must not weaken the filter.
The code MUST NOT fetch the first page of a collection and filter it in memory to resolve
known ids. A consumer that needs the complete set follows the cursor to the end with a stated
cap. Keep the resource id fixed and pass the continuation token separately. In recursive
listings, track visited resources separately from cursors seen within each resource.
Follow a valid next cursor even on an empty page. If the cursor repeats or the cap is
reached before the end, stop and report the incomplete result. A list that can grow without
bound supports server-side paging and search from the start.
For a complete scan across separate transactions, define which rows must be visited.
If rows can disappear between pages, seek from a stable key or scan a fixed snapshot.
Specify how to pick up new rows inserted behind the cursor if they must be included.

**Why.** Everything works until a workspace has more items than one page: then a caller's own
resources are missing, tools beyond the first page do not exist, and a permission dialog cannot
find the member it should offer. The most recently created revision can also be inactive.

**Evidence.**

- `cb35c6fa98f` perf(api): retrieve published workflows via app.workflow_id (#38153) —
  trigger dispatch replaced the maximum creation time with the app's published workflow id.
- `adedbf1f12f` fix: fix undo delete operation for webhook trigger node lead the url …
  (#42069) preserved the URL when a draft node was removed and restored. Since #45912,
  draft sync keeps stale bindings and publication removes them in the caller's session.
- `cc53107f820` refactor(api): inject workflow trigger subscription bindings (#45172)
  updates the provider for a retained node. `b6d2d2170d2` refactor(api): inject app
  trigger publication and quota status lifecycle (#45188) keeps the old type and
  provider on `AppTrigger`. A plugin node replaced by a webhook under the same id
  can have a URL and still fail production lookup.
- `800c9f4fca0` test(e2e): stabilize Agent v2 external runtime checks
  (#38493) let public parameter reads and runs use a snapshot while
  the draft had edits. Checking only the snapshot ID also admitted a
  seed. #40105 moved both callers to the publication check from #39532.
- `a877e1bd7e1` fix(agent): block unpublished agents in workflows (#39532) checked
  publication history against the workspace, app-backed Agent and active snapshot.
  Editing the draft leaves the previously published snapshot callable.
- `c3f603c4dcb` fix(agent): pin chatflow participant versions across config updates
  (#42105) — a continuing participant keeps its configuration and Home snapshot after
  publication. An archived Agent remains unavailable even with a valid pin.
- `4089b0b78fe` fix(api): enforce end-user connection contracts (#44771) — the branch
  change retained in #47362 separates the connection revision from the workflow id.
  Reordering nodes or changing a title preserves the revision. Changing the purpose
  changes it. A new plugin build or OAuth Client fingerprint also changes it without
  requiring republication.
- `07aba61b734` fix(app): preserve roster agent bindings when duplicating workflows
  (#43827) retained shared roster references and cloned inline Agents. Since #46780,
  a copied node keeps its job settings but gets a new session generation.
- `cc2d71c253b` feat: optimize override app model config convert (#874) reused
  `AppModelConfig.copy()` for overrides and app duplication. Changing `app_id` left
  the original primary key. `642842d61b6` Feat:dataset retiever resource (#1123)
  added a flag that came back as a JSON string via the dictionary round trip and
  reverted to the default via the copy. #1171 and #1317 fixed the two paths separately.
  Console now copies through DSL export and import.
- `cd98193234f` fix(agent): import workflow agents as inline (#39135) creates one
  inline Agent per packaged binding. Since #44550 an App package can separately
  carry explicit roster links when requested.
- `1fa3245e835` fix(app): include image icons in app packages (#42626) — the app
  and imported Agents can share one image. Restore that upload once in the destination
  and remap all its references.
- `914bcf328ff` fix(api): restore missing-document warning in document_indexing_task
  (#43081) — a loop over the fetched documents could never observe the missing one.
- `e3cfc4d40f3` fix(api): require all selected tags in list filters (#37272) — the lookup
  checks every requested tag in scope, then counts distinct tags per target.
- `56b627899eb` — "a grant's knowledge bases are resolved by id, not by scanning a capped list".
- `f546db5437f` fix: document truncation and loss in notion document sync (#5631) —
  the next cursor had replaced the block id in the URL. It now travels as a query parameter.
- `7bc5c89e3c5` fix: prevent recursion error when SharePoint folder is empty (#36372) —
  marking a folder visited stopped self-references but suppressed its second page.
  `api/services/rag_pipeline/drive.py` now iterates pages within each folder.
- `36f9bb69e6c` fix(mcp): collect all tool discovery pages (#43842) — only the first page of a
  remote server's tool list was read.
- `aa15427c703` fix: paginate workspace members and search access permission candidates (#47461).
- `7e05f28a469` feat: create app init rbac scope to all and add workspace members. (#38636)
  — the member scan ordered by unique id still uses `OFFSET`. Deleting an earlier member
  moves a surviving member behind the next page boundary.

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_oauth_and_mcp.py` ›
`test_list_knowledge_bases_looks_its_bases_up_by_id_so_a_large_workspace_hides_none`;
`api/tests/unit_tests/tasks/test_document_indexing_task.py` ›
`test_document_removed_during_indexing_is_logged_in_summary_phase`;
`api/tests/unit_tests/repositories/test_tag_repository.py` ›
`test_target_query_shares_scoped_matching_and_releases_its_session`;
`api/tests/unit_tests/repositories/workspace/test_workspace_repository.py` ›
`test_member_pages_scope_search_and_resolve_only_page_roles`;
`api/tests/unit_tests/repositories/trigger/test_webhook_runtime.py` ›
`test_webhook_context_is_detached_and_uses_the_selected_version`,
`test_draft_undo_keeps_url_and_published_delete_joins_caller_transaction`.
`api/tests/unit_tests/events/event_handlers/test_app_trigger_publication.py` ›
`test_sync_preserves_existing_status_and_metadata_and_updates_nonempty_titles`.
Gap: apply both publication handlers and webhook sync to a provider change and a
kind change. Compare the list record and live lookup, then repeat with a new node id.
`api/tests/unit_tests/core/agent/test_publish_visibility.py` ›
`test_workflow_callable_filter_distinguishes_never_published_from_dirty_drafts`.
`api/tests/unit_tests/repositories/test_app_definition_query_repository.py` ›
`test_published_agent_app_parameters_rejects_seeded_unpublished_snapshot`,
`test_published_agent_app_parameters_allows_unpublished_draft_with_active_snapshot`.
Gap: repeat these cases with the same rows in
`api/tests/unit_tests/core/app/apps/agent_app/test_app_generator.py` ›
`test_unpublished_draft_still_resolves_active_snapshot`. The test
substitutes a positive decision. Keep the real lookup and include a
publication for a different snapshot of the same Agent.
`api/tests/unit_tests/core/workflow/nodes/agent_v2/test_binding_resolver.py` ›
`test_binding_resolver_requires_publish_provenance_for_active_roster_snapshot`,
`test_chatflow_disable_and_reenable_only_pin_the_requested_session_generation`,
`test_chatflow_never_falls_back_from_invalid_pinned_generation`;
`api/tests/unit_tests/services/end_user_connections/test_revision.py` ›
`test_revision_tracks_authentication_content_and_ignores_presentation_changes`,
`test_republishing_during_a_check_preserves_the_confirmed_contract`,
`test_verified_inheritance_keeps_sources_across_connection_setup_and_retries`;
`api/tests/unit_tests/services/app/test_console_gateway.py` ›
`test_copy_preserves_shared_roster_bindings_and_clones_owned_inline_agents`,
`test_copy_finishes_transactions_before_external_access` (substitutes the importer).
Gap: copy a Chat app with retrieval references disabled through the real importer.
Reload both apps, check distinct config ids and owner links, then enable references
in the copy and confirm the original stays disabled.
`api/tests/unit_tests/services/agent/test_dsl_service.py` ›
`test_import_workflow_packages_materializes_every_package_binding_as_inline`;
`api/tests/unit_tests/services/agent/test_roster_package_importer.py` ›
`test_import_restores_app_and_agent_image_icons`;
`api/tests/unit_tests/services/test_app_package_service.py` ›
`test_overwrite_with_mixed_graph_keeps_roster_link`, `test_unresolvable_roster_reference_fails_the_import`;
`api/tests/unit_tests/repositories/test_knowledge_fs_app_bindings.py` ›
`test_workflow_space_union_reads_frozen_snapshots_not_graph_soul`;
`api/tests/unit_tests/core/rag/extractor/test_notion_extractor.py` ›
`test_table_rows_empty_page_advances_to_the_next_cursor`,
`api/tests/unit_tests/core/app/apps/pipeline/test_pipeline_generator.py` ›
`test_get_files_in_folder_recurses_and_collects`,
`test_get_files_in_folder_handles_self_referencing_folder`.
`test_get_files_in_folder_handles_empty_folder` treats an empty drive page as final even
when marked truncated. Gap: distinguish a spurious marker from a valid continuation
to a nonempty third page under the provider's contract.
Gap: return the same nonterminal cursor twice and verify that the reader stops and reports
that more pages may remain.
Gap: iterate workspace members A–D in pairs through `api/services/workspace/service.py`.
Remove A after reading A and B. Verify that the next batch still contains C and D.

### DIFY-DATA-08 — Order selections deterministically and count without sorting

**Rule.** New paginated queries MUST use a total order. Break ties with a unique key
(`ORDER BY created_at DESC, id DESC`) and use the same key in the cursor predicate
(`created_at < x OR (created_at = x AND id < y)`). Place NULLs consistently across supported
databases (DIFY-DATA-10). Optimisations MUST preserve how each existing entry point treats
ties and reports continuation. Change those semantics in a separate, tested migration.
A unique tie-breaker gives a repeatable order. If callers need creation or commit
order, verify that the chosen key actually records that sequence.
Test tied rows across a page boundary. Load the same IDs in two different
orders and compare the complete sequence from each paginated query.
A fixture sorted in advance can hide a missing secondary key.
Bind a cursor to its ordering and reject reuse under a different sort.
If traversal looks up the cursor row, define how to continue or signal a restart
when that row disappears or leaves the filter. Keep authorisation checks on every
page. Exercise the cursor through each supported repository. An accepted but ignored
cursor can repeat page one indefinitely.
When visibility
is checked after fetching candidates, scan past excluded rows, even across entire
batches. Advance only through consumed candidates. Leave the first eligible row
beyond the page available to the next request.
When merging bounded reads from multiple sources, each source MUST use the same
relative order as the merge, including collation and tie-breakers. For disjoint
eligible sources, taking each source's first `offset + limit + 1` rows suffices
to compute an offset page and its continuation. This bound assumes no later
filtering or deduplication.
For new cursors, an extra row proves continuation only if the next cursor admits it.
With a fixed dataset, follow each `has_more` response and verify forward progress.
Check every entry point that slices a shared list. Vary the scan order between
requests and compare the concatenated ids against the expected ordered set.
Incidental writes such as read receipts MUST preserve sort keys that track content changes.
Check generated updates for implicit timestamps, including column `onupdate` expressions.

Single-row lookups also need a selection policy. This includes code that fetches a
batch and uses only the first row. Define whether the operation covers the whole batch
or one representative, then specify how to select it. Preserve the priority of exact matches
over fallbacks when specified. If normalisation can collapse distinct records, resolve ties
by an explicit business rule or reject ambiguity. `LIMIT 1` alone does neither.
When different queries select the same logical record, test ties through each path.
Even refreshing planner statistics can change the winner of an incomplete ordering.
For versioned records, distinguish the latest matching version from a match on the
latest version. For the latter, rank versions within the authorised scope before
filtering mutable status or visibility. Push a filter below that ranking only if
it cannot change which version wins.
For fallback queries define which absence triggers the next source. Moving a
visibility check into SQL can turn a present but entirely hidden result into a
missing source, changing the returned language or catalogue.

Keep eligibility independent of display order. A missing position in a ranking table
MUST NOT drop an eligible item. Pinning an item cannot override its exclusion.
A shared counter can choose the starting position for round-robin selection.
Before reporting exhaustion, check each distinct candidate in a bounded pass.
Concurrent increments, expiry or wraparound can revisit the same position.
Keep continuation and completeness separate when a scan or byte budget can cut a result
short. A page without a next cursor can still be incomplete. Preserve both signals
even when the page contains no items. If an item disappears between a scan and a
metadata lookup, fill the page or advance past the examined key without skipping
later results.
Report the page and limit actually served. Distinguish a fixed preview in a legacy
page envelope from a traversable list. The preview's count can describe only the
returned subset. For a traversable list determine `has_more` from the same filtered
total or check for an extra matching row beyond the page without returning it. When only
existence matters, prefer `EXISTS` over counting all matches. In an untruncated page
query, a separate continuation probe needs a full page and a valid boundary. Compute totals
without an unnecessary `ORDER BY`. If the caller supplies a limited or offset window,
apply paging within that same window or reject such input. The page total and the returned
rows MUST describe the same population. Where lists, details and exports accept the
same source restriction, verify its full identity in each path. Test a well-formed
selector that matches no source, alongside a matching one.
When filtering by a displayed category,
use the same classification for the query and response, including empty values and
precedence when conditions overlap. For separate counts by category, specify which
filter to omit. Retain all visibility constraints and unrelated filters even if the
selected category is empty. Decide whether a join counts parents or matches.
For a page of parents, collapse duplicate ids before counting and applying `LIMIT`.
Deduplicating ORM results afterwards cannot recover a parent displaced by a second match.

**Why.** With `created_at` alone, rows that share a timestamp are skipped or repeated across
pages. A full page may be the last one. Echoing an unclamped limit can hide remaining rows
or keep a client paging forever. Sorting just to count can saturate I/O on large tables.

**Evidence.**

- `f5cdb80297a` feat(workflow): execute workflow tools as nested containers (#42820) —
  LogStore's last-execution lookup ranks per id before excluding nested tools. Run
  history filters origin before ranking, which can return an older row if origin changes.
- `4e7b6aec3a7` feat: support pinning, including, and excluding for model providers and tools
  (#7419) — `api/core/helper/position_helper.py` filters names independently of the position
  map. Sorting keeps unranked entries after ranked ones.
- `d1dbbc1e33a` feat: backend model load balancing support (#4927) —
  `LBModelManager.fetch_next` counts skipped attempts. With three entries,
  counter values 1, 4 and 7 all select the first entry. Its cooldown can make
  the caller report no available entry while both others remain eligible.
- `fd2db631842` feat: KnowledgeFS and New Knowledge (#44165) —
  `api/controllers/openapi/knowledge_fs.py` derives `has_more` from cursor
  presence. The list, tree, content search and file responses carry `truncated`
  independently. `KnowledgeFSObjectStorageService.list_objects` instead derives
  a cursor from the last surviving object. Losing a whole page between scan and
  lookup hides the remaining keys.
- `4d0aacfac07` feat(api): support installed app list sorting (#45926) on
  `linw/snp-911-end-user-auth` — #47362 kept separate usage and app-time cursors.
  Both internal scans and the returned cursor use the requested order. With only
  rows 1 and 5 visible and a limit of one, the first page returns 1 and resumes after 4.
- `995de4994d4` test: use sqlite3 session in test_workspaces_members (#38775) assumes
  insertion order for OpenAPI page two. `WorkspaceMemberQueryService.list_page` still
  slices an unordered full list. The Console page path orders by name and account id.
- `583615e412f` feat: support personal access token (#45540) — the Console candidate
  API orders each workspace's apps and datasets by name and id. The service takes a
  prefix from each source, merges by name, type, id and workspace, then pages the result.
- `d1f9911848d` feat: make the SegmentService.get_segments sort stable
  (#30152) added the segment ID after position. The test counted calls
  to the sort method. #32544 used a real database but assigned three
  distinct positions. #44483 paged through tied positions one at a time.
- `310c2e38a5b` fix(api): preserve timestamp ties in message pagination (#44023) — added
  an id tie-breaker for saved messages and installed apps. Other entry points in
  `api/repositories/message_repository.py` retain timestamp-only cursors.
- `097773c9f51` refactor: migrate workflow run repository tests from mocks to …
  (#33837) follows two pages with distinct timestamps. The SQLAlchemy repository
  looks up `last_id` under the status filter. A running cursor row that finishes
  between reads is treated as missing. LogStore emits the same query with or
  without the cursor.
- `69b58b68aa2` refactor(api): unify message list and detail queries (#43754) — with two
  tied messages and a limit of one, Explore can return the second message. Console
  reports no more rows. Web and Service API count the extra row, yet their next
  cursor excludes it.
- `5008f5e89bc` fix: Use raw SQL UPDATE to set read status without triggering updated… (#31015)
  — conditioning the update on `read_at IS NULL` protected the first reader but SQLAlchemy
  still advanced `updated_at`. `697b57631ab` fix(console): keep conversation updated_at
  unchanged when marking read (#32133) explicitly assigned the column to itself.
- `a1322ddb5d6` Fix: correct has_more pagination logic in get_conversational_variable (#25484)
  — a query capped at `limit` could never return the extra row its caller checked for.
  `ed7592fe217` refactor(api): separate console conversation variable queries (#43537)
  kept a different contract. Console returns up to 100 variables, a count of returned
  rows and no continuation. The Service API supports a cursor.
- `2a29c61041d` Refactor: replace count() > 0 check with exists() (#24583) moved
  the probe outside the branch that selected the last message. `ecf74d91e25` ✨fix:
  has_more logic in ChatMessageListApi to ensure correct on behavior when no more
  messages are available. (#24661) restored the guard for short and empty pages.
- `38f9d85d5a2` fix(api): report has_more from the page the query served (#42323) —
  the query and response now share the same bounds. A requested limit of zero had been
  served as one but used as zero in the continuation check.
- `78c85ae7c1c` fix(agent): add roster publication status contract (#41435) — the
  page total includes the selected status. Publication counts omit only that filter
  and retain the user's visible agents and the search term.
- `59f8f2e7b38` fix(agent): align roster observability logs contract (#37578) added
  `webapp:<app_id>`. The log list and detail use the admitted app even when the
  selector names a different one. The export preview added in #46799 counts zero.
- `0df30dd2691` fix(agent): resolve roster file downloads versions and log filters
  (#37626) added multi-status filtering. For Agent messages, an empty error string
  matches the failed predicate but can display as success.
- `18e4ec73d6b` chore: use selectinload instead of joinedload in conversation query
  (#33014) — the annotation filter also needed `DISTINCT`. Today the repository groups
  annotated conversations by id. A completion keyword search alone still counts each
  matching message, including several from one conversation.
- `d62f0791a0a` fix(api): strip ORDER BY from pagination count subquery (#45735) —
  the count in `api/libs/pagination.py` retains the input window. The page query still
  replaces the caller's limit and offset, so it can return rows outside that window.
- `fe62177ba5f` fix: add is_cloud_only for templates (#37846) routed Learn
  Dify through the configured catalogue. In database mode a listed row in the
  requested language suppresses fallback before public and site checks. An
  unlisted row alone does not. #40395 kept this distinction.
- `a24135ae834` fix(account): make case-fallback email lookup work in both directions
  (#42541) — the oldest normalised match wins after an exact miss. In
  `api/repositories/account/repository.py`, equal timestamps still leave the choice open.
- `84ac0047727` py lint (#12102) moved a batch estimate return into the loop. With
  two inputs, the estimator previously saw one then both. It now sees only one.
  #41729 made first-document preview explicit. The repository still omits `ORDER BY`.
- `af465fb527a` fix(api): scope HITL snapshot message lookup to utilize db index (#39351) —
  app and conversation lookups each order only by creation time. With two tied messages
  for one run, SQLite selected a different message by app after `ANALYZE` changed its
  index choice. The conversation lookup kept its original result.
- `ddfd8c8525e` feat(api): add UUIDv7 implementation in SQL and Python (#22058) —
  `api/libs/uuid_utils.py` randomises the suffix within a millisecond. The next
  id can sort before the previous one or equal that millisecond's lower bound.
- `f5cae556ed9` fix(api): preserve workflow comment reply order (#46915) — replies are ordered
  by `(created_at, id)` instead of an unspecified order.

**Test case.** `api/tests/unit_tests/repositories/test_saved_message_repository.py` ›
`test_list_paginates_messages_with_tied_created_at`.
`api/tests/unit_tests/libs/test_uuid_utils.py` › `test_uuidv7_time_ordering`,
`test_uuidv7_boundary_is_minimum`. Gap: at one timestamp supply all-one then
all-zero random bytes. Check descending ids and equality with `uuidv7_boundary`.
`api/tests/unit_tests/controllers/openapi/test_knowledge_fs.py` ›
`test_list_controller_adapts_public_pagination_to_the_product_operation` checks
an empty list with both flags set. Gap: also return a truncated page without a
cursor and a resumable page without truncation.
`api/tests/unit_tests/services/knowledge_fs/test_object_storage.py` ›
`test_list_uses_lexical_cursor_without_exposing_physical_storage_paths`.
Gap: list A, B, C with limit one. Delete A after the scan. B and C must remain
reachable.
`api/tests/unit_tests/controllers/openapi/test_workspaces.py` ›
`test_members_list_paginates_with_query_params`. Gap: read five same-name members
in pages of two. Reversing unordered SQLite scans on page two yields four distinct
members across three pages despite correct totals and continuation flags.
`api/tests/unit_tests/controllers/console/test_personal_access_token.py` ›
`test_configuration_lists_and_selected_references_continue_past_first_source_page`.
Gap: mix app and dataset names across two workspaces with ties, case differences and
one source contributing the whole first page. Compare concatenated pages to a full
sort. In a 240-row SQLite fixture, changing only SQL collation from `BINARY` to
`NOCASE` lost 16 distinct rows at page size 31. Page size 100 hid the discrepancy.
`api/tests/unit_tests/services/knowledge/indexing/test_estimate.py` ›
`test_estimate_batch_preserves_first_document_contract_and_loads_its_rule` supplies
an ordered pair. Gap: read a waiting and a completed document through the repository.
Reversing unordered SQLite scans changed a preview to `EstimateDocumentAlreadyFinishedError`.
`api/tests/unit_tests/repositories/test_conversation_variable_repository.py` ›
`test_end_user_pagination_returns_all_timestamp_ties_in_id_order`,
`test_end_user_page_preserves_storage_ids_order_limit_and_cursor`;
`api/tests/unit_tests/controllers/console/app/test_conversation_variables.py` ›
`test_first_hundred_variables_keep_existing_envelope_and_order`.
`api/tests/unit_tests/repositories/test_recommended_app_catalog_repository.py` ›
`test_list_learn_dify_filters_flag_and_hides_page_categories`.
Gap: with a visible default-language app, compare no local listing with one
unlisted, private or site-less local app through both catalogue queries.
`api/tests/unit_tests/repositories/test_message_repository.py` ›
`test_timestamp_cursor_preserves_each_entrypoint_policy`,
`test_console_strict_timestamp_has_more_and_cursor_scope`,
`test_console_empty_conversation_and_cursor_from_other_conversation`.
Gap: with page size two, seed zero through three distinct timestamps. Expect only
the last case to continue and only the last two to issue the extra existence query
on Console. Repeat with two tied messages, no older rows and a limit of one. Assert
both the continuation flag and the ids on the next page for each entry point.
`api/tests/e2e_tests/containers/repositories/test_workflow_run_repository.py` ›
`test_cursor_based_pagination`.
Gap: page five running rows three at a time through both repositories. Repeat
with all times tied, then with only the third row completing between requests.
Check the next ids or the declared restart signal, including client handling.
`api/tests/unit_tests/controllers/console/explore/test_installed_app.py` ›
`test_sorted_pages_preserve_search_mode_and_permissions_across_equal_timestamps`,
`test_visible_page_scans_denied_batches_and_cursor_tracks_last_consumed_candidate`,
`test_list_rejects_cursor_for_another_sort_before_opening_sessions`.
`api/tests/unit_tests/core/helper/test_position_helper.py` ›
`test_excluded_position_data`, `test_included_position_data`.
Gap: pin and exclude the same item. Retain an eligible unranked item, then exclude
everything and verify the empty result.
`api/tests/unit_tests/core/test_model_manager.py` ›
`test_lb_model_manager_fetch_next`.
Gap: interleave two other selections between retries. Repeat with two entries at
the counter reset. Compare one cooled entry with all entries on cooldown.
`api/tests/unit_tests/services/test_app_service.py` ›
`test_list_filter_and_counts_use_server_owned_publication_state`,
`api/tests/unit_tests/controllers/console/agent/test_agent_app_collection.py` ›
`test_list_applies_visible_agent_ids_before_pagination_and_counts`;
`api/tests/unit_tests/repositories/agent/test_agent_observability_repository.py` ›
`test_resolve_source_filter_accepts_structured_sources`,
`test_count_export_logs_matches_both_sources_and_deduplicates_overlapping_filters`.
Gap: with one conversation and one message, change only the selected WebApp UUID.
Check the listed ids, detail ids and export counts before and after the change.
`test_apply_status_filter_accepts_multiple_statuses` checks the query shape.
Gap: filter stored messages by each status and compare returned ids with those
classified under that status by the unfiltered response. Include an empty error
and a paused message with a nonempty error.
`api/tests/unit_tests/repositories/test_conversation_repository.py` ›
`test_mark_commits_first_reader_without_changing_update_time_or_overwriting_on_repeat`,
`test_annotation_filter_and_pagination`,
`test_completion_keeps_message_join_duplicates_and_only_completion_rows`;
`api/tests/unit_tests/libs/test_pagination.py` ›
`test_clamped_values_agree_with_has_next`, `test_a_full_last_page_is_still_the_last_page`,
`test_count_strips_order_by_from_the_wrapped_statement`,
`test_count_preserves_caller_limit_and_offset`.
Gap: assert page ids too. For ids 5 through 1 in descending order, offset 2 and limit 4,
a first page of size 10 should contain only 3, 2, 1 if the window is supported.
`api/tests/unit_tests/repositories/account/test_repository.py` ›
`test_account_repository_prefers_exact_email_then_oldest_normalized_match`.
Gap: give two normalised matches the same timestamp and reverse insertion order. Verify
that an exact match still wins and the fallback gives the same decision both times.
`api/tests/unit_tests/services/knowledge/segments/test_adapters.py` ›
`test_segment_pagination_uses_id_to_break_duplicate_position_ties`.
Gap: repeat with child chunks. For three equal positions inserted in
orders C,A,B and B,A,C, SQLite returned A,B,C for the segments both
times. The child pages followed insertion order in each run.
`api/tests/unit_tests/services/knowledge/documents/test_adapters.py` ›
`test_latest_pipeline_log_and_empty_result` uses two different years.
Gap: reprocess the same document twice with distinct inputs. Read the
settings back through the console route. With both edits at the same
timestamp, SQLite returned the first edit. Moving only the second
timestamp forward restored the second value. Check the sequence
required by the editor before choosing a tie-breaker.
`api/tests/unit_tests/services/test_workflow_event_snapshot_service.py` ›
`test_get_message_context_by_conversation_should_scope_and_bound_message_lookup`,
`test_get_message_context_by_app_should_scope_and_bound_compatibility_lookup`.
Gap: give the two messages identical timestamps. With both scopes matching exactly
those rows, verify the same selection across both queries and insertion orders.
`api/tests/unit_tests/extensions/logstore/repositories/test_logstore_api_workflow_node_execution_repository.py` ›
`test_sql_history_excludes_recursive_tool_executions_and_retains_legacy_rows` reads history
before adding a second version. Gap: repeat that read afterwards in both protocols.
Check that neither the paused nor the nested version exposes its earlier visible row.

### DIFY-DATA-09 — Bound the data read per batch and match indexes to the access path

**Rule.** Rendering or processing a list MUST load related rows with a bounded number of
statements (join, `IN` batch, bulk insert). Evaluate a shared check once per group.
Resolve shared data before expanding one stored row into multiple response entries.
When merging references into one export, deduplicate the lookups before loading the
shared object. Keep version-specific objects distinct and preserve each reference's
own settings.
Batch file reads across selected records while preserving each record's bindings.
A file allowed for one result may appear as an unbound link in another.
When replacing per-item lookups, preserve which parents qualify even when no child matches.
Apply eligibility and ordering before pagination. Defer expensive display-only expressions
until the page is known. Preserve the page order in the outer query. Measure how many
rows evaluate the expression, even when the query count stays constant.
Distinguish “already looked up and missing” from “not loaded” through nested formatters.
A confirmed miss must not trigger another query for each parent.
For remote batches, distinguish an omitted key from failure of the entire batch.
Specify which fields allow a fallback and measure the total calls on failure,
including calls hidden in other services (DIFY-EXT-06).
Use the full lookup key in both the query (DIFY-DATA-01) and the result map.
An id-only map requires unique ids across the batch. Split the batch by type if
different types can share an id and the caller cannot consume a composite key.
Deduplicating lookup keys MUST preserve how often each match contributes to a count.
For a rate per parent, count each eligible parent once, independent of how many
child rows qualify for the numerator. Protect other aggregates in the same query too.
Counting distinct parent ids alone leaves sums and averages exposed to duplicate rows.
Specify for each field whether a child filter
selects parents, limits the rows aggregated for those parents, or does both.
For nested aggregates, define what one row represents at each stage. Group the final
result by the dimensions the caller requested. Merge averages using the original
numerators and denominators. For a global distinct count, add subgroup counts only
when their populations cannot overlap. Filter events by the field that defines
eligibility. A correlated setting on the parent may also occur on eligible events.
Separate attribution from the event being counted. A nested operation can identify
whose work to include while its caller supplies the timestamp for filtering and grouping.
When enriching historical records, bind only valid, canonical lookup keys. Map matches
back to every original spelling. Keep unresolved records in place if the history contract
requires it, without accepting malformed identifiers on new writes.
If earlier writes in a batch affect later reads, account for them when moving the query
outside the loop. For example, read the last occupied position once under the writer lock
(DIFY-DATA-05) and allocate from the next position.
Map a parent to one child only if the match is unique or the contract specifies which
child to select. Otherwise include every matching child in the aggregation.
When only the top row is needed and many can match, bound the ordered query in SQL
(DIFY-DATA-08). Neither `session.scalar(stmt)` nor `session.scalars(stmt).first()`
adds `LIMIT 1`.
Check how many rows the ORM loads even when it issues just one statement.
For wide rows, project only the columns the operation needs. Computing a position in
history must not require decoding every other version’s payload. If the query also
determines whether a row exists, distinguish absence from a row containing `NULL`. A nullable
scalar alone cannot decide between insert and update.
Check the result shape through the consumer. SQLAlchemy `scalars()` returns one
selected element per row, the first by default. Use rows or mappings when multiple
selected columns are required.
Where security or performance depends on query cost, tests MUST check the result, statement
count and relevant projections through the last use of the data. Populate optional
relations that trigger secondary lookups. Start with an empty ORM identity map so
deferred loads are visible. Keep the check for a skipped branch ahead of any
attribute read needed only on the taken branch. Verify the columns selected in
both cases. Count statements while building the projection separately
from connection checkouts and any later SQL during serialization.
For a lightweight list, compare the decisions it exposes with the
corresponding detail or execution path under the same inputs. Keep
the facts needed for those decisions in the projection. Presence,
eligibility and remaining capacity can have different meanings.
For a tree, measure child discovery separately from loading the selected content.
Vary the number of siblings at fixed depth. Batch by level where possible, keeping
children scoped to each authorised parent even when branches cross app boundaries.
Compare grouped and alternating references to the same set of rows. A loop variable
can keep only the last related object alive and hide repeated queries for adjacent keys.
Measure versions of the same parent together, without keeping extra references to
the related rows in the fixture. Include transaction boundaries in the measurement.
Rollback can expire a whole batch of ORM instances even with `expire_on_commit=False`.
For reads that upgrade legacy rows, also count writes and commits on a second pass over
the same rows. Returning the same list twice does not prove the upgrade runs only once.
An index change MUST identify the filter or sort
it serves, check existing leading columns for overlap and keep the model and migration in
sync. For a partial index, verify that the query implies its predicate and check which
rows each dialect indexes. For dynamically named indexes, account for the database's
naming scope. Before marking a collection ready, verify that a reused index belongs to
the intended table and has the required definition. A successful `IF NOT EXISTS`
statement alone cannot establish either fact. Keep owner checks in the statement (DIFY-DATA-01).

**Why.** A page of fifty parents can issue hundreds of queries. One query can still load a
quadratic amount of data if each row embeds the preceding rows. An inner join can silently drop
eligible parents. A missing index can turn one lookup into a scan, while redundant indexes add
work to every write.

**Evidence.**

- `5dfd83e9abd` feat: optimize integrations initial loading (#40118)
  separated the provider list from credentials and credit balances.
  The summary treated any configured hosting quota as sufficient.
  #47207 checked the installation source and a matching quota. #47226
  retained workspace credentials during a billing outage.
- `42b02b3a5f6` Fix/agent external knowledge retrieval (#9241) — an outer join kept external
  datasets eligible even without local documents.
- `896e5e20c08` refactor(api): extract workspace list into layered application service
  (#39822) preserved individual plan lookups for omitted workspaces. A failed batch
  of 200 can trigger 200 calls back to Billing. In contrast, `b6b3e747f3d`
  refactor(api): extract workspace member listing into layered service (#39974)
  leaves a missing RBAC role list empty. The legacy role remains a separate field.
- `ad9a5be560e` refactor(models): pass session into MCPToolProvider.load_user (#42432)
  lets the formatter reuse a supplied name. When the batch finds no account, both
  provider and tool formatters still interpret `None` as a request to load it.
- `b820ccf086c` test: use sqlite3 session in test_tool_label_manager (#38762)
  covers mixed tool types with distinct ids. `get_tools_labels` filters types
  and ids separately and groups by id alone. Production callers currently
  query API and workflow providers separately.
- `a43583a4a03` test: migrate agent workspace and publishing sessions and ORM models
  to SQLite (#40506) checked for a single exported package for two nodes. The exporter
  fetched the Agent and its snapshot for every node before checking for reuse.
- `c55bbbb69b7` refactor(agent): retire AgentDslService into workflow and agent package
  slices (#47939) loads each distinct `(agent_id, snapshot_id)` pair once. Nodes that
  share a package keep their own prompts.
- `c425e4cdd5f` refactor(api): extract installed app definition queries (#40462) kept a
  `Session.get` per API tool in `AppDefinitionQueryRepository.get_tool_icon_sources`.
  For six tools using two providers, grouped references issued two provider selects,
  alternating references six.
- `759a932bb7f` Fix: release WorkflowTool database sessions promptly (#26893) moved
  `WorkflowTool._get_workflow` into a short session. Replacing `Query.first()` lost
  the SQL limit in the empty-version branch. The normal tool provider pins a version.
- `7757bb5089b` refactor(api): Query API to select function_1 (#33565) switched
  `Conversation.first_message` to `scalar()`. Today the Console chat list still
  loads every message to get the first query when a conversation lacks a summary.
- `d522308a29c` chore: optimize memory fetch performance (#6039) narrowed message columns
  but queried attachments per message. Today `TokenBufferMemory.load_history` batches file
  rows, yet still reads the run and workflow for each attached workflow message.
- `bd1edbbe55c` perf(api): skip saved prompts when loading chat history (#44521) — each
  stored prompt already included earlier turns. The history query skips that column.
- `0677daebd86` fix: serve stable account avatars with Console sessions (#46930) — the
  contact repository pages active candidates before validating each displayed avatar.
  A single SQLite `SELECT` that projected it before paging evaluated it 100 times for
  two results in a reverse-ordered fixture. The paged subquery reduced that to two.
- `cbc0e639e4e` update sql in batch (#24801) — dataset membership still read
  `.account_id` on a string. The Phoenix query selected twelve node fields but passed
  only ids to the trace formatter. #25474 returned the ids directly for membership.
  #27937 replaced the trace query with a repository returning executions.
- `f318dd01ef8` refactor(agent): isolate version history and restore (#46093) —
  `get_version` materializes all visible snapshots to number one detail. An unreadable
  earlier configuration can block both listing and viewing a valid later version.
- `71963794a84` perf: save a node execution update without loading the stored row
  (#46410) — the projected row signals existence even when its only field, `process_data`,
  is null. The field preserves references written by other stores.
- `6e802a343ed` perf: remove the n+1 query (#29483) — two messages referencing the same
  successful run contribute two successes even though the run is loaded once.
- `ad6ed864a12` refactor(api): share console conversation queries and deletion
  (#44043) builds detached records. With an overridden model, one message, an
  annotation and both feedback sources per chat, the Console scope and page queries
  issue 15 selects for one chat and 105 for ten on SQLite. Both use two checkouts.
- `7039217c99d` test: use sqlite sessions at generation boundaries (#40095) exercises
  `PluginMigration.extract_app_tables` on one app without a model configuration.
  With eight already converted agents and enabled `react` configurations, the same
  empty plugin list costs 33 selects, 16 update statements and eight commits on each
  SQLite pass. The compatibility check runs before the mode check (DIFY-DATA-02).
- `ae94b067b3b` feat: new stats (#265) counts messages and feedback after a left join.
  `f17d4fe412c` fix: extract only `like` feedback to caculate User Satisfaction (#6553)
  restricts the join to likes. Two likes on one message still count that message twice
  in the denominator.
- `4213e6b150a` fix(agent): expose feedback in agent logs (#39994) — in Agent WebApp
  logs a keyword can narrow the message count to one while feedback rates still
  describe the conversation.
- `6f1e4a19a2c` fix: workflow avg user interaction. (#4056) — count runs by day and
  user, then average by day. Keeping the user in the outer grouping returned each
  user's own count.
- `2e716f80d2f` fix:The chart of average interaction counts per conversation show not…
  (#12199) stopped excluding conversations with a model override. Since #25979,
  message origin identifies debug interactions.
- `ed1289281d0` fix(agent): include workflow runs in monitoring stats (#39354)
  weights each daily mean latency by its message count. Two messages averaging
  1.5 seconds and one taking 2 seconds yield 5/3 seconds.
- `9c99530ffcc` fix(agent): attribute nested tool activity to its source (#42824) —
  the nested Agent binding identifies the source workflow. Daily statistics use the
  outer run's date for workflows and the message date for chatflows.
- `23ea5e35624` fix: validate retrieval attachment UUIDs and tolerate invalid image history
  (#45915) — mixed history binds one UUID for its aliases. Invalid and out-of-scope
  references retain the original text with no file details.
- `eaf4146e2ff` perf: optimize DatasetRetrieval.retrieve、RetrievalService._deduplicat…
  (#29981) batched lookups but let later child hits overwrite earlier ones.
  `f610f6895f3` fix: retrieval test and knowledge retrieval node failed in multimodal mode
  (#30210) kept the batch and grouped matching children and attachments before scoring.
- `f91f5c7401a` fix(batch_create_segment_to_index_task): count max_position in memory.
  (#12929) — the first new segment reused the existing maximum. `5389f70719a` fix(api):
  avoid per-row MAX(position) queries in batch segment import (#42233) incremented before
  assigning each position and measured the query count on a populated document.
- `43d8c3715a9` refactor(tracing): one trace pipeline behind a minimal provider interface
  (#44673) batches offloaded content. `TraceRecordRepository` still looks up each
  tool's descendants separately, including tools without children.
- `68609e1b093` feat(evaluation): add Evaluation workspaces and execution (#46141) —
  `_resume_workflow_rows` loads checkpoints together, rolls back, then reads each
  expired status. Even a fully completed batch incurs a select per row.
- `09054169c42` refactor(models): pass session into Workflow accessors (#41464) —
  `WorkflowResponseSource` uses the caller's session. For eight versions of one app
  with one author, serialisation can still issue eight account lookups and eight
  identical app-level tool checks.
- `a709c29669e` perf(api): batch segment list child chunks and attachments (#45050).
- `5d50d5fe8d9` refactor(api): isolate knowledge retrieval application boundaries
  (#44483) rechecked bindings in batches. Finalising a result still queries
  the same upload again for each bound segment linking to it.
- `26b4798e880` perf(dataset): fix N+1 database insert bottleneck in Notion sync (#39899).
- `afc63faa9d8` perf: check a credential's policy once per provider configuration (#46441).
- `56b627899eb` — "a tool call re-checks authorisation in two statements instead of seven".
- `docs/BACKEND_DATABASE_SCHEMA.md` › "Do not query other tables inside `@property`" and
  "Detect and avoid duplicate/redundant indexes".
- `c3d0cf940c5` add tenant id index for document and document_segment table (#2873) — existing
  composite indexes started with a parent id, leaving tenant-only lookups uncovered.
- `b2929900754` Fix: Ensure unique index names for pgvector knowledge tables (#19672)
  replaced fixed names with eight hex digits derived from the table. Distinct tables
  can still generate the same index name.
- `c913a629df9` feat: add partial indexes on conversations for app_id with created_at and
  updated_at (#32616) — both time indexes exclude deleted rows on PostgreSQL. The same
  migration creates full indexes on MySQL.
- `0096737486c` fix(workflow): avoid composite index scans when binding tasks (#45510) — grouping
  the correlated owner predicates kept both checks while allowing a primary-key lookup.

**Test case.** `api/tests/unit_tests/repositories/knowledge/test_segment_repository.py` ›
`test_list_segments_query_count_is_bounded_for_hierarchical_documents`.
`api/tests/unit_tests/services/knowledge/retrieval/test_attachments.py` ›
`test_published_retrieval_grants_bound_images_before_signing`.
`api/tests/unit_tests/services/model_provider/test_service.py` ›
`test_load_provider_summary_states_reads_only_lightweight_columns`,
`test_paid_only_provider_summary`. With 1, 25 and 100 custom providers
and stubbed plugin reads, SQLite issued four statements at each size
and none during serialization. Repeat with paid-only hosting and
compare eligibility for a trial workspace with and without its own key.
Gap: return 16 segments linking to one file, bound to all except the second.
SQLite issues 12 selects for the first result and 26 for all 16. Bound the
count and verify the second link alone remains unsigned.
`api/tests/unit_tests/services/workspace/test_gateways.py` ›
`test_rbac_mode_maps_batch_response_without_builtin_fallback`,
`test_plan_gateway_bulk_and_fallback`. Gap: send 201 ids and compare one omitted
plan with a failed first batch. Count both billing endpoints and verify what
happens to the good batch if the first individual lookup fails.
`api/tests/unit_tests/services/knowledge/documents/test_adapters.py` ›
`test_metadata_only_avoids_loading_full_details` checks the returned keys and skips a
helper. Gap: measure the projection too. Both paths select all 41 document columns,
including `data_source_info`, even though the metadata path returns only three fields.
`api/tests/unit_tests/repositories/test_conversation_repository.py` ›
`test_chat_status_counts_preserve_duplicate_messages_and_app_scope`,
`test_snapshots_match_existing_response_fields_and_close_all_read_sessions`.
Gap: compare SQL counts for one and ten conversations while checking both feedback
summaries. Detached serialization issues no SQL in either case.
`api/tests/unit_tests/controllers/console/agent/test_agent_versions.py` ›
`test_list_and_detail_show_only_visible_versions_with_stable_numbering`.
Gap: seed unreadable configuration in hidden version 2, then in visible version 1.
Only the latter turns listing and version 3 detail into HTTP 400 on SQLite.
Restoring version 3 succeeds in both cases. Check numbering and the SQL projection.
`api/tests/unit_tests/repositories/test_trace_record_repository.py` ›
`test_workflow_trace_loads_only_descendants_of_its_owned_tools`.
Gap: keep the same tree and switch 32 extra leaf nodes from Code to Tool. With
both adapters querying SQLite, the select count rises from 11 to 75 for SQLAlchemy
and from 11 to 107 for LogStore. Verify the parent map and token totals too.
`api/tests/unit_tests/repositories/agent/test_agent_observability_repository.py` ›
`test_merge_daily_statistics_combines_webapp_and_workflow_rows`,
`test_nested_agent_daily_statistics_preserve_source_usage_and_date`,
`test_nested_agent_logs_and_messages_keep_source_identity`,
`test_list_webapp_conversation_logs_includes_feedback_rates`,
`test_build_charts_and_summary_match_monitoring_metrics`.
Gap: add a user and an admin like to the first of two WebApp messages using 7 and
9 tokens. The daily join currently reports 3 messages and 23 tokens. Check both
counts, cost and mean latency against the original two messages.
Gap: filter to one message in a conversation with opposite ratings. Check the
filtered count and the population used for each feedback rate.
`api/tests/unit_tests/core/rag/datasource/test_retrieval_service.py` ›
`test_format_retrieval_documents_with_parent_child_summary_and_attachments`;
`api/tests/e2e_tests/containers/core/rag/retrieval/test_dataset_retrieval_integration.py` ›
`test_includes_external_datasets_without_documents`;
`api/tests/unit_tests/core/memory/test_token_buffer_memory.py` ›
`test_history_query_skips_saved_prompt_column`,
`test_message_files_are_batch_loaded_with_constant_query_count` uses messages without files.
Gap: attach one image to each of one and five messages referencing the same run. With the
app already loaded, history preparation issues five and thirteen selects respectively.
Check the run-specific settings as well as the query count.
`api/tests/unit_tests/core/tools/workflow_as_tool/test_tool.py` ›
`test_get_workflow_and_get_app_db_branches` checks the chosen version and detached state.
Gap: vary the number of published versions and count `Workflow` load events. With 50
versions at distinct times, the empty-version lookup loads all 50 graphs for one result.
`api/tests/unit_tests/models/test_model.py` › `test_conversation_summary_or_query_without_summary`.
Gap: page through a chat with 100 messages at distinct times and no linked runs.
With and without a stored summary the page currently loads 0 and 100 message entities.
`api/tests/unit_tests/tasks/test_evaluation_task.py` ›
`test_resume_workflow_rows_reuses_target_checkpoint`.
Gap: resume one and twenty completed rows. Check that no work restarts and that
reading their statuses takes a bounded number of queries across the rollback.
`api/tests/unit_tests/services/tools/test_tools_transform_service.py` ›
`test_mcp_tool_to_user_tool_with_no_user` checks the anonymous author.
Gap: list one and five MCP providers sharing an absent creator. Preserve the anonymous
author on providers and tools with the same two selects as for an existing creator.
`api/tests/unit_tests/core/tools/test_tool_label_manager.py` ›
`test_tool_label_manager_get_tools_labels_batch`.
Gap: add workflow provider A alongside API provider A and workflow provider W.
Compare the mixed request for API A and workflow W with separate lookups. The mixed
query also returns workflow A's label. Requesting both As then merges their labels.
`api/tests/unit_tests/repositories/test_app_definition_query_repository.py` ›
`test_get_tool_icon_sources_reads_model_config_and_api_provider_icons`.
Gap: compare grouped, alternating and missing providers. Check the statement count,
the original tool order and which icon wins for a duplicate name.
`api/tests/unit_tests/services/agent/test_dsl_service.py` ›
`test_export_workflow_packages_deduplicates_exact_pins_of_shared_agent` checks package
identity and leaves the original graph intact. Gap: compare exports of two and 16 nodes
with distinct prompts and assets excluded. In a SQLite probe, both sizes issued four
selects for one shared snapshot and seven for two alternating snapshots. Assert that
the query count stays constant as nodes are added for the same pins, and check each
node's package reference and prompt.
`api/tests/unit_tests/core/repositories/test_sqlalchemy_workflow_node_execution_repository.py` ›
`test_save_update_reads_only_the_stored_process_data`;
`api/tests/unit_tests/repositories/knowledge/test_dataset_read_repository.py` ›
`test_document_page_load_is_bounded_and_serialization_performs_no_queries`,
`test_query_file_lookup_binds_only_canonical_ids`,
`test_query_history_keeps_mixed_records_with_invalid_file_ids`;
`api/tests/unit_tests/controllers/test_dataset_hit_testing_http.py` ›
`test_invalid_attachment_rejected_before_retrieval`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_a_tool_call_costs_two_statements_and_two_permission_lookups`,
`api/tests/unit_tests/migrations/versions/test_2026_10_28_1200-d7e9a1c3f502_add_app_cleanup_reference_indexes.py` ›
`test_model_indexes_match_migration`, `test_upgrade_preserves_rows_and_reuses_indexes` (DIFY-DATA-16).
`api/tests/unit_tests/services/test_workflow_node_execution_trace_service.py` ›
`test_traces_serialize_creator_after_the_assembly_session_closes`.
Gap: assemble one execution with zero and seven retries, with and without its creator.
Serialisation issues no SQL, yet creator queries during assembly grow from one to eight.
Require a bounded query count while preserving each retry and the terminal entry.
`api/tests/unit_tests/controllers/console/app/test_workflow.py` ›
`test_get_published_workflows_uses_the_request_session` returns one version from a stub.
Gap: use the real list query with one and eight versions. Count SQL through response
validation with and without an author already held in the session.
Gap: append three segments to positions 1 and 7 through the real import service. Assert
positions 8, 9 and 10 and one `MAX` query. A task test that mocks import cannot check this.
Gap: pass two matching children of one parent in both orders. Assert one parent with
both children ranked by score and the higher score on the parent.
`api/tests/unit_tests/services/plugin/test_plugin_migration.py` ›
`test_extract_app_tables_checks_agent_mode_with_its_session`. Gap: compare apps with
absent, disabled and enabled agent configurations. Repeat extraction after conversion
and verify both the plugin list and which rows still require writes.
`api/tests/unit_tests/services/test_workflow_statistic_query_service.py` ›
`test_workflow_statistic_queries_delegate_to_workflow_run_repository` mocks the aggregate.
Gap: run the query with per-user counts of 1 and 5 on one day and 3 and 1 on another.
Expect two rows with means of 3 and 2, excluding other tenants and debug runs.
`api/tests/unit_tests/repositories/test_app_statistic_query_repository.py` ›
`test_app_statistic_repository_maps_results_and_preserves_query_scope` stubs SQL results.
Gap: store two messages and move an admin like from the one a user liked to the other.
Check the feedback sources that qualify and keep the message denominator at two.
The current query reports 666.67 then 1,000 likes per thousand messages.
`api/tests/unit_tests/repositories/knowledge/test_dataset_read_repository.py` ›
`test_dataset_actor_role_and_permission_members_are_tenant_scoped` checks both columns
through the grouped result for multiple members.
`api/tests/unit_tests/repositories/human_input_v2/test_contact_repository.py` ›
`test_organization_candidate_pagination_validates_only_returned_avatars` counts evaluations
and checks that the two returned avatar URLs are in order.
Gap: average three same-day conversations with 1 regular message, 5 regular messages
and 9 debug messages. Give the last two a model override. Expect a mean of 3.
Gap: compare the model and migration DDL for both conversation indexes on each dialect,
including the deletion predicate.
`api/providers/vdb/vdb-pgvector/tests/unit_tests/src/dify_vdb_pgvector/test_pgvector.py` ›
`test_create_collection_with_pg_bigm` checks one table using a mock cursor.
Gap: create two collections with the same index suffix in one PostgreSQL schema.
Check each table's indexes in the catalog before accepting its readiness marker.

### DIFY-DATA-10 — Keep queries, migrations and atomic operations portable

**Rule.** Statements, model columns and migrations MUST work on PostgreSQL and MySQL. Dialect-only
constructs (`NULLS LAST`, `JSONB`, casts in defaults, comparing JSON columns as text) are not
used directly: models use the wrappers in `api/models/types.py`, migrations branch on
`conn.dialect.name`, and a statement whose SQL differs per dialect has a test that compiles it
for each. Exercise the original statement when checking dialect-specific behaviour.
For multi-key ranking, include rows where the keys favour different winners.
Check both bound values and returned keys. When raw SQL bypasses a column's
result converter, normalise identifiers before comparing them with application keys.
When a lookup accepts several kinds of id, bind only values the column can represent.
Specify which match wins if one input names two different rows. A valid UUID can
still be a session key.
If multiple stored representations decode to one value, check predicates and uniqueness
against the stored forms. A result converter cannot change which rows SQL matches.
For legacy spellings, test both binding the predicate and loading the complete row.
Keep compatibility conversions local to reads. Migrate rows the result type cannot load.
Mark a SQLAlchemy type `cache_ok=True` only when its cache key distinguishes all
configuration that changes SQL, parameter binding or result conversion. Exercise
the same statement shape with two configurations on one engine, in both orders.
Give independent predicates distinct bind parameters, even for repeated filters on the
same field. Let the query builder allocate names independently of user input.
Compose optional predicates before emitting `WHERE`. Check each on its own and
in combination, including parameters already bound by the base query.
Bind data without SQL-literal escaping. Keep list elements intact. Apply delimiter
parsing only to formats that explicitly encode a list in a string.
Guard type-sensitive SQL functions at the argument. A separate `WHERE` condition does
not guarantee that a function receives only the rows that satisfy it.
Define positive and negative JSON filters for missing keys, explicit nulls and values of
other types. Specify both results for an empty operand list. SQL negation alone can leave
rows out of both results.
For a `CHECK` over nullable columns, test each required field set to `NULL` in isolation.
A comparison can yield SQL `UNKNOWN`, which passes a check. Require presence explicitly
in states that need the value. For conditional uniqueness, test both a concurrent
conflict and reuse after completion. Compare model DDL with the full migration chain.
Check emitted DDL on the oldest supported server for each dialect. Explicitly
spelling a default can require newer syntax even when the behaviour is unchanged.
A migration MUST establish database prerequisites before referencing them. Upgrade
and downgrade SQL MUST render offline without querying a live database. Emit SQL for data
changes or identify any required manual step in the generated script. Use only commands that
the component's minimum supported Redis version provides. In Redis Cluster, keys used together
in an atomic operation MUST share one hash slot. Check the physical keys after adding deployment
prefixes. Use a single key or a shared hash tag scoped to the protected resource.
Apply the deployment prefix exactly once. Check how single and bulk commands, scripts
and pipelines translate logical names. Include invalidation and generation counters.
Monitor queues in the producer's broker namespace. To report the full backlog,
include every priority partition the consumer reads.
Do not prefix hash fields or sorted set members as if they were keys.

**Why.** The feature works on the developers' PostgreSQL and fails with a syntax error, or
silently compares wrongly, for every self-hosted MySQL deployment. A script that succeeds
on standalone Redis can fail with `CROSSSLOT` on a cluster.

**Evidence.**

- `docs/BACKEND_DATABASE_SCHEMA.md` › "Avoid PostgreSQL-only dialect usage in models", "Guard
  migration incompatibilities with dialect checks and shared types".
- `2e1cd3db287` fix: uuid-ossp extension create failed in pgsql (#10) — a fresh install needed
  the UUID extension before creating tables whose defaults called its functions.
- `aa3c8f0657b` test(api): fix broken testcontainer tests (#25869) on `feat/rag-2` —
  #25360 kept the fix. An explicit `False` on the offload constraint emitted
  `UNIQUE NULLS DISTINCT`, unsupported on PostgreSQL 14. Omitting the option keeps
  multiple unlinked files of the same type valid.
- `fd2db631842` feat: KnowledgeFS and New Knowledge (#44165) —
  `api/models/knowledge_fs_cutover.py` checks the range of a freeze revision.
  With only that field missing, SQLite stores the row. The cleanup service still
  rejects the evidence. For upgrade jobs PostgreSQL uses a partial unique index.
  The MySQL migration indexes a generated column that is null for terminal jobs,
  while `KnowledgeFSUpgradeJob` alone emits an unconditional unique index for MySQL.
- `1fb7df12d76` fix: in alembic's offline mode (db migrate with --sql option), skip data
  operations (#3533) — generating SQL tried to query live rows. `8d60e5c3422` chore(api): fix
  Alembic offline migration compatibility (#24795) — the offline scripts explicitly named the
  missing credential conversion in both directions.
- `369892634d3` [Bugfix] Fixed an issue with UUID type queries in MySQL databases (#28941)
  bound UUIDs with hyphens for MySQL. `36e50f277f3` fix: fix all tools is deleted (#32207)
  converted ids from a raw query to strings before checking tool references.
- `1cde846bcf2` fix(dataset): integrate New RAG with KnowledgeFS (#39621) on
  `deploy/konwledge` skipped the UUID lookup for text session keys. #44165 kept
  that guard. In #48100 the shared plugin repository still tries the tenant's
  primary key first for UUID input, then the session key on a miss.
- `6a9e0b10055` feat(api): Introduce `WorkflowDraftVariable` Model (#19737) added
  `EnumText` with a compilation cache key that omits the enum class and length.
  In two otherwise identical typed literal queries, the second can return the first
  enum's member or reject a valid value. Queries on distinct mapped columns differ
  in more than the type.
- `5897b28355f` refactor: use EnumText for Provider.quota_type and consolidate ProviderQuotaType
  (#34299) — both the empty server default and SQL `NULL` decode to `None`. Only one
  matches `IS NULL`, and the column participates in a composite unique constraint.
- `fdaa073d535` fix(api): delete custom models stored with legacy model_type values
  (#39708) — `EnumText` rejected a legacy value in the `IN` list. `f08cc415462` test:
  use SQLite sessions in services core (#39058) used string-typed comparison values.
  That finds the id, but loading a manually seeded, unmigrated `text-generation` row can fail.
  The upgrade in #41326 converts those rows (DIFY-DATA-16).
- `6a857e01f67` fix multiple metadata filter's confusing setting (#16771) — reused
  placeholders made every predicate test the last value. Reversing two conditions
  changed the matches for both `AND` and `OR`.
- `88864ae086d` fix: enhance SQL query safety and add metadata key validation
  (#38307) — MyScale appended `AND` even when the score threshold had emitted no
  `WHERE`. Its error handler turns a rejected query into an empty result.
- `28478cdc414` feat: support metadata condition filter string array (#23111) doubled
  apostrophes in bound strings and stringified lists before splitting on commas. The
  current metadata filter binds list elements individually.
- `d20a8d5b770` fix: fix missing not in (#30207) made `in []` false and `not in []`
  true. `4caa56f9e1a` fix: include documents without the metadata key in negative metadata
  filters (#44753) added a null check to include missing keys with nonempty operands.
- `f5ab5e7eb35` fix: fix cannot extract elements from a scalar (#36769) — a type
  filter left `jsonb_array_elements_text` exposed to scalar keywords. Its argument
  now uses `CASE` to supply an empty array for non-arrays.
- `f43d1ae77e5` fix(api): sort installed apps without NULLS LAST for MySQL (#44029).
- `ca7065e69b6` fix(api): compare datasource credentials as JSON on MySQL (#44039).
- `736880e0465` feat: support configurable redis key prefix (#35139) maps string
  keys on wrapped commands. `RedisClientWrapper` still delegates `mget` and returns
  a raw pipeline. With a prefix, the bulk plan cache from `0ba9b9e6b57` feat: get plan
  bulk with cache (#30339) reads and writes a different key from `get` and `setex`.
- `92614765ff2` Feat/queue monitor (#20647) reads `LLEN dataset`. After #35139
  Celery can write to a prefixed list instead. A non-default priority can also
  select another list. The monitor can miss pending jobs or count another deployment's.
- `aa35579b666` fix(agent): use Redis 6.0-compatible event replay (#44420).
- `bab3db7f773` test: use SQLite sessions in core tools (#39068) replaced PostgreSQL
  `DISTINCT ON` in the test with a window query that supplied its own ordering.
- `95d68437d1b` fix(redis): Redis Cluster eval errors by adding hash tags to trigger debug
  keys (#31701) — the inbox and waiting pool now use the same tenant hash tag.

**Test case.** `.github/workflows/db-migration-test.yml` (migrations on PostgreSQL and MySQL);
`.github/workflows/mysql-transaction-tests.yml`;
`api/tests/unit_tests/repositories/test_installed_app_repository.py` ›
`test_candidates_order_compiles_without_nulls_last_for_every_dialect`;
`api/tests/unit_tests/repositories/data_source/test_credential_repository.py` ›
`test_update_if_unchanged_compiles_json_comparison_for_dialect`;
`api/tests/unit_tests/services/knowledge/segments/test_adapters.py` ›
`test_postgresql_keyword_filter_keeps_json_array_guard` (compiled SQL);
`api/tests/unit_tests/core/tools/test_tool_manager.py` ›
`test_list_default_builtin_providers_uses_persisted_defaults` makes the default also
the newest. Gap: make a non-default newer and remove the default preference as a
negative control on both engines. On SQLite the PostgreSQL case still passes
this mutation because the test replaces the query.
`api/tests/unit_tests/services/knowledge/indexing/adapters/test_redis_lock.py` ›
`test_handoff_marker_shares_physical_lock_slot`.
`api/tests/unit_tests/services/knowledge_fs/test_cleanup.py` ›
`test_cleanup_readiness_requires_exact_remote_freeze_and_activation_evidence`
clears a whole group. Gap: compare a missing digest with a missing revision at
both the database and service boundaries.
`api/tests/unit_tests/services/test_dataset_knowledge_fs_upgrade_service.py` ›
`test_create_starts_a_new_dataset_job_after_success` uses SQLite model metadata.
Gap: repeat after migration on both supported databases and reject a second active job.
`api/tests/unit_tests/extensions/test_ext_redis.py` › `test_wrapper_get_prefixes_string_keys`,
`test_wrapper_registered_script_prefixes_key_arguments`, `test_wrapper_zrem_prefixes_key_but_not_members`.
Gap: repeat `api/tests/unit_tests/services/end_user_connections/test_oauth_lifecycle.py` ›
`test_check_refreshes_and_preserves_refresh_token_identity_and_activity` through the
real wrapper with a nonempty prefix. In `RedisOAuthRefreshSingleFlight` (#47362),
`eval` takes physical keys while `get` adds the prefix. The lease check misses
before refresh. Prefixing the script keys once restores one refresh.
`api/tests/unit_tests/extensions/test_ext_celery.py` ›
`test_get_celery_broker_transport_options_includes_global_keyprefix_for_redis`.
Gap: publish through Kombu with a prefix, leave unrelated jobs on the bare queue
and compare `api/schedule/queue_monitor_task.py` with the transport's queue size.
Repeat with only a higher priority partition populated.
Gap: repeat `api/tests/e2e_tests/containers/services/test_billing_service.py` ›
`test_get_plan_bulk_with_cache_all_cache_hit` with a nonempty prefix. For plugin
providers, read twice and invalidate via pipeline. Verify a hit on the second read
and a generation change on the third.
`api/tests/unit_tests/repositories/knowledge/test_metadata_filter.py` ›
`test_sqlite_numeric_filter_only_compares_json_numbers` covers positive comparisons.
`api/providers/vdb/vdb-myscale/tests/unit_tests/src/dify_vdb_myscale/test_myscale_vector.py` ›
`test_search_with_document_filter_and_exception`, `test_search_builds_where_clause_for_cosine_threshold`.
Gap: combine both filters, then combine full-text search and document ids. Assert the
statement and both sets of bindings at the client, even when the search returns no rows.
Gap: on both engines compare `in` and `not in` for `[]` and `["0"]` against a missing key,
JSON null, numeric zero, both matching and nonmatching strings and an array.
Compare `["a,b"]` with the legacy string `a,b` and verify `O'Hare` matches one apostrophe.
Gap: apply two `contains` filters to the same metadata key in both orders. With rows
matching only one value, both or neither, verify intersection and union on both engines.
Gap: execute a keyword search over arrays, scalars, JSON null and SQL NULL on both
engines. Verify the returned ids, including matches on content alone.
Gap: pass the same API provider id as a UUID and a string through the bind and raw result
paths. `App.deleted_tools_with_session` should flag only the missing provider.
`api/tests/unit_tests/controllers/inner_api/plugin/test_wraps.py` ›
`test_should_skip_uuid_id_lookup_for_text_session_id` checks the emitted SQL.
Gap: repeat with a UUID stored as the session key. Add another user with that
primary key and verify the winning row and query order in both cases.
`api/tests/unit_tests/models/test_provider.py` › `test_provider_default_values` checks construction.
Gap: on both engines insert providers with the quota type omitted and explicitly set to SQL
`NULL`. Compare raw and mapped values, `IS NULL` matches and repeated inserts for each form.
`api/tests/e2e_tests/containers/models/test_types_enum_text.py` ›
`test_column_impl`, `test_insert_and_select`. Gap: alternate typed literals and
casts for two enums sharing a spelling. Check the returned class and emitted
length against uncached execution. Equal string values alone can mask a mismatch.
Gap: seed `text-generation` with raw SQL. Compare an id projection and the full entity
in `ProviderConfiguration._get_custom_model_record` before and after converting to `llm`.
Gap: after migrating `workflow_node_execution_offload`, insert two files of one
type with null execution ids. Repeat with the same non-null execution id and check
that only the second linked insert fails.

### DIFY-DATA-11 — A sweep over mixed rows selects its targets by an exact type match

**Rule.** Code that walks all rows of a table or log to apply one operation (revoke, migrate,
clean up) MUST select the rows it acts on by an exact, fully qualified match on their kind, and
MUST skip — not fail on — rows of other kinds that share the table (bookkeeping anchors, batch or
namespace-level records). It MUST still raise for a row of the targeted kind whose state is
inconsistent. A change that introduces a new kind of row into a swept table updates the sweeps in
the same change. When a reset invalidates dependent values, trace every store of those
values, including separate credential tables. Reissue, migrate or retire them under the
reset contract. Removing the current binding alone can leave unusable data selectable.
For a paged sweep, start without a lower bound unless the schema excludes the
sentinel. Give adjacent time windows exactly one owner for a shared endpoint.
Use the paging API's end condition. An empty result wrapper can still
be truthy when its items are empty. Bound each batch and advance the cursor by
the last candidate inspected, even when none qualify. A second query for eligible rows stays within
that candidate range (DIFY-DATA-08). A cursor bounds the range, not its membership.
If rows can become eligible between reads, either preserve the candidate ids or account
for displaced rows in a later pass. When each write removes a candidate from the next
query, advancing an offset skips rows. Repeatedly reading page one works only if each
batch removes rows and the sweep handles lack of progress (DIFY-DATA-17). Skipping
failed ids in memory does not advance a query that still returns those rows.

**Why.** A sweep that assumes every row has the shape of the first kind raises on the first
bookkeeping row, and an everyday action that triggers the sweep fails for reasons unrelated to
what the user did. A cursor based on the last eligible row can stall on a fully excluded page.

**Evidence.**

- `d71c36086bc` fix: allow workspace membership changes after KnowledgeFS initialization (#45564)
  — removing a member failed because an audit-only anchor row was treated as a resource with a
  missing revision.
- `ca966eed648` fix(knowledge-fs): allow owner transfer after batch summaries (#46091) — the
  sweep required every audit grant to be a per-resource grant; a namespace-scoped grant is not.
- `0e16d36edbd` fix(commands): purge tenant tool credentials on reset-encrypt-key-pair
  (#35396) (#35843) — old ciphertext broke tool listing. The reset added three tool
  tables, but the named provider and model credentials in `api/models/provider.py`
  survive deletion of the provider bindings.
- `b5498a373a4` Accelerate migration (#17088) scanned provider names in id order.
  Starting strictly after the nil UUID excludes that id even on a retry.
- `085bd1aa930` chore: model.query change to db.session.query (#19551) disabled
  out-of-range errors in metadata migration but kept the check on the wrapper.
  `api/commands/vector.py` still tests the wrapper even when `items` is empty.
- `8e5569f7732` fix: fix-app-site-missing command (#5714) skipped failed apps after
  counting them as processed. The next scan can return exactly the same missing sites.
- `21e1b825fe4` fix: optimize dataset cleanup task (#23828) retained a page-one loop.
  A full page of recently queried datasets never left the result. `bfc4fe1a9ae`
  fix infinite loop when clean unused dataset (#24542) advanced the page number instead.
  Disabling 50 of 51 datasets leaves the last one before the new offset.
- `bfc0d606dcd` feat: cleanup free tenants expired data like
  messages/conversations/workflow_runs/workflow_node_executions (#16490) —
  adjacent `BETWEEN` windows submit the same tenant twice at their shared boundary.
- `6ab5cf109ba` refactor: optimize free plan workflow run cleanup batching (#37227) — the sweep
  reads lightweight candidate references, checks tenant eligibility in bulk and bounds the
  deletion query by the last candidate's timestamp and id.

**Test case.** `api/tests/unit_tests/services/knowledge_fs/test_workspace_members.py` ›
`test_remove_member_with_only_greenfield_audit_anchor`,
`api/tests/unit_tests/services/knowledge_fs/test_membership_changes.py` ›
`test_deleted_real_space_missing_revision_still_blocks_membership_change`;
`api/tests/unit_tests/repositories/workspace/test_workspace_repository.py` ›
`test_owner_transfer_commits_with_expired_batch_summary_audit_and_revokes_space_grants`,
`api/tests/unit_tests/services/retention/workflow_run/test_clear_free_plan_expired_workflow_run_logs.py` ›
`test_run_target_query_is_bounded_by_candidate_high_water`.
Gap: let an older run finish between candidate and target queries on a full page.
It can displace the last candidate behind the cursor. Check recovery on the next pass.
`api/tests/unit_tests/services/test_clear_free_plan_tenant_expired_logs.py` ›
`test_process_without_tenant_ids_batches_and_scales_interval`.
Gap: scan two windows and count submissions for tenants just before, on and after
the shared endpoint. Comparing sets hides a duplicate.
`api/tests/unit_tests/commands/test_system.py` ›
`test_reset_purges_provider_and_tool_tables_for_each_tenant` checks five tables.
`test_fix_app_site_missing_rolls_back_when_signal_fails` creates the missing site in
another session. Gap: leave the failed row in place, bound the number of scans and
verify termination with a reported failure as well as progress on unrelated rows.
Gap: seed the embeddings table with a nil id and enough rows for two batches.
Check every conversion and rerun `PluginDataMigration.migrate_db_records`.
`api/tests/unit_tests/libs/test_pagination.py` › `test_has_next_is_false_for_empty_result`
checks the page. Gap: run `old_metadata_migration` on zero and one document. Bound the
number of queries and assert the command exits after exhausting its rows.
Gap: run `api/schedule/clean_unused_datasets_task.py` with 51 candidates in one cleanup
window. Exclude 0, 25 and 50 of the first 50 by recent queries. Each sweep should finish,
preserve the excluded datasets and reach the last candidate.
Gap: populate `ProviderCredential` and `ProviderModelCredential` too. Check that no old
ciphertext can be selected after reset and that unrelated system providers survive.

### DIFY-DATA-12 — A background task is idempotent, re-reads state, and is registered with the worker

**Rule.** A Celery task that can be retried or redelivered MUST produce the same result when run
twice and log the identifiers it affected. It carries ids, not objects, and re-reads the current
state when it starts and before it writes: if its target was deleted or superseded meanwhile, it
discards its own output instead of writing it. When a resource can return to the same
state, bind a command to the transition that authorised it or recheck that the current
transition is eligible. A lock on the resource alone cannot distinguish an old message.
When previous and pending operations coexist, verify ownership of each field a
finaliser changes. Matching a historical operation and reading the latest row version
does not authorise clearing a newer operation's pending state.
Admission of work that must not run twice uses an atomic claim. For a caller-supplied
idempotency key, define which normalised fields identify the request and which replay
the original values. After an ambiguous outcome, retry with the same key and effective
payload, including values resolved from mutable defaults. After a definitive rejection,
issue a new key for an edited request. Compute the fingerprint before any lossy
storage transform that would erase a distinction in the request contract. Keep
the receipt check available for retries after the operation closes.
Distinguish a request to return current state from replay of a specific operation.
A nonempty key and a matching resource state cannot identify the original request.
Test simultaneous first attempts as well as a retry after commit.
A claim proves admission. If the caller also needs guaranteed execution, make the handoff
recoverable after a lost acknowledgement or process exit. Reconcile ownership before
rescheduling. After a failed compare-and-swap, check whether the winning transaction
also recorded any required follow-up work. Acknowledge the current command only
when that work is recoverable or no longer needed. Retrying the handoff must not
repeat the original business operation.
An existing record alone cannot prove a worker started. A matching
fingerprint permits reuse of the claim. Replay success only after confirming the
promised result is available, including any bytes written outside the transaction.
A batch that changes its own selection criteria MUST keep unfinished items recoverable.
Distinguish an empty dataset from an empty set of eligible items before clearing an index.
An earlier attempt may have marked every item as in progress.
For status changes, compare the effective state before and after the write. A change
to one flag can leave index eligibility unchanged while another flag still excludes the row.
If a state transition requires rebuilding derived data, preserve that obligation on
both the status-only and combined edit paths. Supplying unchanged fields must not
suppress required work, even when the two paths use different workers.
Within retention an identical retry returns the original result or status, while a different
request using that key conflicts. For time-limited admission, recover the original deadline
on retry, including across configuration changes. Extending the lease of running work
MUST NOT extend the window to start it again.
For recurring work, anchor retries to the original schedule window. Check which rows
the producer actually selects across midnight and delayed starts. If every occurrence
must run, recover gaps between scans. Deduplication only covers selected work.
An initialiser may add only missing defaults that still apply. Preserve independent
changes made between attempts. Replacing a whole set twice can erase a concurrent edit
even when the replacement itself is idempotent.
A task module imported lazily at its dispatch site MUST be
listed in the worker's imports (`api/extensions/ext_celery.py`). Fan-out is bounded and
deduplicated, and fire-and-forget dispatch does not allocate result state it never reads.
When a service returns a retryable failure as a status, the task MUST translate it into the
worker's retry signal after saving recovery state. Bound failure retries and surface exhaustion.
Distinguish failure from waiting for another worker to release a claim (DIFY-DATA-18).

**Why.** A task that trusts the state it was enqueued with writes index entries for a document
that no longer exists; a task the worker never imported is rejected as unregistered and the work
silently does not happen; an unbounded fan-out or leaked result connection exhausts the broker.

**Evidence.**

- `api/AGENTS.md` › "Celery tasks that may be retried or redelivered must keep side effects
  idempotent and log affected resource identifiers."
- `8857292ad7b` fix(dify): retry failed archive deletion instead of reporting success (#44061)
  — the service persisted `FAILED`, but a normal return signalled success to Celery. The task
  now raises `ArchiveStorageError` so the configured backoff applies.
- `06b8640c4ae` fix(api): discard index entries of documents deleted during indexing (#44364).
- `c6b0dc6a29f` update dataset embedding model, update document status to be indexing (#7145)
  marks completed documents as indexing before clearing the collection. `bee32d960a1`
  fix #12453 #12482 (#12495) added cleanup for an empty selection. If clearing fails,
  a replay can delete the index and find no completed documents to rebuild.
- `870e73c03b2` Knowledge base API supports status updates #18147 (#18235) stopped
  reindexing a disabled document on unarchive. Since #44483, `change_status` in
  `api/repositories/knowledge/document_repository.py` compares `enabled and not archived`
  before and after each edit. Enabling an archived document also leaves the index alone.
- `4f1fe1127f7` fix: restore vectors when segments are re-enabled via API (#43865)
  — enabling a segment alone queues a reload. Supplying unchanged content takes
  the edit path. For a hierarchical segment this can enable the row without reloading
  or writing child vectors.
- `fa000ae8a73` test: use sqlite3 session in test_human_input_service (#38697) verified
  resume dispatch by run id. Today a delayed duplicate can claim a later pause on that
  run even while the new form is waiting. The worker compares the pause id it just loaded
  with the locked record, without knowing which pause prompted dispatch.
- `c59819110e4` feat(api): implement BYOA external agent backend (DIFY-3025)
  (#45918) — an early wake must retry until the caller can consume the result.
  A background poll can advance the invocation version before the wake saves
  its successor. The save fails but the worker marks the only wake done.
- `2ab88fd2747` refactor(api): rebuild console KnowledgeFS controllers as capability
  slices (#48014) — a completed import records the policy revision it may replace.
  If the source reports a failed `lastImport` for that run and a `pendingImport` for
  another run, repairing the old failure still sends a request to clear the newer
  marker using the latest source version.
- `804fac75e0e` fix(rbac): append default bindings in app_rbac initializer (#43088) —
  the worker now requests the default grant through the batch append endpoint instead
  of replacing each member's policies.
- `c96e4e80360` fix(api): register dataset tasks dispatched through lazy imports in the worker
  (#47585); `43dd5d371c1` fix(api): register trigger executor tasks at Celery startup (#46592).
- `99a7cd2182f` feat(knowledge): select models before creating a knowledge base (#45245)
  — creation freezes the selected models across uncertain retries. On replay the
  server checks initial access and members, and retains the original model choices.
- `43d8c3715a9` refactor(tracing): one trace pipeline behind a minimal provider interface
  (#44673) — `TraceRunAgg.ingest` compares a digest of the validated batch before
  applying the content capture policy. Two different inputs can leave identical spans.
- `26b0ff2a013` feat(agent): copy roster agent into workflow inline agent (#37813)
  and `b14fcd7b8d7` refactor(agent): migrate workflow composer copy and impact
  (#47505) accept any nonempty retry key on an inline node. The current binding
  determines the response. The first copy creates its Agent before updating
  the binding, without locking or conditionally claiming it.
- `943099db290` fix(agent): enforce idempotency keys during run admission (#44318) — a shared
  store atomically claims the key and request fingerprint. Only the caller receiving a
  new admission starts a local task. If the reply is lost, a retry can observe a running
  record with no scheduled task.
- `e95f4b09b07` feat(api): file transfers, and files over the openapi MCP endpoint
  (#46847) commits a digest before storing the file. A matching retry can return
  HTTP 200 before the first store fails and releases the claim.
- `6b4d449cee7` fix(plugin): compact completed auto-upgrade reservations (#47377) — new
  reservations allowed three hours to start. A retry of a pending reservation retained its
  original deadline, and completion removed the execution lease extension from the marker.
- `68a96c3cc90` fix(plugin): bound and deduplicate automatic upgrade checks (#46500)
  — the coordinator can assign a previous-day occurrence at midnight. The scheduler
  queries seconds of day on a linear range, so the last 30 seconds of that day fall
  outside both on-time scans.
- `903ca7478ec` fix(api): stop leaking Redis result connections from fire-and-forget groups
  (#44551).

**Test case.** `api/tests/unit_tests/extensions/test_ext_celery.py` ›
`test_celery_init_registers_dataset_tasks_dispatched_through_lazy_imports`;
`api/tests/unit_tests/services/retention/workflow_run/test_archive_deletion.py` ›
`test_failed_cleanup_reaches_celery_retry_instead_of_success`, `test_completed_cleanup_returns_success`;
`api/tests/unit_tests/services/knowledge/indexing/adapters/test_execution.py` ›
`test_discard_removes_keywords_written_for_a_deleted_document`;
`api/tests/unit_tests/tasks/test_initialize_created_app_rbac_access_task.py` ›
`test_initialize_created_app_rbac_access_task_batches_workspace_members`;
`api/tests/e2e_tests/containers/tasks/test_plugin_autoupgrade_coordination.py` ›
`test_producer_retry_recovers_a_pending_reservation_with_its_old_deadline`,
`test_completion_discards_ownership_fields_and_restores_the_queue_deadline`;
`api/tests/unit_tests/tasks/test_plugin_autoupgrade_coordination.py` ›
`test_scheduled_day_tracks_the_strategy_occurrence_across_midnight` checks the helper.
Gap: run the scheduler query at 23:45 and 00:00 UTC with a check due at 23:59:40.
For a check due at 00:15, compare the rows reserved with the next scan 30 and 31
seconds late. Only the earlier scan still selects that check.

`dify-agent/tests/local/dify_agent/runtime/test_run_scheduler.py` ›
`test_create_run_idempotency_replay_does_not_schedule_a_second_runner`,
`test_create_run_idempotency_conflicts_when_normalized_payload_changes`.
`api/tests/unit_tests/controllers/console/agent/test_api_access.py` ›
`test_node_composer_copy_validate_and_candidates`.
Gap: on both Workflow and Snippet, change the expected source version after copying.
A stale version returns 409 before the copy and 200 after it with any nonempty key.
Interleave two SQLite sessions after reading the roster binding with the same key.
Both return 200 with distinct inline Agent ids. Only one remains bound to the node.
`api/tests/unit_tests/services/tracing/test_service.py` ›
`test_batch_duplicate_is_idempotent_after_final_and_acceptance`,
`test_conflicting_batch_id_rolls_back_without_replacing_payload`.
Gap: with content capture off, replay a closed batch with reordered attribute keys,
then change only the omitted input text. The first replay should succeed and the
second conflict, with the same single filtered batch in storage.
`web/features/new-rag/create/__tests__/page.spec.tsx` ›
“keeps request identity frozen after an ambiguous %s response”,
“unlocks editable fields and rotates the idempotency key after a definitive %s rejection”.
`api/tests/unit_tests/services/knowledge_fs/test_control_space_commands.py` ›
`test_creation_replay_cannot_change_initial_access`,
`test_creation_replay_does_not_restore_revoked_members_or_initial_visibility`.
`api/tests/unit_tests/services/test_file_transfer_service.py` ›
`test_the_same_bytes_again_is_success_and_other_bytes_are_refused`,
`test_a_failed_store_releases_the_claim`. Gap: retry the same upload between claim
and storage, then complete or fail the first write. Check whether the file can be
loaded at the time of every successful response.
`api/tests/unit_tests/services/knowledge/documents/test_application.py` ›
`test_change_status_validates_model_only_when_restoring_the_index` checks validation.
Gap: vary both flags, apply each of the four actions twice and check the committed row
and the exact documents sent for indexing or removal on each call.
`api/tests/unit_tests/services/knowledge/segments/test_adapters.py` ›
`test_enable_only_patch_queues_reindexing_without_replacing_content`,
`test_reenable_patch_with_edits_keeps_synchronous_index_update`.
Gap: enable a disabled parent with existing children, alone and with unchanged content
or `regenerate_child_chunks=false`. Check the row and the restoration of child vectors.
`api/tests/unit_tests/repositories/knowledge/test_segment_repository.py` ›
`test_saved_segments_are_visible_before_workers_and_resume_preserves_total` checks status.
Gap: replay completion of the first batch and verify only its segments are enabled
while the next batch and the parent remain in progress.
`api/tests/unit_tests/services/knowledge/test_dataset_task_gateway.py` ›
`test_dataset_index_tasks_publish_only_after_commit` covers publication.
Gap: fail the first collection delete in `api/tasks/deal_dataset_vector_index_task.py` on
`update`. Replay the task and verify both the documents' status and their index entries.
`api/tests/unit_tests/tasks/test_human_input_timeout_tasks.py` ›
`test_resumable_pause_is_retried_on_the_next_scan_after_dispatch_failure`.
Gap: deliver one resume twice, first immediately and then after the same run pauses on
a new unanswered form. Check the persisted pause, cancellation flags and engine starts.
`api/tests/unit_tests/repositories/external_agents/test_runtime_repository.py` ›
`test_real_runtime_send_once_result_reads_do_not_consume_and_early_wake_retries`.
Gap: after the local wait ends, commit a background poll between an early wake
and its retry write. Then publish the checkpoint and verify the caller can resume
without a second business send.
`api/tests/unit_tests/tasks/test_knowledge_fs_source_import_tasks.py` ›
`test_finalize_source_import_recovers_a_stale_failed_marker_after_workflow_completion`.
Gap: repeat with a second import pending. Check its marker, source status and policy
before and after replaying the first finaliser.
Gap: lose the reply to a successful RBAC batch, add a custom grant and replay the batch.
Check the resulting bindings for one default grant and the unchanged custom grant.
Gap: interrupt the reply immediately before and after the admission write. Retry with
the same key and compare the retained status with actual runner starts. Verify the
documented recovery behaviour without starting a second owner.
Start each worker profile in isolation and check its registry against the task names
published to its queues (DIFY-TEST-12).

### DIFY-DATA-13 — Record one terminal outcome and reject late writes

**Rule.** A record that tracks asynchronous work (trigger log, run, outbox command) MUST leave
its pending state on every path: when dispatch itself raises, the record is marked failed with
the reason and the error is re-raised; when the command's target no longer exists, the command is
acknowledged — but only on proof (the local record shows the completed deletion, or the remote
side answered a typed "already gone" code). A generic conflict or an unknown error is never
treated as "done" and stays for normal retry. When a retained event log exposes the outcome,
its terminal event and status MUST commit together. Competing finalisers and late progress
writes MUST respect the winning outcome, including after cancellation. For asynchronous
persistence, check the stored state of the same execution before applying a snapshot.
Serialising updates by arrival order still lets a delayed start replace a completed result.
When accepted progress
extends an active record's lifetime, atomically extend any existing cancellation intent that
can still decide the outcome. Do not create an intent on progress or renew retention on a
rejected write.
Derive pending work from recorded attempts. A placeholder for a missing record may
look like a queued item in a detail view. An inactive indicator alone says nothing about
success.
Count queued and running nodes until each finishes, including work made ready when a
branch is skipped. An empty queue alone cannot prove completion. For required workers,
observe their outcomes before recording success. An inner handler MUST either settle
the work it still owns or let failures reach the retry or compensation boundary.
Joining a thread waits for exit
without propagating an exception from the worker. On cancellation,
stop admitting successors and account for work already queued or in flight.
Stopping a local wait authorises remote cancellation only for specified reasons.
Preserve that intent if the task id arrives late. Record the right to send, evidence
of sending and the observed remote outcome separately (DIFY-WEB-12). A remote task
can reach `canceled` independently. Check the deadline again after preparation and
before sending (DIFY-EXT-07).
For each record derived from a run, define the status for every terminal event, including
aborts and partial success. Live updates and recovery from the stored run MUST agree on
that mapping. Preserve usable intermediate results alongside an enclosing failure.
Track optional work that can outlive publication separately. Its failure can permit
retry without reopening the completed task or making the published result unavailable.
Define which version orders each state when combining snapshots.
Specify separately which rows contribute to each metric and which are eligible for
an overall verdict. Keep pauses resumable (DIFY-DATA-20).

**Why.** Records stuck in "pending" make dashboards and retries lie; commands retried forever
against a deleted target fill the queue and the logs and block whatever waits behind them. A
late write can make stopped work appear live again or send contradictory results to subscribers.

**Evidence.**

- `d8ec14027ed` fix(api): mark async workflow trigger log FAILED when dispatch raises (#42148)
  (#43009).
- `a67cd87eb02` refactor(api): establish dataset application boundaries (#41729)
  replaced a keyword thread's `join()` with `Future.result()`. The old parent could
  mark a document complete after its keyword worker failed. The vector path already
  propagated worker failures.
- `6530f2bcdb7` test: migrate document indexing task sessions to SQLite (#40092)
  checked that a failed update skips summary dispatch. `5d50d5fe8d9` refactor(api):
  isolate knowledge retrieval application boundaries (#44483) added compensation
  for updates still waiting. A caught error inside the lease can bypass it.
- `efd55756839` fix: _handle_workflow_run_partial_success args is wrong (#11562) —
  partial success carries outputs and an exception count. `62ee1fff622` fix: handle
  GraphRunAbortedEvent in TriggerPostLayer (#37350) mapped a stopped run to a failed
  trigger log. An unhandled outcome could leave the log running.
- `c159ea7d4a4` fix(evaluation): improve batch test spreadsheets (#48116) — a
  failed target may already have produced a score. Its failure and earlier score
  survive checkpoint recovery and export together.
- `64dc98e6070` fix: workflow incorrectly marked as completed while nodes are still
  executing (#30251) — a skipped edge could unblock a join without registering it as
  unfinished. `ab34f9ae093` fix(workflow): honor stop between non-streaming nodes (#41090)
  rejects new queue entries on stop. The queue still delivers previously accepted work.
- `c2473d85dcc` feat: Add summary index for knowledge. (#31625) — segment detail
  reports `not_started` for an absent or disabled summary and for a pending row.
  Only the enabled pending row makes the document `SUMMARIZING` in this case.
- `b3399642c55` feat: Add an asynchronous repository to improve workflow performance
  (#20050) queued node saves independently. With the Celery node writer today, the
  storage task protects failure cleanup, but a start delivered after success can still
  restore `running` and erase the outputs and finish time.
- `df5737c7fae` fix(knowledge): show and retry incomplete graph enrichment (#42972)
  — the branch change reached main through #44165. Published text stays searchable
  while graph repair continues. Polling follows the repair to its own outcome.
- `612ad161bcd` fix(dify-agent): atomically finalize run terminals (#39929) — a single
  conditional Redis operation appends the terminal event and updates the stored status.
- `0c82953c625` fix(dify-agent): reject non-terminal event appends after the run stream is
  sealed (#45080) — a delayed producer now checks that the run is still active in the same
  operation that would append progress.
- `2b04cb5fbd6` fix(agent): retain pending cancellation while run events are appended
  (#46568) — an active stream could outlive the request to cancel it. Each accepted append
  refreshes the expiry of an existing cancellation key in the same Redis operation.
- `2f0923470bc` fix(workflow): cancel external agent tasks on stop (DIFY-3122) (#48012)
  — user Stop can queue a remote cancellation. A system stop alone cannot. The worker
  claims the send before I/O. Even a rejection can prove sending, while a later poll can
  confirm remote cancellation without proving this worker sent anything.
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
`api/tests/unit_tests/services/knowledge/indexing/adapters/test_execution.py` ›
`test_worker_failure_marks_document_error_and_keeps_retryable_segments`,
`test_partial_worker_failure_retries_only_incomplete_segments_and_keeps_total`.
`api/tests/unit_tests/tasks/test_document_indexing_update_task.py` ›
`test_skips_summary_when_indexing_fails_or_is_paused`,
`test_lock_busy_exhaustion_fails_only_a_document_still_waiting`.
Gap: reject the first status commit or fail to build the service just after it.
The task currently returns normally, leaving `waiting` or `parsing` respectively.
Check retry or recovery separately from whether a summary was queued.
`api/tests/unit_tests/tasks/test_workflow_node_execution_tasks.py` ›
`test_task_repeated_delivery_updates_one_row`,
`test_delayed_write_preserves_node_cleanup_before_workflow_summary_finishes`.
`api/tests/unit_tests/services/knowledge/summaries/test_adapters.py` ›
`test_multiple_document_status_groups_real_rows`, `test_status_detail_counts_and_previews`.
Gap: compare detail and document state for the same segment before creation, after
queuing, when disabled and after either terminal result.
Gap: for one node execution, deliver start, success, then the original start again.
Also deliver success before the first start. Compare status, outputs and finish
time with in-order delivery from a fresh session, even after the parent has succeeded.
`web/features/new-rag/documents/__tests__/page.spec.tsx` ›
“keeps published text ready and retries only its failed graph task”.
`web/features/new-rag/documents/detail/__tests__/task-polling.spec.ts` ›
“keeps polling published text until graph repair is %s”.
Gap: give two snapshots the same task timestamp and different repair timestamps.
`resolveDocumentTask` prefers the separately observed task on a tie, even if its
repair timestamp is older. Check whether the producer guarantees a new task
version on every repair transition.
`api/tests/unit_tests/services/knowledge_fs/test_lifecycle_saga.py` ›
`test_revoke_is_acknowledged_after_matching_space_deletion_without_remote_call`,
`test_only_typed_remote_deletion_settles_revoke_while_local_delete_is_pending`,
`dify-agent/tests/integration/dify_agent/storage/test_terminal_finalization.py` ›
`test_success_and_cancel_intent_commit_exactly_one_matching_terminal`,
`dify-agent/tests/local/dify_agent/storage/test_redis_run_store.py` ›
`test_append_event_refreshes_pending_cancellation_retention`,
`test_append_event_persists_while_running_and_refreshes_ttls`,
`test_append_event_is_rejected_after_terminal_finalization`;
`api/tests/unit_tests/repositories/external_agents/test_runtime_repository.py` ›
`test_workflow_user_stop_cancels_a_known_task_and_projects_only_sent_requests`,
`test_workflow_system_stop_does_not_queue_remote_cancel`,
`test_workflow_stop_fence_and_cancel_idempotency_edge_cases`.
Gap: let the cancellation window expire while loading the pinned connection. The worker
currently uses the earlier time to send. Compare with expiry before lookup. In both
cases, a later `canceled` poll must leave the local outcome stopped.
`api/tests/unit_tests/core/app/layers/test_trigger_post_layer.py` ›
`test_on_event_updates_trigger_log_for_aborted_event`;
`api/tests/unit_tests/repositories/test_workflow_trigger_result_reconciliation.py` ›
`test_terminal_result_repairs_old_paused_trigger_without_resume`.
`api/tests/unit_tests/tasks/test_evaluation_task.py` ›
`test_failed_workflow_target_details_survive_checkpoint_and_xlsx_export`,
`test_judgment_summary_ignores_errored_items`.
Gap: combine a failed target that produced a score with a successful target. Check
both scores in the metric average and only the successful row in the pass rate.
`api/tests/unit_tests/core/app/apps/workflow/test_stop_aware_ready_queue.py` ›
`test_ready_queue_rejects_next_node_when_stop_flag_is_set`.
Gap: let the last skipped input unblock a join. Stop just before and just after enqueue.
Verify a single terminal outcome and no hang waiting for a task the queue rejected.
Gap: replay the same terminal events through both `TriggerPostLayer` implementations.
The worker's `api/core/app/layers/trigger_post_layer.py` maps partial success to success.
`api/services/trigger/execution_layer.py` leaves a running log unchanged.

### DIFY-DATA-14 — Process-wide objects carry no per-request or per-tenant state

**Rule.** An object shared by all requests of a process (a pooled HTTP client, a module-level
template or default, a cached configuration) MUST NOT be mutated with data of one request or
tenant. Copy it deeply before filling it in; keep cookies, credentials and timeouts scoped to one
send. On a reused worker, initialise request-local caches and their locks together for
each new request. A copied Python context keeps references to mutable values. Give an
independent job fresh state before it uses the cache. Within a request, if an adapter
remembers which operations it has seen, keep each result with its operation id. One
mutable result shared by a set of ids can leak across operations even in a single thread.

**Why.** A shallow copy of a shared template writes one workspace's defaults into the template
every later workspace starts from; a shared client's cookie jar replays one tenant's session
cookie on another tenant's request.

**Evidence.**

- `c9798f64258` fix(api): Trace Hierarchy, Span Status, and Broken Workflow for Arize & Phoenix Integration (#27937)
  tracked root ids in a set but kept only the last carrier. In the sequence A, B, A,
  the second A reused B's context. `7fc40e6c9ef` feat: improve phoenix workflow tracing (#35605)
  stored carriers by id. Today's exporter builds spans from each supplied trace.
- `490b6d092e5` Fix/plugin race condition (#14253) advanced a request counter before
  dispatch. The next request could no longer read the previous plugin cache or its lock.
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
`api/tests/unit_tests/core/tools/test_tool_manager.py` ›
`test_get_plugin_provider_uses_context_cache` uses stand-ins for the context variables.
Gap: run two requests on one worker with the real context variables. Expect one fetch
per request and distinct caches and locks. Repeat with an independent job launched
from a copy of the first request's context.
`api/providers/trace/trace-arize-phoenix/tests/unit_tests/src/dify_trace_arize_phoenix/test_provider.py` ›
`test_workflow_spans_keep_hierarchy_errors_and_tool_fields` checks one trace. Gap: send
A, B, A through one provider and check the trace, span and parent ids in all three exports.

### DIFY-DATA-15 — Scope a cache to the inputs and lifetime of its result

**Rule.** A cache lookup MUST distinguish every input that changes the answer. Key by
owner and parent. Include relevant settings in the key or compare the stored settings
with current values before reuse or TTL renewal. Encode compound keys so separators
inside one component cannot change how the key splits into fields. Define which writes invalidate
each copy, including unfiltered lists, aliases and worker-local copies. Invalidate using
the reader's namespace and identity. When a provider adds variants, share the key builder
or let the provider evict every affected variant, including inactive modes. When a resource
is recreated under the same name, invalidate markers for its indexes and other derived
objects as well as the resource itself. Capture the
keys before deleting related rows and evict after commit (DIFY-DATA-04).
Bypass the cache if freshness cannot be established. Before resuming reads, account
for changes made while the cache was bypassed. A refresh racing
invalidation MUST NOT republish an old result as current. Write under the generation read
at the start or condition the write on that generation. Initialise a missing generation
atomically. A delayed initialiser MUST NOT reset a newer generation or make an old entry
reachable again. Publish expiring values and their TTL atomically. Handle a miss on the
read itself even if a prior existence check succeeded.
Reconcile a marker for an entire collection only from a complete, unfiltered view.
A missing item on one page cannot establish its removal, even on the last page.
Validate the result as the consumer will read it before caching a success.
Resolve aliases without extending the source lists in place. If two names
point to the same list, merging by name can count a single row twice.
Rebuilding from the same input after eviction MUST preserve membership
and multiplicity.
For retained batches, validate every element before replacing an
existing result, even when the caller only asks for the first match.
Apply the same checks when a read populates the cache as when a
background refresh does. If the old version is still valid, preserve it
until the complete replacement can be read.
Treat unreadable entries as misses. When deleting a rejected value or clearing a
pending write after a successful flush, atomically check that the key still holds
the version read. A replacement can occupy the same key in the same generation.
When a lookup fails, keep any temporary fallback outside caches of confirmed results.
Check caching decorators as well as explicit writes (DIFY-EXT-06).
When caching is optional, handle cache errors separately. A failed cache write
MUST NOT replace a successful computation with its failure fallback.
When suppressing frequent writes, specify which fields may lag. A cooldown limits
write frequency but cannot guarantee that a skipped update will ever reach storage.
Keep exact counters independent and check the marker after a database rollback.
Memoise success indefinitely only if it cannot be reversed during the cache lifetime.
Check compensation paths too. Another reader can observe a committed marker before
a lost acknowledgement causes its removal (DIFY-DATA-02).

If a snapshot stores rendered results, account for presentation settings too.
Reuse the underlying data and render it under the current limits, or include
the settings in the cache key. Check what the next request actually receives.

A waiter that acquires a generation-specific refresh lock MUST recheck the generation and
cached value before fetching. Reuse a hit. On a miss in a new generation, release the old
lock and retry for the new generation within the original wait deadline. Apply the same
generation check to any fallback that writes to the cache.

**Why.** Two parents can assign the same local id. A lookup then returns another parent's
data. Deleting a key alone also leaves a race in which a slow reader refills it with stale
data for the entire cache lifetime. Without a second check, waiters repeat the same slow
fetch one after another. A fresh timeout on every invalidation can keep them waiting forever.

**Evidence.**

- `b2a388b7bf1` refactor(api): type Firecrawl API responses with
  TypedDict (#33691) declared optional text fields but copied values
  directly from JSON into retained pages. The status service now checks
  field types after saving the batch. A subsequent read validates the
  entire batch before selecting a page.
- `cc14bb83e0f` refactor(agent): replace Agenton with native Pydantic AI modules
  (#43833) carried formatted knowledge results across runs. The fingerprint
  covers the query and datasets but omits the set name and output limits.
  It also persists a temporary failure under the same key as a successful result.
- `522508df289` fix: add app_id to Redis cache keys for trigger nodes to ensure uniqueness
  (#28243) — reads, writes and invalidations distinguished apps with the same node id.
- `27297e954f2` refactor(api): inject trigger debug runtime (#45946) — schedule
  debugging keys include the cron expression. A hit renews the TTL and reuses the
  next run time without comparing the stored time zone with the edited one.
- `a3c7c07ecc1` use redis to cache embeddings (#2085) joined provider and model
  names with underscores. For the same query, `(p_a, b)` and `(p, a_b)` still
  produce identical keys in `CacheEmbedding._query_cache_key`.
- `f38034e4557` clean vector collection redis cache (#6494) cleared the collection
  key after deletion. `cf88aef7106` feat: support TiDB Vector full-text and hybrid
  search (#38112) added mode suffixes. The common deletion path clears neither.
- `f6a1878ceb9` fix(api): improve Vastbase vector store with Graph_Index and BM25
  full-text (#42922) caches index creation separately. After `Vector.delete` clears
  `vector_indexing_…`, a hit on `vector_index_…` skips both index statements on rebuild.
- `5741f8f9d11` fix: when delete custom model remove its cache (#38577) — deleting a
  credential required the model id and model namespace to evict the active model entry.
- `996c7d9e163` perf: using pipeline to delete redis cache (#30159) — the fixed list of
  types missed the unfiltered `:type:all` key. `14bff10201f` fix(api): remove tool provider
  list cache to fix cache inconsistency (#30323) removed the cached list.
- `e428628fcc8` enhance: avoid to use transaction Redis commands in rate limiter (#15917)
  — `SETEX` saved the limit with its expiry. The separate `EXISTS` and `GET` in
  `api/core/app/features/rate_limiting/rate_limit.py` still allow expiry before decoding.
- `64aa1426815` chore(api): cache the setup status to cut down DB access (#36966)
  remembers only completed setup. A reader that sees the setup marker before
  `AccountSetupProvisioner` compensates can keep returning true after it is removed.
- `102ee7ae137` perf: optimize generate conversation name (#29131) handles a failed
  `SETEX` like failed generation. After a lost reply the database can hold the query
  as a fallback title while the cache holds the generated title.
- `3e12f0b9fb0` fix(api): ignore broken pipe during app stop checks 🤖🤖🤖 (#41356) —
  `AppQueueManager._is_stopped` lets execution continue after a broken pipe. Its decorator
  caches this `False` for one second, delaying a fresh check even after Redis recovers.
- `5fe7b65c800` test(api): bring ssrf, provider manager and agent runner tests
  under strict pyrefly (#46460) let callers reuse catalog records. The provider
  manager adds a canonical alias to the short name's list and then appends
  the short name's rows to that same list.
- `1dbda1463e6` feat(api): cache workflow provider configurations (#37980) — checked
  the generation before publishing loaded rows. In `api/core/provider_manager.py`, a
  delayed `SET` after a missing version read can still undo a concurrent `INCR`.
- `81a38df8144` feat(api): cache remote recommended app template fetches (#40176) —
  the catalog still caches decoded JSON before mapping each app. A malformed
  entry in a 200 response can keep failing after the source has recovered.
- `6edce14e887` fix: can't debug model plugins (#38500) let successive pages
  clear and restore the same remote-plugin marker. Since #40118 only a complete,
  unfiltered first page or the full binding list can reconcile it.
- `a57b0b9b580` feat(plugin): allow disabling the tenant plugin model providers cache
  (#39632) bypasses Redis without retiring existing entries. Re-enabling reads
  before expiry can revive the old list if a change skipped invalidation.
- `200f8b800f1` fix(api): prevent plugin provider cache stampedes (#37388) — scoped the
  refresh lock to tenant and generation and skipped writes after a generation change.
- `7fb797c1211` fix(api): keep provider refresh waiters single-flight (#38226) — rechecked
  the cache after acquiring the lock and shared one wait deadline across generation changes.
- `059a1fe0905` chore: compress large plugin_model obj in redis (#38374) introduced a zlib
  prefix. The current reader accepts plain JSON and zstd. Rejecting an old zlib value
  after `MGET` can delete a newer zstd value written before the unconditional `DELETE`.
- `ca963507074` chore: optimize SQL queries that perform partial full table scans
  (#24786) set the provider's five-minute `last_used` window before SQL ran. A
  rolled-back update can suppress the next timestamp while quota updates continue.
- `2c9430313db` fix: redis for api token (#31861) — the batch job advances
  `last_used_at` only for newer timestamps. Deleting by key after commit can still
  discard a later timestamp that has yet to reach the database.

**Test case.** `api/tests/e2e_tests/containers/repositories/test_trigger_debug_repository.py` ›
`test_schedule_runtime_refreshes_ttl_and_consumes_due_event`.
`api/tests/unit_tests/services/data_source/website_crawl/test_crawling.py` ›
`test_a_reported_page_field_that_is_not_text_fails_the_status_call`.
Gap: prime Firecrawl results, then put a number in the second page's
Markdown. The failed refresh makes the first page unreadable. Repeat
without a prior status check. The first page read succeeds once, then
fails on the stored second page. Compare a failed second HTTP request,
which leaves the old result intact, and a failed replacement write.
Gap: at 14:59:30 UTC, change a daily 15:00 schedule from UTC to `Asia/Shanghai`
without changing the cron expression. Poll at 15:00 UTC. The old tick must not fire.
`api/tests/unit_tests/core/app/task_pipeline/test_message_cycle_manager.py` ›
`test_generate_conversation_name_worker_generates_and_caches_name`.
Gap: fail the cache read, then the write before and after storage. Compare persisted
names and model calls on the first attempt and a replay.
Gap: in `api/events/event_handlers/update_provider_when_message_created.py`, roll back
an update and process one more event inside the window. Read the row after the window
without sending another event. Check the exact quota delta and whether `last_used`
may still be null.
`api/tests/unit_tests/core/plugin/impl/test_model_runtime.py` ›
`test_fetch_model_providers_cache_is_tenant_isolated`,
`api/tests/unit_tests/services/credentials/test_tool_runtime_adapters.py` ›
`test_oauth_cache_reuses_only_matching_snapshots_and_invalidates_both_entries`,
`api/tests/unit_tests/core/entities/test_provider_configuration.py` ›
`test_create_update_and_delete_custom_model_credential` (cache identities),
`api/tests/unit_tests/core/plugin/test_plugin_service.py` ›
`test_filtered_model_category_does_not_reconcile_from_a_partial_result`,
`test_list_model_category_does_not_reconcile_partial_page`,
`test_list_model_category_complete_first_page_reconciles_remote_plugin_disconnect`,
`test_fetch_plugin_model_providers_skips_cache_write_when_generation_changes_during_refresh`,
`test_fetch_plugin_model_providers_waits_for_concurrent_refresh_cache_fill`,
`test_fetch_plugin_model_providers_restarts_lock_path_after_generation_changes`,
`test_fetch_plugin_model_providers_falls_back_when_generation_retries_exhaust_wait_budget`,
`test_fetch_plugin_model_providers_reads_compressed_cached_provider_without_calling_daemon`,
`test_fetch_plugin_model_providers_bypasses_redis_when_cache_disabled`.
Gap: prime Redis, bypass it, change the provider list without invalidation, then
re-enable reads before expiry. Compare with explicit invalidation.
`api/tests/unit_tests/services/test_recommended_app_catalog_gateway.py` ›
`test_remote_request_does_not_cache_failed_responses`.
Gap: follow a 200 containing an app with missing required keys with a valid
response. Check whether the next request reaches the source.
`api/tests/unit_tests/controllers/console/test_wraps.py` › `test_should_cache_completed_setup`
and `api/tests/unit_tests/services/account/test_setup_compensation.py` ›
`test_setup_marker_commit_with_lost_ack_removes_only_the_attempt_marker` run separately.
Gap: read the marker between commit and compensation. Compare cached and fresh
setup checks after compensation.
Gap: replace an unreadable value with a valid one after the read and before cleanup.
Verify that the next reader finds the replacement without calling the daemon.
`api/tests/unit_tests/services/test_api_token_service.py` ›
`test_should_surface_pending_usage_before_the_batch_flush`.
Gap: record a later use between commit and cleanup. Check the time displayed
immediately after cleanup and the time persisted by the next flush.
`api/tests/unit_tests/core/app/features/rate_limiting/test_rate_limit.py` ›
`test_should_set_redis_keys_on_first_flush`.
`api/tests/unit_tests/core/test_provider_manager.py` ›
`test_get_configurations_uses_injected_runtime_and_adds_provider_aliases`
and `test_clear_configurations_cache_rebuilds_requested_tenant`.
Gap: declare the matching provider and persist one custom model under
its short name. Count the models in the serialized provider list. A
fresh load returns two copies. Rebuilding from the same supplied records
after clearing the manager cache yields two, four and eight copies.
The canonical name alone yields one each time.
`api/tests/unit_tests/core/test_provider_manager.py` ›
`test_provider_configuration_cache_skips_write_when_version_changes_during_load`.
Gap: pause the first reader after a version miss. Let another reader fill generation zero,
then update and invalidate the source. Resume the first reader and verify that the next
lookup cannot reuse generation zero.
`dify-agent/tests/local/dify_agent/layers/knowledge/test_layer.py` ›
`test_eager_results_are_in_user_role_and_cache_uses_current_config` changes
both query and dataset. Gap: resume the same query with only the snippet
limit reduced from 200 to 8. The new prompt still contains all 180 original
characters. A fresh run includes five and an ellipsis. Also retry after a 429
with the service available and check when retrieval runs again.
Gap: after a broken pipe, make the next Redis read return a stop flag. Check for a
fresh read before the normal cache TTL expires.
Gap: expire the limit after a positive existence check. Verify the miss path runs without
trying to decode a missing value.
`api/tests/unit_tests/core/rag/embedding/test_cached_embedding.py` ›
`test_query_cache_hit_refreshes_ttl`. Gap: use both provider/model pairs above
and verify the second model computes its own vector.
`api/tests/unit_tests/core/rag/datasource/vdb/test_vector_factory.py` ›
`test_delete_clears_redis_cache_when_collection_exists` checks the unsuffixed key.
Gap: create a TiDB collection, delete via `Vector.delete` and recreate immediately
in each mode. Verify that the driver issues the second create.
`api/providers/vdb/vdb-vastbase/tests/unit_tests/src/dify_vdb_vastbase/test_vastbase_vector.py` ›
`test_create_index_builds_graph_and_fulltext_indexes`, `test_create_index_returns_early_on_cache_hit`.
Gap: repeat the delete and recreate sequence for Vastbase. Check both indexes on the new table.

### DIFY-DATA-16 — Plan migrations for populated databases and interrupted upgrades

**Rule.** Check the merged revision graph for missing parents, cycles and unintended heads.
Test the exact order of a historical interval separately from its reachability from
the current head. Adding a valid descendant MUST NOT break the interval check.
Review generated upgrade and downgrade SQL for changes outside the intended schema diff.
Before accepting an autogenerated drop, verify the migration entry point loads every
live table into its metadata in a fresh process. Importing models in the test itself
can conceal a missing registration.
Verify constraints that schema comparison can miss. Inspect the deployed
predicates and exercise both sides of each changed limit against tables
built by the migration as well as by the ORM.
Check the actual dialect before each migration test, including offline SQL generation.
After a database library upgrade, run historical conversions still on the upgrade path
with at least one row matching each conversion. Check the new data and revision stamp.
An empty table skips the code that reads rows and binds values for follow-up statements.
Render both the changed step and the full chain. Verify the target table and index
name in both directions for each supported dialect.
A name generated from today's metadata may differ from the name in a deployed revision.
If a faulty revision may already be stamped, provide a forward repair for affected databases.
Editing that revision alone will leave those installations unchanged.
Reverting a migration file does not downgrade a database. If a revision could have run,
check upgrades from its stamp with rows written before the revert. Restoring its file
beside the next revision does not mean that both will run on an empty table.
Check inferred nullability after a typing change. When a column accepts null and has a
default, compare omission, Python `None`, explicit SQL `NULL` and an existing null row.
The ORM can treat `None` as omission on insert even when an update stores it.
Before enforcing a constraint, make existing rows satisfy it and account for writers
still using the old schema. Check when a default applies. `default_factory` runs at
dataclass construction. For fields read before flush, supply a Python value of the declared
type. A SQL expression assigned as a dataclass default is still an expression at this point.
`insert_default` applies to SQLAlchemy inserts that omit the column. Neither setting supplies
a value to raw SQL or backfills existing rows. Generate per-row ids and timestamps at use time.
Check validation at the same boundaries. SQLAlchemy attribute validators do not run
on Core inserts or when loading an existing row. If a constraint must hold for all
writers, enforce it on those paths too.
When changing `server_default`, compare tables created from model metadata with tables
upgraded by Alembic. Editing the mapping alone leaves the deployed default unchanged.
Before filtering on a new derived column, check whether existing rows can disagree with
its default. Identify the authoritative source. If rows need backfilling, keep the column
in sync on writes and switch reads only after verifying the backfill.

A data conversion MUST define how old and new values coexist. When both storage
names can contain live records, search both and merge by identity before applying
the final limit. A fallback only when the new store is absent hides old records.
A delete must reach both names or stay retryable.
A comparison key can
match several distinct records. Preserve their identities and define how readers handle
ties (DIFY-DATA-08). Where the target requires merging duplicates, choose a deterministic
survivor within the full owner scope and redirect dependants before deletion.
Trace the competing writes before treating the latest timestamp as the user's
choice. A historical lookup may itself have created a newer fallback row.
A migration command MUST reject an explicitly empty filter or select nothing.
Verify the source states and target values through the registered command.
A familiar name and options can invoke a different conversion after an upgrade.
Identify which version an operator can safely run or resume.
Test both automatic selection and explicit targets on retry. If conversion also rewrites
its source, a completed source row may hold only one part of the original input.
For a dry run on the same starting data, compare the ordered changes per business key
with a successful apply. Later stages must account for earlier planned changes.
Keep each revision's conversion independent of future runtime policy changes.
Verify its output against the writer for that version. Before switching reads to a rebuilt
index, compare the kinds and ids of records emitted for the same source. Equal counts can
hide a missing record replaced by an unintended one. A route change can prevent a retry
from revisiting that index.
For steps that can commit before the revision is recorded, provide a safe
restart or an explicit recovery procedure. Verify the definition and validity of objects reused
on retry. For object copies, track transferred content and the database update separately.
A matching key alone proves neither content identity nor completion. On retry, reconcile
verified copies with pending rows or report conflicts without overwriting unrelated objects.
Specify whether a downgrade also removes matching objects found before upgrade.
If old writers stay active during a backfill, account for writes behind the cursor
before enabling readers or writers that depend on completion.
Test a downgrade after the newer writer has stored values the old schema forbids.
Migrate them explicitly or refuse the downgrade before destructive steps.
A downgrade MUST distinguish converted rows from rows that already held the target value.
When changing a unique key, test the conflict target of each writer against every
schema it can encounter. Drain incompatible writers before removing the old key.
When dropping part of a unique key, check collisions and the meaning of surviving rows
after a subsequent upgrade.
If the original values cannot be recovered, document the loss and the restore procedure.

**Why.** A clean installation misses collisions and broken references. A failed upgrade may
leave a half-built index, and a successful first pass can miss changes to rows it already read.

**Evidence.**

- `3599751f937` chore(db): use a better way to export models and remove unused table
  (#11838) moved model registration into the package and intentionally dropped
  `tool_providers`. Alembic can also propose a drop when a live model is never imported.
- `86286e1ac8c` Feat/assistant app (#2086) added a conversion from that table before
  its removal. `3e9dbe3e0a9` add pgvecto_rs support and upgrade SQLAlchemy (#3833)
  moved to SQLAlchemy 2. The conversion still indexes `Row` by string and passes
  keyword arguments to `Connection.execute`. Offline generation skips both operations.
- `a1ab4aec3de` fix db migration (#15422) — a missing parent left two heads. The fix linked
  the new revision to the existing head.
- `70975c1873a` fix: fix knowledge fs unit test failed (#45023) — the Knowledge FS
  chain can have successors. Its last revision must remain an ancestor of the sole head.
- `5d9ad430af3` feat: knowledge admin role (#5965) introduced `dataset_permissions`.
  `79df8825c82` Revert "feat: knowledge admin role" (#6018) removed its migration.
  `ce930f19b99` fix dataset operator (#6064) restored the same revision and added
  `tenant_id NOT NULL` in the next one without populating existing rows.
- `4b0480c8b3c` feat: improved MCP timeout (#23546) — the generated upgrade also dropped
  two workflow indexes. `1ffe1905578` Feat/improved mcp timeout configs (#23605) kept both
  directions limited to the timeout columns.
- `930c4cb6090` feat(api): Adjust `WorkflowDraftVariable` and `WorkflowNodeExecutionModel`
  (#20746) created a descending index on `workflow_node_executions`. The MySQL branch
  added in `c0b7ffd5d0c` feat:mysql adaptation for metadb (#28188) omits the table on
  downgrade. In isolation Alembic renders `DROP INDEX workflow_node_executions_tenant_id_idx ON no_table`.
  The full MySQL downgrade stops one revision earlier because changing the nullability
  of `sequence_number` lacks its existing type. The MySQL job in
  `.github/workflows/db-migration-test.yml` configures MySQL after its offline checks,
  which default to PostgreSQL.
  The same change edited revision 669ffd70119c to narrow
  `trigger_oauth_tenant_clients.plugin_id` from 512 to 255 characters. PostgreSQL
  installations already at that revision get the later alteration for the system
  table, but none for the tenant table.
- `cbd78c00733` fix(agent): clean legacy Agent Soul files (#41024) — offline upgrades had
  skipped the Python cleanup. A later revision removed the obsolete field with SQL, including
  on installations that had already passed the original revision.
- `3a51f2a778d` fix: workaround db migration error when adding custom_disclaimer column to
  recommended_apps (#4518) — the column initially allowed nulls. Revision d07474999927
  later filled the nulls before requiring a value.
- `237bb4595b0` more typed orm (#28494) removed explicit nullability on
  `AppTrigger.provider_name`. `Mapped[str]` inferred `NOT NULL` despite the migration.
  `f57aa08a3ff` fix: flask db check fails due to nullable mismatch between migrations
  and models (#30474) restored nullable mappings for three columns.
- `e873cea99e8` fix: SQLAlchemy deprecation warnings for default parameter (#33980) —
  `AppModelConfig.id` uses both `default_factory` and `insert_default` for UUID generation.
- `8129555642d` chore: Site to typebase (#35632) used `@validates` for the 512-character
  disclaimer limit. The text column can still hold longer values. Its Core insert test
  covered id generation and later changed to object construction (DIFY-TEST-02).
- `1e10bf525c1` refactor(models): Refine MessageAgentThought SQLAlchemy typing (#27749) —
  a new thought's `tool_labels_str` defaults to a `TextClause` until flush. Its JSON accessor
  catches the error and returns the same empty mapping as it does for the stored string.
- `d913f3dd0e4` chore(models): remove redundant server_default from dataset models (#42525)
  removed `DEFAULT false` from the DDL generated for `datasets.is_multimodal`. Revision
  d57accd375ae still installs that default. SQLAlchemy inserts supply `False` in both cases.
- `5e8c182970d` fix(agent-v2): filter workflow invite options (#37368) added the indexed
  `active_config_has_model` flag. Revision 9f4b7c2d1a80 defaults it to false without checking
  active snapshots. A pre-existing Agent with a model can disappear from both page and count.
- `37d5c166ca1` fix(migrations): correct parent_message_id for service-api records (#9132) —
  the downgrade resets all matching nil UUIDs to null, including those present before upgrade.
- `a55ba6e6141` Fix/ignore economy dataset (#1043) allowed null embedding settings.
  Revision 4bcffcd64aa4 restores `NOT NULL` on downgrade without handling existing
  nulls. A column default does not replace stored nulls.
- `98e72521f42` chore: change draft var to user scoped (#33066) —
  revision 6b5f9f8b1a2c adds `user_id` to the unique key. The previous
  `ON CONFLICT (app_id, node_id, name)` loses its unique target. Two users
  can now save the same variable, preventing the old constraint's restoration.
- `0f9fffb7a2d` fix(agent): isolate build and preview chat conversations (#39405) —
  the downgrade keeps Build when both exist. A lone Preview row survives, but
  upgrading again assigns it the Build default.
- `f5aaa50a309` fix(auth): normalize Gmail registration emails (#41249) indexed
  normalised addresses without merging existing accounts. `cd61738f335` feat(api):
  normalize additional email providers (#42112) extended the policy in a new revision
  that derives comparison keys from the original addresses.
- `0047522b0df` feat: add command cli to migration rbac scope to
  automatic_include_workspace_members (#41304) converted three scopes.
  `d84088ef74c` feat: new user add automatic add to app / dataset whitelist
  (#41363) registered a different command under the same name. It handles
  only `only_me` and turns automatic inclusion on. The old callable turns it off.
- `5c5a6e83e5b` feat(api): introduce model-type migration script (#36520) — blank table
  and model filters select all five tables and all supported types. When the older
  `__inherit__` row uses a legacy type, the dry run plans both deletion and conversion
  of that row. Applying the plan removes it before the conversion scan.
- `65ead05dfcd` test: use SQLite sessions in services plugin (#39084) covers splitting
  a legacy list by plugin category. Automatic discovery skips a complete tenant.
  Retrying with `--tenant-id` splits the tool-only list again, clearing model exclusions.
- `d069c668f8d` Model Runtime (#1858) saved a new explicit default as `llm`,
  then looked for `text-generation`. Reading it could create a second default
  under that spelling. The manual migration keeps the fallback when it is newer.
  #33580 aligned the write and lookup. Today's lookup no longer creates rows.
- `82520c144f3` fix(api): migrate legacy model types during upgrade (#41326) — the migration
  resolves collisions by timestamp and id, rewrites credential references and documents why
  it cannot safely reverse the conversion.
- `fd2db631842` feat: KnowledgeFS and New Knowledge (#44165) —
  `execute_vector_request` writes to the typed collection and also reads and
  deletes from its predecessor. It treats a lookup failure differently from
  a missing collection.
- `0620fa30945` Feat/vdb migrate command (#2562) — a matching vector store skips the dataset.
  `78198c6452c` fix: vdb-migrate command did not use for parent-child segment migration (#31605)
  added child writes. For a parent with a child and an image, the current migration sends
  the parent and child while the indexing worker sends the child and image.
- `87aa070486f` feat(api/commands): add migrate-oss to migrate from Local/OpenDAL to …
  (#25828) — `api/commands/storage.py` updates only keys copied in this invocation.
  After a failed commit, the default retry skips the existing object and leaves
  `UploadFile.storage_type` unchanged. Both runs can exit successfully.
- `4eef080524b` feat: add miss index (#44982) — concurrent index builds can commit before
  the revision stamp. The migration reuses healthy matching indexes and refuses conflicting
  definitions before creating more. Downgrade drops matching indexes even when
  they predated the upgrade.
- `1fdaf77bf7f` feat(api): add end-user connection models (#44482) on
  `linw/snp-911-end-user-auth` shared a persistence suite between both schemas.
  Mainline #47362 kept the separate comparison of reflected `CHECK` expressions.
- `9547c33067f` feat: add end-user authentication and connections (SNP-911) (#47362) —
  `api/migrations/README` describes a final pass after draining old writers. It preserves
  completed batches and catches late writes before the new meaning of a null value takes effect.

**Test case.** `api/tests/e2e_tests/contracts/migrations/test_knowledge_fs_migration_chain.py` ›
`test_upgrade_from_main_head_applies_knowledge_fs_chain_linearly`,
`test_knowledge_fs_chain_ends_in_the_single_head`.
`api/tests/unit_tests/migrations/versions/test_2026_11_27_1755-6ef794ace1e2_add_end_user_auth.py`
› `test_migrated_tables_match_runtime_models` and
`api/tests/helpers/end_user_connection_contract.py` › `test_name_limit_counts_characters`.
Widening only the SQLite migration's name check from 100 to 101 left Alembic's
`compare_metadata` empty. Both reflection and the 101-character write caught the drift.
`api/tests/unit_tests/repositories/workflow/test_draft_variable_repository.py` ›
`test_delete_node_and_delete_all_stay_inside_the_member_scope`.
Gap: exercise old and new draft upserts across revision 6b5f9f8b1a2c. Attempt
downgrade with two members' values and with a legacy null owner plus a member.
Gap: upgrade from 23db93619b9d through de95f5c77138 with a SerpAPI row and owner.
Verify the Google provider retains the id and renamed credential, and preserve an
existing target on retry. With the current dependencies and SQLite, the first matching
row raises `TypeError` and the stamp stays unchanged. An unrelated row passes.
Gap: start at revision 7e6a8693e07a with and without an existing permission. On both
engines, upgrade through 161cadc1af8d and verify each permission retains the tenant
of its dataset, or require an explicit recovery step before the schema change.
`api/tests/unit_tests/services/knowledge/datasets/test_adapters.py` ›
`test_high_quality_to_economy_update_clears_model_configuration`.
`api/tests/unit_tests/core/rag/datasource/vdb/test_vector_factory.py` ›
`test_create_multimodal_supports_image_only_first_write_and_shared_replay`.
Gap: compare ids from `IndexingExecutionAdapter._process_chunk` and
`api/commands/vector.py` for paragraph and parent-child documents with attachments.
Fail the second write, retry twice and check both the target contents and persisted route.
`api/tests/unit_tests/services/knowledge_fs/test_vector_store.py` ›
`test_legacy_and_typed_points_remain_searchable_and_deletable_together`,
`test_legacy_backend_failure_never_returns_partial_success`.
Gap: fail the legacy lookup after deleting the new copy. Check the remaining
copy and retry twice without affecting other points.
Gap: fail the database commit after `migrate-oss` copies an upload, then retry without
`--overwrite`. Compare bytes, metadata in a new session and exit status. Repeat with a
conflicting object under the same key.
Gap: at revision 4bcffcd64aa4, write both model columns as null, then attempt the
downgrade on each dialect. Check for an explicit conversion or a documented refusal.
Gap: downgrade and reapply revision d2825e7b9c10 on both databases. Check conversation
ids and roles for Build-only, Preview-only and paired bindings.
`api/tests/unit_tests/commands/test_data_migration.py` ›
`test_migration_apply_updates_all_five_tables_and_rewrites_credential_references`,
`test_migration_is_idempotent_on_second_apply` cover the manual migration.
`test_load_balancing_inherit_rows_are_deduplicated_by_normalized_model_type_before_canonicalization`
uses a newer legacy row. Gap: reverse the timestamps, compare the ordered changes and
cache invalidations, and interrupt commit to check which effects survive (DIFY-DATA-04).
Compare omitted filters, blank CSV options and an empty tenant file through Click.
The same file's `test_data_migrate_group_registers_resource_whitelist_scope_migration`
checks registration. Gap: run `data-migrate rbac-migrate-resource-whitelist-scopes`
on `all`, `specific` and `only_me`. Check the preview and the actual membership
writes. The first two scopes have direct tests for the unregistered callback.
`api/tests/unit_tests/services/plugin/test_plugin_auto_upgrade_service.py` ›
`test_creates_missing_categories_and_splits_known_plugins` checks the first split.
Gap: repeat `backfill-plugin-auto-upgrade` with and without the tenant id and reread
all inclusion and exclusion lists, including changes made after the first split.
Gap: compare setting a non-first default before and after the first lookup.
Replay both historical row sets through conversion and verify the documented
choice on reload, including the case where provenance cannot be recovered.
Gap: run the Alembic upgrade in #41326 twice on both databases with conflicting
model types. Verify the winning credentials, rewritten references and retained
unrelated rows. The manual command and the Alembic revision use different code.
`api/tests/e2e_tests/containers/migrations/test_end_user_auth_rollout_migrations.py` ›
`test_upgrade_and_downgrade_resume_after_committed_indexes_but_no_stamp`,
`test_link_refuses_an_abandoned_invalid_unique_index`,
`test_builder_backfill_keeps_committed_batches_and_catches_late_legacy_writes`.
`api/tests/unit_tests/migrations/versions/test_2026_11_27_1755-6ef794ace1e2_add_end_user_auth.py` ›
`test_mysql_uses_portable_ddl_and_backfills` checks the table for a message index.
Gap: apply the same check to revision 4474872b0ee6 using the name created by its upgrade.
`api/tests/unit_tests/migrations/test_builder_native_offline_migrations.py` ›
`test_builder_migration_exports_only_live_tables` selects both dialects for one interval.
Gap: assert the selected dialect on both full CLI exports. Compare tenant and system
column widths after upgrading from the original trigger schema and from an empty database.
Gap: render the MCP revision in both directions on each dialect and check the affected tables.
Start the Agent Soul repair with a mix of previously cleaned and legacy drafts and snapshots.
Only obsolete top-level `files` fields should change, with no further writes on a second pass.
`api/tests/unit_tests/repositories/trigger/test_app_repository.py` ›
`test_reads_return_detached_records_and_release_connections` reads a null provider
set after flush. Gap: compare ORM insert with `None` (empty string), explicit SQL
`NULL` and Core insert with `None` (both null) through a new session.
Gap: omit `is_multimodal` in raw inserts against both schemas and compare results with
SQLAlchemy inserts. Only the migrated schema supplies the value to a raw insert.
`api/tests/unit_tests/repositories/agent/test_agent_roster_repository.py` ›
`test_invite_options_uses_db_filtered_pagination` sets the flag explicitly.
Gap: upgrade with two otherwise eligible Agents, only one with a model in its active
snapshot. Verify that the page and total include exactly that Agent after migration.
Gap: omit tool labels on a new `MessageAgentThought` and check the raw field's type and
value before and after flush as well as the decoded labels.
Gap: construct two `AppModelConfig` instances and insert two more rows through
SQLAlchemy Core without ids. Verify four distinct ids and unchanged ids after flush.
`api/tests/unit_tests/models/test_model.py` › `test_site_custom_disclaimer_exceeds_limit`.
Gap: compare 512 and 513 characters at construction, Core insertion and reload.
SQLite accepts and reloads the longer text through Core. Check the intended scope of
the limit before treating it as a storage invariant.
Gap: start with one null parent and one nil UUID in scope. After upgrade and downgrade,
verify that only the converted row returns to null.
`api/tests/unit_tests/services/test_account_email.py` › `test_normalization_is_idempotent`
checks runtime values. Gap: run both email revisions on each supported database with
distinct addresses that normalise alike. Check the original ids and addresses, the
non-unique index and the comparison keys before and after reverting the extension.
Gap: compare the tables loaded by `api/migrations/env.py` with an independent list
of mapped tables. Omitting the import of `AccountWebApp` in `api/models/__init__.py`
makes a cold comparison propose dropping `account_webapps`. Importing the class
first conceals the omission.

### DIFY-DATA-17 — Prove that shared data is unused and keep enough information to retry deletion

**Rule.** Cleanup MUST verify ownership and check all surviving references before removing a
shared object. Identify which references require the target to stay alive.
A scan that reaches its limit leaves ownership unresolved. Keep those candidates,
distinguish them from confirmed references and report what must change before
a retry or maintenance scan can finish.
Apply minimum retention periods to every removal path. If explicit deletion
overrides a retention period, document the exception and test what the caller can
still recover after the cache expires.
A restorable historical version can own a resource even after publication moves the
current pointer. An intentionally weak reference need not prevent explicit retirement.
Use the same definition of active use for displayed counts and deletion. If a
remembered choice should be cleared, clear it in the deletion transaction and
protect against concurrent activation (DIFY-DATA-05).
If confirmation depends on who will lose access, bind it to the affected
references and check them atomically with deletion. A count alone can stay
constant as the affected owners change. If removal intentionally breaks live
references, define how callers recognise and repair the disconnected state.
A change that introduces a new reference MUST update both targeted deletion and
orphan scans. An empty child collection ends only the work that depends on it. Delete and
commit independent bindings even when a retry finds no children.
For cleanup triggered by closing or restarting a session, specify whether it covers
the ended session or everything active when cleanup runs. If replacement resources
must survive, bind cleanup to the ended session or generation. Replaying an
owner-wide command can select a different set after new work starts.
Apply the same eligibility test to the parent deletion and the follow-up cleanup
plan. A retry may find the parent already gone. An existing parent that did not
match the deletion predicate must not enter that retry path.
Separate the first retirement from repeated delivery of its cleanup work.
Replaying a committed retirement MUST preserve the original actor and time.
Check the remaining cleanup targets after a partial publication failure and
after success, including a retry by another actor.
For targeted deletion, check the final ids after filtering. An empty selection MUST NOT
expand to a whole collection. Keep a documented default for an omitted filter separate
from a supplied restriction that yields no valid ids (DIFY-ARCH-06).
When several owners are being removed, close admission to new references and retire all
of their references before the final check, or retain candidates for a later check.
When storage and database writes cannot commit together, retain the key or a durable
cleanup intent until deletion succeeds or absence is confirmed. Verify that the retry
entry point can rediscover the work after the parent row is gone. A detached task payload
can outlive the session but disappear on a failed enqueue (DIFY-DATA-04).
If remote removal erases
an id needed for local cleanup, retain the trusted mapping and the requested retention
policy until both steps complete. Before retiring an archive index on restore,
reconcile the required members and distinct records with the destination. Count
previously restored rows separately from missing rows and handle conflicting content
explicitly. Neither a manifest count nor a successful insert proves completeness.
Require original identifiers even where an insert could generate replacements.
When rows differ in the fields they supply, preserve each row's explicit values
regardless of which row starts the batch.
Before deleting a source after a schema change, verify that the restore path
accepts every field equivalence used to approve deletion. Test the actual
insert and subsequent read against an older archive. A dry run may never
exercise the comparison with the restored row.
An existence check that
also returns false on access denial or service failure cannot confirm absence (DIFY-EXT-03).
An object may be visible in storage before its first database row exists. Exclude such
writes from orphan deletion until registration finishes or fails. If the scanner cannot
distinguish these states, stop and drain writers first. Rechecking an absent row cannot
exclude a write still in progress.
Write a replacement under a distinct key or version. Commit the reference change before
deleting the old object. A lock shared only by writers cannot protect readers between
a delete and a save or recover the old contents if the save fails.
A retry that writes the same key and bytes may be updating an already published
object. On failure, remove only data this attempt created and no one else uses.
Apply the same ownership checks on immediate deletion, lease release and expiry.
Recheck ownership when deferred work runs and protect the object until commit.
If the commit reports an error, recheck the durable reference in a fresh transaction. If
the outcome cannot be verified, preserve both objects and report the uncertainty.
Apply the same check when a cache publishes a download. A unique object key prevents
one attempt from deleting another's file, but its own file may already be visible.
A retry MUST tolerate objects already removed by an earlier batch attempt. Test both
an explicit retry with saved progress and redelivery of the original arguments. A sweep MUST
advance past a failed item or stop and report lack of progress. Keep failed items
eligible for later retry. Distinguish retries of the same batch from failures of consecutive
pages. An early stop MUST report an incomplete sweep. For each independent scan, check
whether the target rows actually leave the first page. Neither a successful commit nor
a successful dispatch proves progress. If protected items can fill a batch,
advance past them across turns. Measure the number of records inspected separately
from the number eligible for deletion. To delete all matches, use a scoped bulk
operation or enumerate the complete set. A ranked search can return fewer matches
than exist even when its result fits in one response.

**Why.** Removing one owner can break other users' files. Discarding the only pointer after a
storage error leaves an object that still costs money and can no longer be found for deletion.
A lost commit acknowledgement can look like a rollback. Deleting the new object in response
can break a reference that actually committed. A permanently failing first batch can starve
every later item.

**Evidence.**

- `openspec/specs/agent-v2-workflow-execution/spec.md` requires each published
  version to keep its bindings. In `api/repositories/agent/agent_workspace_repository.py`,
  automatic retirement of workflow-only Agents checks the exact tenant, app,
  workflow and version. Explicit roster deletion can leave a workflow's reference
  to a missing Agent.
- `172dc9b4779` test(agent): pin retirement lifecycle business contracts
  (#43016) replayed retirement under a second account. The original audit
  fields survived while the hidden App and resource cleanup were published again.
- `5a8319907a8` refactor(agent): isolate workflow agent retirement persistence
  (#47993) — the repository deletes only Agent-mode backing Apps but returns
  all candidate App ids for cleanup. The worker assumes each App is already gone.
- `568c845f6e7` fix(agent): retire superseded Chatflow debug conversation workspaces
  (#46489) — opening a new debug chat excludes the new conversation from retirement.
  Closing the panel covers every debug workspace of that editor on the app, even if
  the browser lost the conversation id on refresh.
- `3a1f6482d7f` fix(file-scan): save the scan policy with the settings page and
  allow deleting unused scanners (#46492) counts enabled policies for both the
  displayed usage and deletion guard. The same transaction clears remembered
  choices on disabled policies and deletes the provider.
- `8e7a752b2a3` feat: add upstash as a new vector database provider (#9644)
  limited metadata lookup to 1,000 ranked hits. `delete_by_metadata_field` deletes
  just those ids. `eb1ce3dd6bc` feat: support huawei cloud vector database (#16141)
  likewise deletes only the ids in one search response, even if the total is higher.
- `7f70cadacbd` feat: support Tablestore vector database (#16601) stopped after
  100 matches. `a2048fd0f45` fix: tablestore vdb support metadata filter (#22774)
  follows continuation tokens and collects primary keys before deletion.
- `72c20daa61a` fix(plugin): preserve credentials during local replacement (#39764)
  defers cleanup until uninstall succeeds. If that cleanup fails, the daemon may no longer
  list the installation that mapped its id to the provider prefix.
- `283979fc46b` fix keyword index error when storage source is S3 (#3182) serialised
  keyword updates by dataset. In `api/repositories/knowledge/keyword_table_repository.py`,
  a failed save after deleting the fixed key can leave the next update starting from
  an empty index.
- `443e96777ba` update empty document caused delete exist collection (#6392) guarded
  document updates because the index processor treats an empty id list as a dataset wipe.
  The Notion sync path can still pass an empty list when a changed page has no indexed nodes.
- `75199442c16` feat: Implements periodic deletion of workflow run logs that exceed t…
  (#23881) queried the first batch again on failure. `32350f7a044` feat(api): add
  scheduled cleanup task for specific workflow logs (#31843) advances the cursor before
  deletion. Three different failures can now end the sweep with a success message.
  Both an unset filter and a comma-only list select expired runs from every workflow.
- `570f10d91ce` fix issues:Image file not deleted when a doc is removed #9541 (#10465) —
  cleanup missed images referenced from the document's segments.
- `a78bc507c0e` fix: dataset metadata counts when documents are deleted (#28305) — cleanup
  removed metadata bindings and moved the final commit outside the optional file branch.
- `05141ede16f` chore: optimize asynchronous deletion performance of app related data
  (#6634) — checked `SELECT.rowcount`, which SQLite reports as `-1` even for an empty
  batch. `089c3f4af0` fix(api): avoid infinite loop in _delete_records when batch deletion fails
  (#38118) stopped on a batch of exceptions. A committed delete that leaves the selected
  row in place still counts as progress in `_delete_records`.
- `dfac3e524e0` fix: reclaim conversation resources on deletion (#40792) requeues soft-deleted
  conversations. `a8e13d2648` feat(agent): support sandbox state transfer, lease keepalive,
  and retired workspace cleanup (#46796) added a cursor that wraps past failures for retired
  workspaces. The conversation query still starts from the oldest marker on every sweep.
- `638ed4eb556` fix(dataset): batch segment and document cleanup with retries (#38519) —
  `index_cleanup_done` skips completed work on an explicit retry. The original message has
  no such progress flag. Redelivery can repeat both index deletion and the billing refresh.
- `7a02240701a` feat: support clean workspace related resource (#43803) — storage cleanup
  protects shared files and keeps database references available on a failed batch.
  Since #44483, workspace dataset cleanup dispatches after deleting the dataset.
  If the broker rejects the message, repeating the workspace sweep skips that dataset
  even when its documents remain.
- `29e1831e287` refactor(api): rebuild website crawl as a domain slice (#47798)
  limits each cleanup turn to the first 100 expired receipts before excluding live
  references. With stable ordering, 100 protected receipts can hide every later
  one. The crawl change specifies at least 48 hours of ownership evidence.
  Dataset deletion can remove the last receipt earlier. After the start marker
  expires, a Jina Reader job then has no remaining proof.
- `04d93162b9c` fix(api): clean up files and runs when deleting a knowledge base (#48196)
  removes pipeline history before reclaiming document uploads. Reversing the order skips
  a file still referenced by a run, then loses the document that identified it for retry.
- `324ee5f036c` fix(api): tolerate workflow pause snapshot cleanup failure (#41581) —
  a storage error no longer blocked the next pause. `5d50d5fe8d9` refactor(api): isolate
  knowledge retrieval application boundaries (#44483) deferred cleanup until the switch
  committed and rechecked the stored key on a commit error. It also deferred large
  chat histories to maintenance. Both scans still share a per-object byte limit
  for workflow state.
- `573b4e41cb1` fix: correctly detect required columns in archived workflow run
  restore (#33403) checked the table's actual autoincrement column. Insert defaults
  can still generate a new run id for an archive with a missing or null id.
- `cf1ebdadf5a` feat(retention): add V2 workflow run archive bundlesa (#37747)
  introduced separate Parquet validation for delete and restore. Since #41358,
  deletion accepts new columns absent from the archive when their values are
  null. Restore still checksums the entire row, including the new columns.
- `0913d04d33c` test: use SQLite sessions in services retention (#39074) checks
  rollback on insert failure and zero inserts on replay. In the single-run ZIP
  path a missing log file also produces zero inserts and the archive log is removed.
- `fd2db631842` feat: KnowledgeFS and New Knowledge (#44165) —
  `KnowledgeFSObjectStorageService.put_object` removes the body on a metadata
  write error, including on an exact replay of a successful write. The
  upgrade lease cleanup checks `upload_file` references only. Ordinary document
  cleanup also recognises `local_file` references.
- `601b23413e` fix(retention): bound archive download memory and recover interrupted
  jobs (#46662) isolates ZIP keys by execution. If the cache stores `READY` but its
  acknowledgement is lost, the exception handler deletes that execution's ZIP.
  Redelivery can then return the published record with no file.
- `e5acabc3d52` test(agent): verify package icon imports with SQLite (#44993) checks
  that a failed batch registers no uploads. Icon writes precede registration. The
  storage scan in `api/commands/storage.py` requires a stopped-writer window.
- `0dfb87e5058` fix(api): keep segment attachment files in clear-orphaned-file-records (#45750)
  — the orphan scan had omitted a binding table and selected live attachments for deletion.
- `b9805fc8158` fix(api): keep active conversations during workflow log cleanup (#47570) —
  deleting an expired batch now removes a conversation only after its last message is gone.

**Test case.** `api/tests/unit_tests/services/test_app_storage_cleanup_service.py` ›
`test_shared_message_files_are_retained`, `test_partial_batch_failure_can_retry_already_deleted_objects`,
`test_access_denied_retains_references_even_if_exists_returns_false`.
`api/tests/unit_tests/services/file_scan/test_file_scan_service.py` ›
`test_provider_in_use_cannot_be_deleted`,
`test_provider_remembered_by_a_turned_off_policy_can_be_deleted`.
Gap: mix both references. Verify refusal leaves both intact. Disable the last
active policy and check the choices after a forced rollback and a successful retry.
`api/tests/unit_tests/services/agent/test_retirement_service.py` ›
`test_repeat_after_success_republishes_full_payload_and_preserves_audit`,
`test_retire_unowned_retry_after_hidden_app_enqueue_failure_preserves_full_collector_payload`.
`test_non_agent_mode_backing_app_is_never_deleted` checks the App and Site
before the worker runs. Gap: compare its synthetic Chat App with a deleted
Agent App and a missing parent on replay. Passing the emitted id to
`_delete_app_site` in SQLite removes the Chat Site while its App survives.
`api/tests/unit_tests/services/test_conversation_command_service.py` ›
`test_retire_console_debug_workspaces_commits_before_collection_and_keeps_conversation`.
Gap: repeat the close command before and after another debug conversation creates
its workspace. Only the second replay retires a new workspace. Check the intended
scope for delayed delivery and concurrent editors using the same account.
`api/tests/unit_tests/services/workspace/test_resource_cleanup_service.py` ›
`test_dataset_deletion_schedules_even_without_index_configuration` checks successful
dispatch after commit. Gap: reject dispatch, repeat the workspace sweep and check
for a recoverable job covering the remaining documents.
`api/tests/unit_tests/controllers/console/datasets/test_external.py` ›
`test_delete_and_usage_response_contracts`.
Gap: get zero uses, link a dataset and delete the external API. Deletion
returns 204. The binding remains but retrieval can no longer resolve its
configuration. Repeat with the new binding visible before confirmation.
The UI warns of lost retrieval only when it sees a positive usage count.
`api/tests/unit_tests/services/test_workflow_service.py` ›
`test_restore_historical_inline_agent_after_current_pointer_moves_uses_real_clone`,
`api/tests/unit_tests/repositories/agent/test_agent_workspace_repository.py` ›
`test_purge_archived_agent_deletes_complete_aggregate_and_preserves_workflow_binding`,
`api/tests/unit_tests/tasks/test_clean_dataset_task.py` ›
`test_dataset_cleanup_skips_external_index_without_index_configuration`,
`test_dataset_cleanup_retry_remembers_completed_index_cleanup`,
`test_dataset_cleanup_can_be_replayed_after_late_ack_redelivery`,
`test_pipeline_dataset_cleanup_removes_history_and_only_unreferenced_files`,
`api/tests/unit_tests/schedule/test_clean_workflow_runlogs_precise.py` ›
`test_delete_batch_only_deletes_conversations_without_remaining_messages`,
`api/tests/unit_tests/tasks/test_delete_conversation_task.py` ›
`test_sweeper_advances_past_failed_retired_workspaces_and_wraps`,
`api/tests/unit_tests/tasks/test_remove_app_and_related_data_task.py` ›
`test_delete_records_skips_a_persistently_failing_record_without_looping`.
`api/tests/unit_tests/services/agent/test_package_resource_importer.py` ›
`test_materialize_icons_commit_failure_rolls_back_all_uploads`,
`api/tests/unit_tests/commands/test_storage_cleanup.py` ›
`test_storage_orphan_cleanup_requires_stopped_writers`,
`test_storage_orphan_cleanup_rechecks_current_database_owners`.
Gap: pause after writing the bytes. Verify the sweep cannot remove them before
registration. After a failed commit, verify that a later sweep can find the keys.
`api/tests/unit_tests/repositories/test_upload_file_repository.py` ›
`test_large_chat_history_defers_online_deletion_until_maintenance`,
`test_opaque_payload_byte_overflow_closes_stream_and_skips_later_payloads`.
Gap: pad a valid active pause state to 16 MiB and then one byte over. At the
limit maintenance identifies an unrelated orphan. Above it two successive scans
retain both uploads. Verify the diagnostic distinguishes that case from no orphans.
`api/tests/unit_tests/services/data_source/website_crawl/test_retention.py` ›
`test_deletes_at_most_one_batch_per_turn`, `test_deletes_the_records_only_this_dataset_references`.
Gap: keep the first 100 expired jobs referenced across several turns. Check whether
the next unreferenced job is reached. Compare claiming a job at hour 25 after
routine cleanup and after deleting its last dataset, with no cached marker.
`api/providers/vdb/vdb-upstash/tests/unit_tests/src/dify_vdb_upstash/test_upstash_vector.py` ›
`test_delete_helpers_and_search` and
`api/providers/vdb/vdb-huawei-cloud/tests/unit_tests/src/dify_vdb_huawei_cloud/test_huawei_cloud_vector.py` ›
`test_crud_methods` mock part of the deletion.
`api/providers/vdb/vdb-tablestore/tests/unit_tests/src/dify_vdb_tablestore/test_tablestore_vector.py` ›
`test_write_row_and_search_helpers` combines two metadata pages.
Gap: put one more matching item than the search can return alongside an unrelated
item. Check what remains after one metadata deletion and after a retry.
Gap: keep one batch of conversation markers in place after dispatch. Run the sweep again
and check that newer markers remain reachable, including when dispatch itself fails.
Gap: fail the first three workflow log batches on two sweeps. Check the ids attempted,
the status reported to the scheduler and whether the fourth batch is ever reached.
Gap: with an external index configured, fail the second segment batch commit. Compare
replaying the original message with invoking its retry. Check the remaining rows and
how each external operation handles repetition.
Gap: suppress one deletion without raising, then bound the number of batch reads and
verify that the retained id is reported. Compare a row another worker already removed.
`api/tests/unit_tests/repositories/test_sqlalchemy_api_workflow_run_repository.py` ›
`test_replacing_pause_keeps_old_blob_when_commit_rolls_back`,
`test_replacing_pause_preserves_published_blob_when_commit_reports_failure`,
`test_replacing_pause_preserves_new_blob_when_commit_result_cannot_be_verified`.
`api/tests/unit_tests/services/retention/workflow_run/test_archive_download_preparation.py` ›
`test_stale_upload_cannot_overwrite_or_delete_a_new_execution`.
`api/tests/unit_tests/services/knowledge_fs/test_object_storage.py` ›
`test_round_trips_through_dify_default_opendal_filesystem`.
Gap: repeat the same write. Fail just before saving metadata and just after it is
saved. With the local filesystem both cases leave only the metadata. Verify that
the original remains readable before any further retry.
`api/tests/unit_tests/services/test_dataset_knowledge_fs_upgrade_file_lease.py` ›
`test_lease_release_keeps_file_referenced_by_another_legacy_document`.
Gap: point a second dataset's `local_file` at the same upload via `real_file_id`.
Compare immediate cleanup with release and expiry. Both deferred paths removed
the shared object in a SQLite and local OpenDAL fixture. Rolling back release
restored the database row alone.
`api/tests/unit_tests/services/retention/workflow_run/test_bundle_archive_maintenance.py` ›
`test_live_archive_subset_accepts_null_live_field_missing_from_archive`,
`test_live_archive_subset_rejects_non_null_live_field_missing_from_archive`.
Gap: archive before adding `workflow_runs.connection_context` in #47362. With
the new column null, deletion and restore preview pass but strict restore
rolls back on checksum mismatch. Verify a complete round trip and keep
rejecting deletion if the new field has a value.
`api/tests/unit_tests/services/retention/workflow_run/test_restore_archived_workflow_run.py` ›
`test_insert_failure_rolls_back_all_tables`, `test_dry_run_mode`,
`test_non_pk_auto_autoincrement_column_is_still_required`.
Gap: restore a ZIP with the original run id missing or null. Verify that a
generated id cannot count as a successful restore. Reverse a two-row batch
where only one row supplies `created_at` and compare the stored timestamps.
Gap: restore a single run with two expected app logs. Contrast a complete replay,
a missing member, a repeated id and a conflicting stored version. Check the rows,
the reported outcome and whether the archive log remains available for retry.
`api/tests/unit_tests/services/errors/test_plugin.py` ›
`test_preserves_credentials_when_replacing_plugin`, `test_preserves_credentials_when_daemon_uninstall_fails`.
Gap: fail local deletion after remote success. Retry with the installation absent and
verify cleanup of the original preferences. Compare with replacement, which retains them.
`api/tests/unit_tests/core/rag/datasource/keyword/jieba/test_jieba.py` ›
`test_reads_do_not_wait_for_the_keyword_writer_lock`. Gap: interrupt a file-backed index
update between delete and save, then retry it. Verify that existing terms remain searchable.
`api/tests/unit_tests/tasks/test_document_indexing_sync_task.py` ›
`test_changed_page_starts_indexing_without_publishing_source_version_early` supplies one node.
Gap: repeat with no segments and with only null node ids. Check that another document in
that dataset remains searchable through the real keyword processor. Gap: run scheduled
cleanup with one workflow id, a delimiter-only value and the documented empty default.
Verify the surviving runs for two workflows after each case.
Gap: make the terminal cache write time out before and after it takes effect.
Redeliver the task and read the object referenced by every ready result.
A failed pause snapshot deletion logs the key. Verify that cleanup can recover it after
a restart without relying on log retention.

### DIFY-DATA-18 — Check lease ownership before publishing work or releasing a claim

**Rule.** Long-running exclusive work MUST use an owner token for each attempt. Renew the
lease when needed, guard the result against loss of ownership and release only the matching
claim. During a rolling upgrade, check ownership with each supported publisher and
worker pairing. A compatible message signature does not protect a replacement claim.
Drain or isolate old workers or messages that cannot distinguish two attempts.
For a decision that depends on expiry, read the clock at settlement, after
any blocking call. Distinguish expiry from takeover. Base completion timestamps and
retry delays on the event the contract measures.
If admission requires a set of claims, acquire all of them before changing any
item. On conflict, release only this attempt's claims. After locked revalidation, hand off
only accepted items and release any claims that no longer apply.
For a queue with an active-worker flag, coordinate enqueue and wake-up
with the last worker's empty check and release. Every accepted item MUST
have a worker responsible for it or a durable way to wake one. A flag's
expiry alone starts no worker (DIFY-TEST-04).
If multiple jobs can be outstanding, track each reservation until completion.
A per-poll batch size cannot enforce a concurrency limit. An empty backlog
does not establish that the last reservation was released (DIFY-DATA-19).
When a reservation covers a logical batch, keep it across retries.
Retain a recoverable record of each dequeued item until its handoff
is confirmed, including siblings not yet submitted (DIFY-DATA-12).
When taking a snapshot for handoff, count admitted jobs before they reach durable
storage. Serialize admission with the final decision to publish. A new job can invalidate
the pending snapshot even if its cancellation callback has not run. Once the snapshot wins,
reject new work on the old owner. Define how to recover ownership if publication fails or
the process restarts.
A worker that loses ownership MUST stop publishing. On redelivery, reconcile a durable
result before attempting the work again. If a non-idempotent operation may already have run
and its outcome is unknown, report that uncertainty and refuse automatic replay.
A late acknowledgement may settle an uncertain result only for the recorded attempt
while its token remains valid for reconciliation. Revoke that right when authorising
a retry, before the next worker claims it. It grants no permission to send again.
A recovery scan that restarts from the oldest items MUST exclude live leases before the
batch limit. Recheck eligibility under lock or with a conditional write before changing state.
When waiting for a lock, share one acquisition deadline across polling and the lock
library's own waits. Match transient errors to the operation, lock and platform.
Propagate unrelated permission failures immediately. Distinguish failure to acquire
from losing ownership at release. Only the former establishes that this attempt
did no work under the lease.
State whether waiting for the lease consumes retries for subsequent work.
If the budgets must be independent, count them separately. Test the first
transient failure after a long wait, including any terminal compensation.

**Why.** An expired worker can overwrite its replacement's result or release the replacement's
lock. A retry after a failed acknowledgement can charge for the same work twice.
A batch filled with active work hides later abandoned items. A new claim can also
arrive between selection and recovery.

**Evidence.**

- `fd2db631842` feat: KnowledgeFS and New Knowledge (#44165) —
  `KnowledgeFSLifecycleSagaRunner.dispatch_one` passes the claim time as the
  completion time. The outbox checks expiry against that value. A slow provision
  can succeed after expiry if nobody reclaimed it. A retry can be due already.
- `43d8c3715a9` refactor(tracing): one trace pipeline behind a minimal provider interface
  (#44673) moved this decision into `TraceRunAgg`. Only confirmed acceptance can
  reconcile `export_lease_expired`. A late rejection leaves the outcome uncertain.
- `a8e13d2648c` feat(agent): support sandbox state transfer, lease keepalive, and retired
  workspace cleanup (#46796) — `suspendLatch` tracks jobs until durably recorded and
  invalidates the save under lock before calling its cancellation function. A successful
  seal blocks new jobs in that process. This in-memory decision does not survive a restart.
- `73b3dc3d8a8` fix(cli): tolerate Windows lock deletion contention (#46626) retried a
  denied open of the exact lock path on Windows. The library received only the time
  remaining if the next attempt found an existing lock.
- `2626e944ecd` refactor(api): inject trigger subscription renewal scheduling (#45190)
  preserved the two task arguments and sent the owner in a header. The old worker
  deleted any replacement. The new worker can still mistake a later fixed-token `1`
  reservation for the one that produced a headerless message.
- `e80d76af15c` feat: add lock for retention jobs (#31320) — the scheduled cleanup
  handlers report a skipped run for any `LockError`, even one raised on release
  after the cleanup service returned.
- `db17119a96a` fix(api): make DB migration Redis lock TTL configurable and prevent
  LockNotOwnedError from masking failures (#32299) — a heartbeat renews the claim and a
  failed release preserves the original migration error.
- `f7881bb635c` fix: make document retry batches consistent (#39978) — an earlier document
  could be committed as waiting before a later conflict prevented dispatch. The producer
  now reserves the batch before changing statuses.
- `37903722fe3` refactor: implement tenant self queue for rag tasks (#27559)
  shared a FIFO per tenant and work type. Each finishing worker could dispatch
  a full batch or clear the flag without accounting for other dispatched jobs.
- `3cb944f3185` feat: enable tenant isolation on duplicate document indexing tasks
  (#29080) handed off in `finally`. With bounded retries in #44483, duplicate
  indexing now retains its reservation on retry and hands off on exhaustion.
- `6370002fa43` perf(api): isolate External Agent worker runtime and bound memory (#48365) —
  recovery skips active dispatch leases before `LIMIT` and checks again while holding the
  invocation lock.
- `5d50d5fe8d9` refactor(api): isolate knowledge retrieval application boundaries (#44483) —
  the async task changes in this PR check the lease before publishing a result. A redelivery
  reconciles a committed outcome and refuses to repeat work with an unknown result.
  Its document cleanup uses one Celery retry counter. Lock contention can
  make the first index failure terminal even though lock waits are unbounded.

**Test case.** `api/tests/unit_tests/core/app/layers/test_trigger_post_layer.py` ›
`test_on_event_discards_stale_worker_terminal_result`,
`api/tests/unit_tests/services/tracing/test_service.py` ›
`test_late_success_wins_before_manual_retry_and_is_idempotent`,
`test_late_non_success_cannot_overwrite_lease_expiry`,
`test_manual_retry_revokes_old_heartbeat_and_ack_before_and_after_new_claim`,
`api/tests/unit_tests/repositories/external_agents/test_runtime_repository.py` ›
`test_reconcile_batches_orphans_without_counting_active_leases`,
`api/tests/unit_tests/services/knowledge/documents/test_application.py` ›
`test_retry_releases_leases_for_documents_rejected_by_locked_revalidation`,
`test_retry_releases_producer_leases_when_enqueue_fails`,
`api/tests/unit_tests/tasks/test_retry_document_indexing_task.py` ›
`test_retry_batch_requeues_without_processing_a_partial_claim`,
`api/tests/unit_tests/tasks/test_async_workflow_tasks.py` ›
`test_publication_failure_reconciles_committed_result_without_reexecution`,
`test_running_trigger_with_unknown_result_is_not_replayed`.
`api/tests/unit_tests/services/knowledge_fs/test_lifecycle_saga.py` ›
`test_integrated_provision_saga_registers_remote_space_and_acks`.
Gap: return after expiry, first without and then with takeover. Check both the
space and the command in a fresh session. Repeat with a retryable failure and
check when a new worker can start.
`api/tests/unit_tests/tasks/test_document_cleanup_retries.py` ›
`test_cleanup_retry_budget_survives_lock_waits_but_rejects_invalid_input`.
Gap: after seven busy waits, fail index cleanup once. It retries the index.
After eight waits, the same failure leaves the index for later reclamation.
Both attempts can report success after relational cleanup. Check each effect.
`api/tests/e2e_tests/containers/services/test_trigger_subscription_refresh.py` ›
`test_reservation_scope_and_expired_owner_cannot_release_replacement`.
`api/tests/unit_tests/services/trigger/test_subscription_refresh_publisher.py` ›
`test_publisher_preserves_legacy_worker_arguments_and_sends_reservation_in_headers`.
Gap: deliver a delayed message to each real worker implementation after takeover.
Check renewal calls and the surviving key for both unique and fixed replacement tokens.
`api/tests/unit_tests/tasks/test_document_indexing_task.py` ›
`test_queue_wrapper_runs_current_work_and_dispatches_waiting_work`,
`api/tests/unit_tests/tasks/test_duplicate_document_indexing_task.py` ›
`test_queue_wrapper_keeps_tenant_slot_while_attempt_will_be_retried`,
`test_queue_wrapper_releases_tenant_slot_once_retries_are_exhausted`.
Gap: enqueue A through E with `TENANT_ISOLATED_TASK_CONCURRENCY=2`.
On both priority levels of indexing, duplicate indexing and pipeline runs,
A finishing dispatches B and C. B finishing dispatches D and E while C is
still outstanding. C can then clear the flag before D or E finishes.
Check broker messages and ownership after each step.
Gap: refuse publication of B after the worker removes B and C. Neither
reaches the broker. Replaying A currently dispatches D and E instead.
Refuse C alone and check that recovering it does not repeat B.
`dify-agent-runtime/internal/server/suspend_latch_test.go` ›
`TestSuspensionInterruptedByLateAdmissionSuccessCallback`, `TestSuspensionRunJobFenced`.
Gap: delay cancellation while the save returns success. Check that it cannot seal. After
successful sealing, fail publication and restart the runtime. Verify which owner can accept work.
`cli/src/store/store.test.ts` › “shares the wait budget between Windows deletion and an existing lock”,
“propagates EPERM on other platforms without retrying”.
Gap: in `api/schedule/clean_workflow_runs_task.py`, fail first on entry, then in a
separate run on exit. Verify zero and one service calls and distinct outcomes.

### DIFY-DATA-19 — Hold each concurrency slot for exactly the work it limits

**Rule.** One admitted operation MUST acquire one slot from each applicable limit and release
it exactly once. For a hard limit, check capacity and reserve the slot atomically
(DIFY-DATA-05). If admission refreshes the limit, decide whether it applies and check
capacity using the same value. Release by the reservation actually acquired, even if
the limit changes again.
For buffered requests, reserve both a slot and the maximum bytes the reader can
accept before reading. State which limits are hard. If a valid single request can
exceed a shared target, define how it makes progress. Recheck time-sensitive grants
after waiting and before forwarding the body.
A refused submission MUST leave capacity unchanged. If the executor
rejects a submission after reservation but before returning a future,
release the slot in the submitter. No completion callback will run.
If the caller receives a future or a lazy iterator, transfer responsibility
for the release to its completion or close path. Cover setup failures, iteration failures and
early close as well as ordinary completion. If a producer starts before the first read,
its cleanup MUST also work when the iterator is closed unread. A Python generator's
`finally` block runs only if the body has started. Give a still-running producer a cleanup
owner even if a bounded wait expires.

**Why.** A second admission can reject the only request allowed by a limit of one. An early
release lets active work exceed capacity, while a leaked slot eventually blocks new work.

**Evidence.**

- `fd2db631842` feat: KnowledgeFS and New Knowledge (#44165) —
  `KnowledgeFSBufferedUploadAdmission` reserves bytes per process in arrival
  order. A reservation larger than its aggregate target runs alone. The reader
  still enforces the per-file limit.
- `ffd2f61dd94` fix: thread_pool submit count in parallel workflow not releasing (#8549) —
  attached a release callback to completed futures. `63f1dd78775` Make
  max_submit_count configurable via Config (#11673) kept the increment
  before the capacity check. A refused submission still increased the
  count. The old workflow pool was removed in #25360.
- `d05f189049` Fix: RateLimit requests were not released when a streaming generation exception
  occurred (#11540) — released the slot on both setup and iteration failures.
- `d7e00ae6917` feat: Skip Redis operations if RateLimit is disabled (#12226) —
  `RateLimit.enter` checks for disabled limits before refreshing. If the refresh
  returns zero, the first request compares the count against zero and fails.
  The next request sees the disabled limit and skips admission.
- `2626b79e9ef` fix(api): avoid duplicate streaming app concurrency admission (#45038) —
  nested admission during stream setup was removed. The outer admission lasts through
  iteration, but `RateLimit.enter` still checks `HLEN` separately from `HSET`.
- `26a43db6a4c` fix(api): wait for workflow worker cleanup before task completion (#39614)
  — the worker starts before the stream wrapper is returned. The wrapper joins on
  exhaustion or close after the first read. Closing it before that read skips the join.

**Test case.** `api/tests/unit_tests/services/test_app_generate_service.py` ›
`test_single_slot_is_held_until_stream_ends`, `test_streaming_failure_exits_rate_limit_once`,
`api/tests/unit_tests/core/app/features/rate_limiting/test_rate_limit.py` ›
`test_should_cleanup_on_explicit_close`. `test_should_handle_concurrent_enter_requests`
checks that some requests are rejected. Gap: synchronise two contenders for the last
slot and assert that only one succeeds before either releases it.
Gap: with one slot, hold the first task open and reject a second. Complete
the first and wait for its callback. The third submission must succeed.
Repeat with the executor refusing the handoff after the slot is acquired.
`test_should_sync_max_requests_from_redis_on_subsequent_flush` refreshes to a positive
limit. Gap: refresh to zero during admission. Check that the first and second calls both
return the unlimited marker and leave the active set unchanged.
`api/tests/unit_tests/core/app/apps/workflow/test_active_workflow_tasks.py` ›
`test_managed_stream_waits_for_active_worker_cleanup` and
`api/tests/unit_tests/core/app/apps/test_base_app_generator.py` ›
`test_wrap_stream_joins_worker_when_stream_closes` both read a first event.
Gap: close before that event and check that every started worker is accounted for
until it exits, including after a join timeout.
`api/tests/unit_tests/services/knowledge_fs/test_buffered_upload_admission.py` ›
`test_oversized_reservation_runs_exclusively_instead_of_failing_or_deadlocking`,
`test_admission_bounds_concurrency_and_aggregate_reserved_bytes`.
Gap: hold 5 of 10 bytes and queue 11 then 2. Let the grants approach expiry.
Fail the first waiting reader. Check order, renewals and both counters at each read.

### DIFY-DATA-20 — Separate resumable state from signals that belong to one attempt

**Rule.** Pausing work MUST preserve the state needed to continue, including any buffered
output and its delivery position. For a cooperative pause, stop new work, defer queued
tasks and include results from active workers before taking the snapshot. An empty
queue alone cannot prove the workers are idle. Check for abort or failure throughout
that wait and again before publishing the checkpoint (DIFY-OPS-05).
Before resuming, rebuild missing runtime dependencies
excluded from the checkpoint using trusted execution context. Preserve any instances
already supplied for this attempt. If completion relies on a start event held in
memory, restore the execution id, position and origin before accepting new events.
A resumed container may finish without another start. Separate the caller's history
from nested workflow tool histories even when they share an app and run.
For active duration, measure each execution segment with a monotonic clock. Finalise it
once at pause or completion. Persist the accumulated duration, including zero, and reuse it
for delayed responses. Resume with a new timer so neither pause time nor delivery lag counts.
For branching streams, preserve decisions by edge id.
Two edges can share both endpoints while selecting different branches. Skipping one edge
must not suppress a response still reachable through another. Before streaming a variable,
wait for upstream writes to that selector on the chosen path. An existing value can
still be the previous turn's value or the default. A node's result covers only its own
contribution. A mismatch with the accumulated reply does not justify replacing the whole
message, which can contain earlier nodes, iterations or a resumed prefix.
Distinguish progress from the terminal value. If both use the same selector, specify
what a downstream Answer should stream and return. Closing a stream does not guarantee
that its deltas reconstruct the final value.
When the stream must reconstruct the answer, verify the exact text,
order and completion markers across the pause. Check what reached
the consumer independently of the final graph result.
For custom outputs, close each selector that emitted deltas exactly once. A one-time
assignment MUST NOT emit an empty end marker. The consumer may treat that marker as
the entire value even when the node result contains the assignment.
Distinguish continuing a suspended iteration from starting the next one. A fresh
iteration inherits shared state and loop variables but MUST NOT reuse outputs of
the previous iteration's child nodes. Match event metadata by execution id within
the run. Concurrent executions of one node can finish in reverse order.
Ending a listener for a pause MUST NOT cancel the operation. If the execution continues
after a listener detaches, its deadline remains active. Every terminal outcome, including
partial success, MUST disarm the timer. A timeout callback MUST recheck
that its attempt is still running before requesting cancellation, even if its timer was
cancelled on pause or completion.
When reusing an identifier, scope stop signals to their attempt or retire stale signals only
when proceeding with a valid resume. An abandoned resume MUST leave live cancellation intact.
When several reasons belong to one pause, check the whole current pause for conditions
that forbid resumption before acting on a wake-up. Form ids, page boundaries and worker
delivery order MUST NOT decide whether an already ineligible pause resumes.
A worker's `finally` MUST settle only its own attempt. A resumed run can be `running`
again with the same run and task ids before the earlier worker exits (DIFY-DATA-12).

**Why.** A resumed operation can silently skip or repeat output. It can also stop immediately
because the previous listener marked the shared id as cancelled during cleanup.

**Evidence.**

- `6efdc946616` refactor: consume events after pause/abort and improve API clarity
  (#28328) drained queued events on exit. An active worker could still publish
  after that drain. The separate pause path restored in #32060 waits for
  active workers. Graphon also checks for commands while waiting.
- `5f4cdd66fa8` fix(workflow): IF-ELSE nodes connected to the same subsequent node cause
  execution to stop (#8247) — graph construction had discarded the second edge to the
  same target even when it used a different branch handle.
- `19b0a8ce087` test: use SQLite sessions in core repositories (#39067) checks timeout
  transitions one form at a time. `5d50d5fe8d9` refactor(api): isolate knowledge retrieval
  application boundaries (#44483) recovers legacy pauses per terminal form. A submitted
  form can request resume before the sweep handles a sibling's global expiry.
- `798fd5e4c06` fix(api): restore Human Input completion events (#42082) —
  the V1 filter pairs the title with its execution and reads the timeout from the
  bound form. V2 nodes emit their own completion events.
- `f439e081b55` fix: loop streaming by clearing stale subgraph variables (#30059) —
  when an iteration emitted no chunks, the stream could fall back to the previous
  iteration's text. The next iteration now starts with those outputs cleared.
- `187bfafe8b0` fix: fix assign value stand as default (#30651) compared each Answer node's
  output with the entire reply. Replaying today's loop events through that handler reduces
  `inside|inside|after` to `after`. `ae0a26f5b6a` revert: "fix: fix assign value stand as
  default (#30651)" (#30717) removed the replacement.
- `b63dfbf654e` fix(api): defer streaming response until referenced variables are
  updated (#30832) — the v1 assigner now declares its target. Without that dependency,
  the stream emits the default even when the final answer contains the updated value.
- `cfc2d96b56a` feat(agent): stream Agent V2 text output in plain runs (#43986) —
  a plain run can stream text before a tool call and return only the text after it.
  The default-value strategy withholds the deltas.
- `839f4e0eb14` fix(agent): close only the custom variable streams the transformer opened
  (#47579) — a spurious end marker reduced `HEADFINALTAIL` to `HEADTAIL` in the reply
  even though the Answer node succeeded with the full text.
- `10285432d22` fix: accumulate workflow elapsed time across resumptions (#44161) —
  persistence and streaming share a settled duration. A checkpoint carries the total,
  while the start reading and lock belong only to the current segment.
- `d72ee32ba1f` fix: preserve ResponseStreamFilter state across workflow pause/resume (#38540)
  — the checkpoint gained state from the actual output filter alongside the graph state.
  `62adebcf4ec` test: reclassify response filter regressions (#40706)
  compared the complete streamed text with the answer on uninterrupted
  runs. The resume case checked only that both answer nodes emitted chunks.
- `b88dd17fc10` feat(workflow_cycle_manager): Removes redundant repository methods
  and adds caching (#22597) moved completion lookups into the execution cycle.
  With resumable workflows, `api/services/workflow_run_agg.py` now seeds the index
  and persistence layer from stored history before delivering events.
- `934a20e745f` fix: restore tracing after HITL workflow resume (#36064) — workflow and
  advanced chat resumed without their transient trace manager. Both now recreate a missing
  trace scope before passing the restored entity to the execution layers.
- `7fd2f4f4e8a` fix(api): prevent HITL pause from aborting workflow resume (#39485) — a pause
  ends the current listener without arming its abort path.
- `6e80f42f386` fix(api): decouple response listeners from execution lifecycle (#39813)
  gave the execution attempt its own timer. Detaching the listener leaves the timer
  active. The coordinator rejects a late timeout after pause or completion.
  `78e7fce2ae8` fix(chatflow): cancel watchdog on workflow terminal events (#45029)
  made the chat queue stop the listener and timer on success, partial success and failure.
- `50d6c19ef43` fix(api): clear stale cancellation signals when resuming a paused workflow
  (#40905) — a resumed attempt reused the task id and inherited the previous stop request.
- `9547c33067f` feat: add end-user authentication and connections (SNP-911) (#47362) —
  `web_workflow_worker` settles unfinished Web runs on exit. The write checks the
  owner and `running` state but cannot distinguish a subsequent resume.

**Test case.** `api/tests/unit_tests/core/app/layers/test_pause_state_persist_layer.py` ›
`test_resumption_preserves_current_external_wait_snapshot_bytes`.
Gap: pause with one queued task and one active worker. Have the worker return
after the event queue first becomes empty. Check that its result enters the snapshot
and the queued task runs once on resume. Repeat with an abort during that wait.

`api/tests/unit_tests/services/test_workflow_run_agg.py` ›
`test_elapsed_time_accumulates_across_pauses_and_matches_delayed_stream_responses`.
`api/tests/unit_tests/services/test_workflow_persistence.py` ›
`test_resumption_restores_container_execution_before_terminal_event`,
`test_workflow_tool_resume_updates_existing_running_container`,
`test_root_resume_isolates_same_app_workflow_tool_origin`.
`api/tests/unit_tests/tasks/test_workflow_execution_tasks.py` ›
`test_celery_roundtrip_preserves_accumulated_duration_on_create_update_and_redelivery`
repeats each task immediately. Gap: replay a paused snapshot after success. Verify that
status, duration and finish time stay together (DIFY-DATA-13).
`api/tests/unit_tests/tasks/app_generate/test_workflow_execute_task.py` ›
`test_resume_app_execution_clears_stale_cancellation_signals_before_resuming`,
`test_resume_app_execution_keeps_cancellation_signals_when_resume_is_abandoned`.
`api/tests/unit_tests/services/test_web_workflow_admission.py` ›
`test_paused_run_can_resume_without_recreating_history` exits the worker before resume.
Gap: with Account Passport enabled, hold that exit until after resume admission.
In a controlled SQLite interleaving the old worker marks the run failed and Guest
migration succeeds. Verify the run remains active and still blocks migration.
`api/tests/unit_tests/core/workflow/test_workflow_entry.py` ›
`test_if_else_human_input_pause_resume_answer_chunks_survive_resume`.
Gap: skip restoring the output filter. The graph still succeeds and
returns the full answer, while neither node streams text. The test
catches that failure. Duplicating both nodes' chunks or replacing
their text still passes. Reject both mutations and check the selected
branch emits each part exactly once.
`api/tests/unit_tests/core/workflow/nodes/human_input/test_entities.py` ›
`test_form_events_keep_titles_for_interleaved_executions_of_one_node`,
`test_timeout_rejects_missing_or_unrelated_form`.
`api/tests/unit_tests/core/app/apps/test_workflow_app_runner.py` ›
`test_nested_answers_stream_once_per_container_item` checks the queued text.
Gap: pass those events through the advanced chat pipeline and verify both the replayed
reply and saved answer still contain the two child replies and the root reply in order.
`api/tests/unit_tests/core/workflow/nodes/agent_v2/test_agent_node.py` ›
`test_agent_node_run_streams_agent_message_delta_as_text_chunks`,
`test_agent_node_default_value_plain_run_keeps_agent_message_delta_out_of_text_stream`.
Gap: route text through an Answer with a literal prefix and suffix. Emit progress
before a tool call and a final answer after it. Compare the reply stream and the
Answer result with the intended treatment of progress in each.
`api/tests/unit_tests/core/workflow/nodes/agent/test_message_transformer.py` ›
`test_transform_closes_only_the_custom_variable_streams_it_opened`,
`api/tests/e2e_tests/contracts/core/workflow/graph_engine/test_agent_variable_stream_in_loop.py` ›
`test_non_streamed_custom_output_reaches_the_streamed_answer`,
`test_non_streamed_custom_output_reaches_each_container_reply`.
Gap: use the same selector for a delta and an assignment, in both orders. Define
whether the mix is legal and compare the streamed answer with the node result.
`api/tests/unit_tests/core/app/apps/workflow/test_app_generator.py` and
`api/tests/unit_tests/core/app/apps/advanced_chat/test_app_generator.py` ›
`test_resume_recreates_trace_scope_when_missing`, `test_resume_preserves_existing_trace_scope`.
`api/tests/unit_tests/core/app/apps/test_execution_coordinator.py` ›
`test_watchdog_aborts_and_notifies_response_pipeline`,
`test_pausing_started_attempt_cancels_watchdog`.
`api/tests/unit_tests/core/app/apps/test_message_based_app_queue_manager.py` ›
`test_workflow_terminal_event_cancels_watchdog_and_finishes_listener`,
`test_workflow_start_and_response_detach_keep_execution_running`.
Gap: invoke a scheduled timeout callback twice after detachment, pause and completion.
Only a still-running attempt should send an abort, once.
Gap: replay `api/tests/fixtures/workflow/test_streaming_conversation_variables_v1_overwrite.yml`.
Check every chunk for the updated selector and compare the joined text with the final answer.
Gap: stream text in one loop iteration, then skip its producer in the next. Verify
the counter advances and the old text is never replayed.
`api/tests/unit_tests/core/repositories/test_human_input_repository.py` ›
`test_mark_timeout_updates_fields`,
`api/tests/unit_tests/tasks/test_human_input_timeout_tasks.py` ›
`test_check_and_handle_human_input_timeouts_marks_and_routes`.
Gap: persist one V1 pause with a submitted form and a globally expired form. Swap ids,
page one or two at a time and deliver resume immediately or after the sweep. In a
controlled SQLite replay, immediate delivery with the submitted id first reached
`running` and the graph entry point. The other cases stopped before execution.
Gap: route both branches to the same pause, reverse the edge order and verify that each
choice produces the downstream answer exactly once after resume.

### DIFY-DATA-21 — Establish the subscription boundary before starting a producer

**Rule.** When a consumer needs every event from startup, the dispatcher MUST establish a
delivery boundary before the producer can publish. For a retained stream, capture the last id
before dispatch and read strictly after it. Check that both retention time and entry count
cover the expected lag. If the cursor falls behind trimming, recover from an authoritative
source or report the gap. For live-only delivery, wait for acknowledgement
of the target subscription with a deadline and close the connection on failure.
For sharded subscriptions, verify the client passed by the factory can route both
acknowledgements and subsequent reads to the node for the topic.
Check every way to start the producer, including fallback timers. If dispatch must proceed
without a subscriber, provide replay for required events or document best-effort delivery.
An initial ping proves only that the response has started. When reconnecting to a running
producer, the snapshot and live subscription MUST cover a continuous range. Capture a
cursor before reading the snapshot and reconcile overlap, or resume from a position
recorded consistently with the snapshot. Apply the same delivery guarantee to local
buffers. Define which events may be dropped and how the consumer detects and
recovers a gap in required events.
Once the caller is waiting, signal startup failures through the channel it observes,
even if no run record was created (DIFY-DATA-03). Include early returns when an
input to a queued task disappears between admission and the worker's first lookup.
When start and close can race, protect the closed flag and listener handle together.
Mark the subscription closed and detach the listener under the lock. Release the lock
before waking the listener or waiting for it to exit. A blocked receive MUST distinguish
closure from an idle timeout and consume any internal wake-up marker before returning.
On shared streams, close only if the local subscription is closing. A control write MUST
preserve the retention policy, even when the stream is empty or has expired.
Signal end of delivery after the last public event, including paths without a workflow
run. A lost acknowledgement of the final publish is an unknown outcome. Reconcile it
before emitting a competing terminal event (DIFY-DATA-13).

**Why.** A fast producer can finish before the listener's first read. The caller then misses
the first result or waits forever for a completion event that has already passed.
A listener cannot finish cleanup if the thread waiting for it holds the lock it needs.
A reader that checks for closure only before blocking can forward a marker as an event.

**Evidence.**

- `2f4c740d464` feat: support redis xstream (#32586) combined `XADD MAXLEN` with expiry
  after the last publish. A burst can trim the first event while the key is still live.
- `1789988be79` fix(api): fix concurrency issues in StreamsBroadcastChannel (#34061) —
  one closer takes the listener handle and joins it outside the lock used on listener exit.
- `7852c273e4b` refactor: improve stream close 2 (#37106) — a shared marker wakes
  listeners. Each checks its own closed flag. Unlike a data publish, the marker's
  `XADD` can recreate an expired stream without a TTL or length limit.
- `9d8dacd0c87` fix(api): prevent dropped workflow_started events in Redis Streams (#40964) —
  a prepared subscription freezes the cursor before the listener thread starts.
  `api/services/app_generate_service.py` keeps a fallback timer for Pub/Sub. It can start
  work after the initial ping but before the generator enters the subscription.
- `a1fc2801027` feat: Human Input Node (#32060) — buffered live events during
  snapshot replay. When full, the queue evicts its oldest item and logs a warning
  even if the broker delivered every event.
- `4b89972f552` fix(redis): reject subscription close signals when receiving (#42799) —
  the reader checks the dequeued item and the snapshot buffer treats closure as completion.
- `704ee40caa0` fix(api): excessive high CPU usage caused by RedisClientWrapper (#32212)
  — wrapping the cluster client hid its type, so sharded reads omitted `target_node`.
  The factory now passes the underlying client.
- `d91051a789d` fix(redis): wait for broadcast subscription acknowledgements (#47168) —
  writing the subscribe command to the socket did not mean the broker was ready. Startup now
  consumes the matching acknowledgement before handing reads to the listener.
- `b33e8f0ddb1` fix: improve error handling for workflow execution (#37919) added
  start and failure events for generator setup errors. Earlier returns in
  `api/tasks/app_generate/workflow_execute_task.py` still publish neither event when
  the workflow or app is missing.
- `1ac9aa0d3c9` fix(api): complete chatflow streams after direct replies (#45552) —
  a private marker follows any trailing audio events. If the final append succeeds
  but its reply is lost, the publisher can still append a failure after completion.

**Test case.** `api/tests/unit_tests/libs/broadcast_channel/redis/test_streams_channel.py` ›
`test_prepared_subscription_includes_messages_published_before_entry_in_order`,
`test_control_event_unblocks_listener_for_prompt_close`,
`test_control_event_not_sent_when_listener_not_started`,
`test_listener_ignores_close_signal_from_another_subscription`, `test_publish_calls_xadd_and_expire`.
Gap: repeatedly open and close on an absent, expired and live stream. Check listener exit,
remaining TTL and length. Closing alone must not create a permanent key or extend retention.
`api/tests/unit_tests/libs/broadcast_channel/redis/test_pubsub_channel.py` ›
`test_context_entry_waits_for_target_subscription_ack_before_listener_and_immediate_publish`,
`test_subscription_ack_timeout_closes_pubsub_without_starting_listener`,
`test_get_subscription_ack_uses_target_node_for_cluster_client`,
`test_get_message_uses_target_node_for_cluster_client`,
`test_receive_does_not_leak_close_signal`,
`api/tests/unit_tests/services/test_workflow_event_snapshot_service.py` ›
`test_start_buffering_should_treat_closed_subscription_as_done`,
`test_start_buffering_should_drop_old_event_when_queue_is_full`,
`test_stream_continues_with_live_events_when_all_forms_submitted` preloads the live event.
Gap: after reading a running node's snapshot, publish `node_finished` between the initial
ping and subscription entry, then complete the workflow. The current Redis Streams path
can omit the node completion. Assert one completion both here and when the snapshot
already includes it.
Gap: pause the snapshot consumer after `workflow_started`. Buffer `node_finished`,
text chunks and `workflow_finished`. At 2,048 events both completions arrive.
At 2,049 the consumer sees only workflow completion with no signal of the loss.
`api/tests/unit_tests/core/app/apps/workflow/test_app_generator.py` ›
`test_worker_publishes_a_preparation_failure_to_the_waiting_caller`.
`api/tests/unit_tests/tasks/app_generate/test_workflow_execute_task.py` ›
`test_app_runner_streaming_failure_publishes_started_then_failed_workflow_finished`.
Gap: remove the app or workflow after enqueue. Check that a subscribed caller receives
a terminal response instead of just a ping followed by idle timeout.
`api/tests/unit_tests/core/app/apps/test_streaming_utils.py` ›
`test_stream_topic_events_hides_completion_signal_and_delivers_prior_public_events`.
Gap: inject a timeout immediately before and after appending the marker or the workflow
terminal event. Check the retained log as well as delivery. A subscriber that stops
at the first terminal can hide a second, conflicting result.
`api/tests/unit_tests/services/test_app_generate_service.py` ›
`test_pubsub_fallback_starts_task_if_hook_is_never_invoked` checks dispatch count.
Gap: fire the timer between the ping and subscription entry, then let the hook run.
Compare the events received on regular and sharded Pub/Sub with the hook-first case.
Both orders can dispatch once while only the latter delivers `workflow_started`.
Gap: prepare a stream subscription, publish past the trimming threshold, confirm
that entries were dropped while the key is live, and check recovery on the first read.
