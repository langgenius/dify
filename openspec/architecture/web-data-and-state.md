# Web data and state

Scope: server state and view state in `web/` — how the application calls the API, caches and
refreshes what it read, reports failures, and keeps local state consistent with the server.

Read with `web/AGENTS.md`, `web/service/console/README.md` (policy ownership, cache updates after
writes) and `web/docs/toasts.md` (who presents an error). Those documents own the mechanisms; the
rules below are what a reviewer checks, with the fixes that show why.

## Rules

### DIFY-WEB-01 — Call the backend through the generated contract client only

**Rule.** New and migrated backend calls MUST use the owning generated client and its query
options (`consoleQuery`/`consoleClient`, `webAppQuery`/`webAppClient`,
`marketplaceQuery`/`marketplaceClient`). Handwritten REST helpers, DTO mirrors, thin forwarding
hooks, type casts on responses and edits to generated files are not allowed. When a required input
is missing, pass `skipToken` as the entire input. Keep its key distinct from a valid
no-input query, even after hashing. Keep the same `skipToken` instance across the
caller, contract adapter and observer. Disable manual refresh until the input exists.
A skipped query can enter an error state on refetch without ever issuing a request.
If an error authorises a follow-up write, require the operation's validated error,
including the matching HTTP status and body. A familiar code alone is insufficient.
Declare the fields needed after validation. Test through the generated client boundary
because parsing can remove undocumented fields (DIFY-EXT-03). For saved results, check
nested fields after the history endpoint serialises them and the client parses them.
A live event can carry fields that disappear on reload.

Pass transport requirements through the generated client's context. Verify their effect
at the browser boundary. When given a `Request`, preserve its method, content type and
body. For a permitted retry (DIFY-EXT-09), each attempt needs its own readable body.
Check both sends in a browser that enforces single consumption.
After normalizing a query, inspect the URL of the request
actually sent, including the order and multiplicity of repeated fields. Check the final
POST for `keepalive` and let a streaming consumer receive the response before the producer finishes. Mutations go
through `mutationOptions()` so they carry the generated mutation key. For effects that must
survive the initiating component, register the handler on the mutation and test completion
after unmount. Keep UI updates specific to that component scoped to its lifetime (DIFY-WEB-14).
A specialised transport
outside the generated clients requires a narrowly scoped lint exception explaining why.
Apply field encoding at the operation boundary. When successive requests use the same input
in different formats, verify the actual payload of each call. Build preview and save
payloads from the fields of the active mode. Check both requests after switching modes,
including a draft that still contains fields from the previous mode. Constructing a
request MUST leave the original draft intact, including nested values.
For JSON saves, project uploaded files to their persisted metadata. A binary nested
anywhere in the payload can switch the entire request to multipart. Preserve ordinary
JSON data that happens to use the same property names.
Distinguish the context needed by a shared editor from the scope of its write.
Carry the target through every entry path. Select the operation by resource type
and send only its declared fields.
For partial updates, distinguish the read representation from the write value. If a file
is displayed by URL and saved by ID, omit an unchanged field. Use the operation’s explicit
clear value for removal. On read, select the image source by kind. An external link
can supply its own URL. A missing URL for an upload calls for a fallback that never
renders the file ID as text or sends it as an image request.
Classify a refresh by its effect. Rotating a value requires a mutation,
a write method and write permission on the same resource. A status
poll can share an endpoint with a write. Verify that
polling leaves data saved by a concurrent callback intact on the next read.

**Why.** A hand-written wrapper compiles against a shape someone typed once; when the API changes
it keeps compiling and fails at runtime. A hand-written `useMutation` is invisible to the cache
refresh that every write gets, so the screen keeps the old data.

**Evidence.**

- `web/AGENTS.md` › Package Contracts; `web/service/console/README.md` › Freshness ("forwarding
  hooks and handwritten API DTOs create a second owner").
- `2b838077e0c` fix: when first setup after auto login error (#30523) — setup succeeded
  but the following login failed. Only the login request needed the encoded password.
- `57ffecd0e5d` fix: remove unnecessary credentials of custom tool (#2621) — cleaned a
  copy when authentication was disabled. Preview still sent the original object until
  `a769edbc89d` Fix/custom tool any of (#2625). `05ce7b9d5e1` fix: deep copy
  customColletion (#2673) stopped save from deleting keys on a nested credentials
  object still shared with the editor.
- `4b415e7d6b8` fix: refresh mcp server code by app id (#39828) moved rotation
  from a GET by server ID to a POST by app ID. The first version still
  checked the layout permission. The route now checks `APP_EDIT`.
- `f360a7bf94f` fix: allow OAuth trigger builder verification without credentials
  (#39199) — omitted `credentials` on a builder poll. An empty object would overwrite
  the OAuth result before verification. The saved subscription still requires the field.
- `1bc279e7d44` fix: handle Xinference model credential context (#38348) — model
  saves require a model and type. `50589420b1a` fix(web): preserve model context when
  adding load-balancing credentials (#42910) — passed those fields through both
  entry paths. The predefined model flow uses the same editor but saves a provider
  credential.
- `6eb2f1ccf7c` fix(web): prevent 415 when saving file input defaults (#45042) —
  stripped a local binary from single and multiple file defaults on a copy, leaving
  the uploader and unrelated JSON defaults intact.
- `8b931b085c4` fix: app logo (#4483) — toggling branding stopped writing a display
  URL back as a file ID. Restoring the default sent an empty string.
- `7a7dc6011a4` fix(agent-v2): use icon_url for image avatars in the configure preview
  (#42977) — read the agent response from the shared query and distinguished uploaded
  files from external links in both the sidebar and preview.
- `b1b2c9636f8` fix(web): preserve HTTP method in ORPC fetchCompat mode (#30971) —
  stopped the default GET and JSON options from overriding a supplied request.
- `e3c21165010` fix: remove enable for get (#35245) — the trial client sent repeated
  dataset IDs. `c4bfea60965` fix(web): adapt workflow agent logs (#39488) — rebuilt the
  request after normalization. Passing the corrected URL alongside the original request
  still sent indexed keys.
- `201f46f19af` chore(web): guard handwritten requests with native lint rules (#44436) — blocked
  direct HTTP globals, properties and client imports in production source.
- `e0bbae0a54e` refactor(web): retire thin service wrappers and connect callers directly (#47574);
  `a8c51cd13d0` refactor(web): let contract types flow through web/service instead of casts
  (#47120); `96a8b647cf0` refactor(web): retire legacy base/fetch service dependencies in share
  and device-flow (#47540).
- `51a028ca684` refactor(web): gate missing query params with skipToken instead of placeholder
  inputs (#47133); `5e2ae463e2c` fix(web): patch oRPC so skipToken inputs use TanStack's skipToken
  queryFn (#47141).
- `519ef8b8c2d` fix(web): share query-core in vinext development (#43269) — excluded
  Query Core from dependency prebundling alongside React Query. Separate module
  instances can create distinct symbols for the same skip instruction.
- `f37c8c8a8c1` refactor(web): resolve knowledge request errors by code (#47335) — the
  pipeline creates a draft only for a defined missing-draft error.
  `03fe4879a43` fix(knowledge-fs): preserve model settings failure details (#44971) —
  documented `details` so guidance survives parsing even when the legacy `failure` field
  is stripped.
- `90b8dacd12e` fix(messages): stop dropping doc_metadata and friends from GET /messages
  citations (#41861) — declared citation metadata on the history response model and
  regenerated the three clients. The stored citation already had the video offsets.
- `81a681031d6` refactor(web): migrate draft keepalive sync to consoleClient (#47517)
  moved three page-close saves onto the same operations used for ordinary drafts.
- `b498c4e9594` refactor(web): run new-rag mutations through contract mutation options (#47130);
  `90593c359f5` refactor(web): run component mutations through mutation options (#47129).

**Test case.** `web/service/console/__tests__/skip-token.spec.ts`;
`web/service/console/__tests__/mutation-coverage.spec.ts`; lint rule
`dify/no-query-data-type-parameters` (`packages/tooling/lint/react.ts`), `pnpm -C web type-check`.
`web/service/console/client.spec.ts` › "should serialize trial app dataset ids as repeated
query params" inspects `fetch`. The same file checks the keepalive flag at the shared transport,
and `web/service/share.spec.ts` checks the original audio response and request body.
`web/app/components/app/configuration/config-var/config-modal/__tests__/utils.spec.ts` ›
"should remove upload binaries from %s defaults without changing the uploader file",
"should preserve JSON default data: %s".
Gap: send those defaults through `consoleClient.apps.byAppId.workflows.draft.post`.
Inspect the content type and parsed body at fetch. An unprocessed local file switches
the draft to multipart. A JSON field named `originalFile` must round-trip unchanged.
`web/service/fetch.spec.ts` › "should replay a caller-owned JSON request after refreshing
an expired token". Gap: repeat with a native browser `Request`. Removing the clone still
allows the first send but prevents a second POST or PATCH after refresh.
`web/app/components/custom/custom-web-app-brand/__tests__/index.spec.tsx` › "removes
branding from both previews and restores it when switched back on", "cancels an upload,
accepts the same file again, then applies and restores the logo".
`web/features/agent-v2/agent-editor/preview/__tests__/preview-avatar.spec.tsx` ›
"shows a fallback without exposing the file ID when its signed URL is unavailable",
"renders an external image from the raw icon when icon_url is null",
"updates the avatar and name when the shared Agent query changes".
`api/tests/unit_tests/services/workspace/test_service.py` ›
`test_config_patch_preserves_omitted_fields_and_honors_false_and_empty`.
`web/app/components/app/access-point/__tests__/mcp-card.spec.tsx` › "rotates once, leaves
the card in charge after Escape, and uses the returned URL".
`api/tests/unit_tests/controllers/console/app/test_mcp_server.py` › `test_routes_stay_app_scoped`,
`test_rbac_checks_keep_app_scope`. `api/tests/unit_tests/repositories/app/test_mcp_server_repository.py`
› `test_service_mutations_preserve_server_ownership`.
`web/service/__tests__/trigger-queries.spec.ts` › "should omit credentials while polling
OAuth authorization", `api/tests/unit_tests/controllers/console/workspace/test_trigger_providers.py`
› `test_subscription_verify_payload_requires_credentials`.
Gap: seed an authorised builder and poll twice. Compare omission on both calls with
`credentials: {}` on the first. Only the latter clears the stored value and fails both checks.
`web/app/components/app/app-publisher/__tests__/index.spec.tsx` › "still opens the marketplace
redirect when the editor unmounts before publishing finishes", "still reports a marketplace
failure when the editor unmounts before publishing finishes".
`web/app/components/rag-pipeline/hooks/__tests__/use-pipeline-init.spec.tsx` › "creates the
knowledge base template draft when the pipeline has no draft yet", "reports a missing-draft
code the contract does not document for that status".
`web/features/new-rag/settings/__tests__/save-error.spec.ts` › "preserves HTTP %s %s failure
guidance through the generated contract".
`api/tests/unit_tests/fields/test_message_fields.py` ›
`test_message_list_item_propagates_doc_metadata_through_retriever_resources`.
Gap: pass that response through the generated Service, Explore and Web App decoders.
Check the nested offsets on all three and the separate top-level metadata only where exposed.
Gap: try the same error with only `failure`. The raw response gives compilation guidance,
while the defined error falls back to the generic save failure.
Gap: use a browser to check the final draft request and a still-open audio stream.
Check the skipped observer's state after a manual refresh attempt alongside client calls.
Gap: mount a skipped query with the development bundler active. Assert that the observer
is disabled and the client remains idle. A second copy of the symbol can reach the client
as ordinary input even with identical package versions.
The `handwrittenApiScope` overrides in `packages/tooling/lint/restrictions.ts` apply
`no-restricted-globals`, `no-restricted-properties` and `no-restricted-imports`.
`web/app/(auth)/install/installForm.spec.tsx` › "should submit and redirect to the console
root on successful login".
`web/app/components/tools/edit-custom-collection-modal/__tests__/index.spec.tsx` ›
"should strip credential fields when auth_type is none on save". The preview case in
`web/app/components/tools/edit-custom-collection-modal/__tests__/test-api.spec.tsx` is
"should strip extra credential fields when auth_type is none".
Gap: assert the input credentials after Save as well. A shallow copy can produce
exactly the expected request while deleting values from the draft.
Gap: seed the same draft with a leftover `api_key_query_param`. The preview still includes
that parameter name. The normal mode switch creates a fresh object, so also test that path.
`web/app/components/header/account-setting/model-provider-page/model-modal/__tests__/index.spec.tsx`
› "does not save a model credential without model context".
`web/app/components/header/account-setting/model-provider-page/provider-added-card/__tests__/load-balancing-credential-save.spec.tsx`
› "submits $configurationMethod credentials (existing credentials: $hasExistingCredential)".
Gap: compare each POST with the server parser. The provider request still sends `model`
and `model_type`, which `ParserCredentialCreate` drops. The model request requires
both. Opening it from the menu also adds `__model_name` and `__model_type` inside
`credentials` where the direct path omits them.

### DIFY-WEB-02 — One user action is one request

**Rule.** Selecting the already active resource MUST NOT issue a switch request. When a change
is needed, an action the user sees as one decision MUST be sent as one request that the server
applies to every affected record or to none. The browser MUST NOT run a sequence of mutations
with a cache refresh between them. When the action is larger than one request may carry, it is
split into parts that are each atomic, and steps that must not be combined never share a request.
Guard repeat activation for the target from the first prerequisite read through the
last effect. Sharing a pending read still lets each caller act on its result.
When success starts a redirect, keep the action unavailable while the page
is still interactive. If navigation fails, offer recovery without repeating
a completed write.
Independent rows can
still accept their own actions. If two controls replace the same settings object,
serialize their saves across panel remounts. Build the next request from the last
accepted settings, including fields edited by the other control.
A queue that orders requests cannot correct a body built before the
previous write settled. Queue the edits and apply them to the latest
settings when sending, or hold further edits until the result is known.
For a reversible switch, distinguish the latest intent from the confirmed
state. Hold dependent actions through pending writes, including on remount.
When separate requests are necessary, keep the outcome of each part.
For a shared input, check which targets can accept it. Emitting an event
does not establish that any listener started work. If none accept, retain
the draft. If only some accept, identify the skipped targets and preserve
the input for them, or wait until the whole group can start.
The first rejection leaves other requests in flight. A retry MUST exclude
both pending and confirmed parts. Track the input revision for each confirmed
write. Cleanup can fail after a save, and the next attempt can carry new edits.
Reconcile uncertain outcomes before resending.
Before offering a retry, check which proof that step still accepts. If issuance
consumed its prerequisite, repeat the prerequisite or use a supported renewal
(DIFY-SEC-05).
If a write returns a task ID and its status check fails, retry the read. Closing
and reopening the dialog resets its UI, but cannot establish that the job failed.
Check the outstanding task for the same workspace, resource and target.
For a multi-stage operation, read the outcome in the response. Even an HTTP
201 can refer to a pending import with no new resource to open.
When a write requires confirmation, carry the pending operation ID and callbacks
from that attempt. A target ID can already exist. Defer creation events and
navigation until the server confirms creation, including completion with warnings.
If an effect starts a write, identify the user action that owns it. A change
of language or rendering callback MUST NOT resubmit pending work. Retire
callbacks from a cancelled or replaced attempt before accepting its result.
An upload retry MUST become pending before the first progress event.
Hold submissions that depend on that file until the current attempt
succeeds or the user removes it. Check keyboard submission as well as the
button, including after all bytes have been sent (DIFY-WEB-12). Identify
callbacks by file and attempt.
Keep optional analytics off the action's critical path. The action and its navigation MUST
run once even when tracking is absent, throws synchronously or never calls back.
If delivery gets a bounded wait before navigation, cover the first call too. A
later timeout cannot recover from an exception before the timer is installed.

**Why.** With N requests, a failure half way leaves some records changed and others not, the list
has already changed under the remaining steps, and the action cannot be retried safely.
Reselecting the same resource can needlessly reset the page and discard unsaved work.

**Evidence.**

- `aeb882288dd` fix(knowledge-fs): close the MCP scope bypass and address review findings — "A
  keep-one merge is one request …, applied to every finding or none, instead of a sequence of
  requests with a cache refresh after each."
- `0d791839e61` perf：repeated select workspace (#710) — compared workspace IDs before
  switching so choosing the active workspace skips the write and reload.
- `271dbaf8195` refactor(web): leave platform refreshes to the invalidation fallback
  (#47344) — disabled both plugin permission controls during a save. The guard belongs
  to one mounted panel while the write can outlive it.
- `42bde2e983e` feat(tracing): configure Agent tracing and link workflow runs
  to traces (#44186) — serialized policy writes by resource. Each panel
  built the complete payload before its turn in the queue.
  `db5121828e7` fix(agent-v2): refine access card interactions (#41254)
  serialized site toggles by agent and blocked launch while saving.
  The pending indicator belongs to one mount.
- `4b0d3c3688a` fix: add annotation ctrl button for annotation add (#17873) — conditioned
  creation on quota and the absence of an existing annotation. Neither check covers the
  interval before the first creation returns.
- `d5361b8d096` feat: multiple model configuration (#2196) sent one
  question to the comparison panels. Each model independently declines
  a second request while answering the first.
- `15384aca65d` fix(web): show image upload progress in knowledge retrieval
  (#45579) kept failed files in the pending set and retried them individually.
  Run and its shortcut check the same set.
- `8581a681746` refactor(web): drop headless-ui, migrate overlay to dify-ui
  (#35963) added response checks and made the upload effect depend on a
  callback that also formats errors. Switching languages can start the
  same upload twice before the first response arrives.
- `c3221f578a4` fix(web): keep error feedback at business boundaries (#45151)
  — kept Apply available when deleting the Agent build draft failed after saving
  the configuration. `27c2f058feb` fix(web): publish workflow before creating tool
  (#41528) — propagated publication failure to the tool form, but retrying after a
  later creation failure publishes again.
- `96f7e3fee55` feat(web): add End User Auth flows (SNP-910) (#47264) shared the
  change-email form and retained the verified token after a failed save.
  The Console adapter still combines reset and logout.
- `09ec59c7b80` fix(web): align dialog lifecycles across accounts, knowledge, apps, skills, and
  workflows (#46487) — kept the accepted plugin task ID for a status retry inside
  one dialog. Opening the dialog again clears that ID.
- `d08f554ff4c` fix(app): align package import and export feedback (#42732)
  — the canvas keeps draft sync and download pending together but checks
  environment variables before entering that guard. `b5caf0b22b1` fix(web):
  align app and agent export feedback (#44251) moved the check to a shared query.
- `19f2a74ba86` fix: check dsl version when create app from explore template
  (#18872) — kept the import ID across version confirmation before redirecting.
- `2489f062949` chore(web): improve Billing settings accessibility (#44487)
  tested a second click during checkout but expected the button to become
  available immediately after assigning the destination. #47068 kept it
  disabled after success and checked a second click before the page leaves.
- `dfd3f507fbb` fix: ad block disabled tracking would block ga then can not pay (#1741) —
  checkout followed the returned URL directly and upgrade stopped waiting for a tracking
  callback. Checking for the presence of `window.gtag` alone had left both flows vulnerable
  to a blocked callback.
- `092f6275291` fix(auth): preserve OAuth registration on WebApp sign-in (#48069)
  carried registration status through sign-in. `93da1ef2dbe` feat: track End User Auth
  adoption (#48056) bounded the wait for Amplitude after the Google Analytics call.
- `web/docs/toasts.md` › Errors ("For multi-request actions, let the business flow choose one
  message for the overall result") — the fallback when one request is not possible.

**Test case.** `web/features/new-rag/tidy/__tests__/review.spec.ts` › "sends a merge as one
request so it applies to every finding or none", "starts another request once one is full".
`web/app/components/main-nav/components/__tests__/workspace-card.spec.tsx` › "closes the
popover without switching when the current workspace is selected".
`web/app/components/app/configuration/debug/debug-with-multiple-model/__tests__/index.spec.tsx`
› “sends one question to both configured models and keeps their streamed answers and
conversations separate”. Gap: in the parent Debug panel send a second question
while both models are busy, then repeat with just one busy. Both cases clear
the input. Zero and one requests start respectively. In the latter case, a
third question after both settle uses parents from different rounds.
`web/app/components/datasets/extra-info/api-access/__tests__/index.spec.tsx` ›
“enables the dataset API and refreshes dataset state”.
Gap: keep the request pending and activate the switch again. Both
requests currently enable the API and both trigger refreshes. Without
edit permission neither activation reaches the service.
`web/app/components/workflow-app/hooks/__tests__/use-DSL.spec.ts` › "keeps export
pending through draft synchronization and download and ignores repeated attempts".
Gap: in `web/app/components/workflow/update-dsl-modal.tsx`, click Backup twice
while the environment read is pending, then return an empty list. With the draft
sync stubbed, one check and one export request still produce two sync calls and
two downloads. Repeating during sync produces one download.
`web/app/components/apps/__tests__/index.spec.tsx` › "waits for version confirmation
before importing and tracking preview creation".
`api/tests/unit_tests/services/test_app_dsl_service.py` ›
`test_confirmed_import_reports_creation_only_for_new_apps`.
Gap: in `web/features/app-creation/dsl-dialog/__tests__/index.spec.tsx`, close and
reopen via props before the pending response arrives. Its old confirmation
currently appears and submits the previous import ID if accepted. Closing
via props after the response discards it. Ordinary dismissal is blocked in flight.
`web/app/components/billing/pricing/__tests__/checkout.browser.spec.tsx` › "takes paid
subscribers directly to Team checkout for %s billing".
`web/app/components/billing/plan/__tests__/index.spec.tsx` ›
"starts yearly education checkout for a verified Sandbox owner and stays busy while redirecting".
Gap: prevent navigation after a successful response. Check how the user
can resume with the same destination without starting another checkout.
`web/app/components/plugins/install-plugin/install-from-local-package/__tests__/index.spec.tsx`
› “uploads the file, prevents duplicate installs while pending, and shows the completed package”.
`web/app/components/app/access-config/__tests__/index.spec.tsx` and
`web/app/components/datasets/access-config/__tests__/index.spec.tsx` ›
“batch removes members by their policy bindings”.
`web/app/components/workflow/nodes/_base/components/__tests__/switch-plugin-version.browser.spec.tsx`
› "retries the status of the accepted upgrade inside the same dialog".
`web/features/agent-v2/agent-editor/__tests__/workflow-panel.spec.tsx` › "keeps
the build draft available for retry when applying it cannot clear the server draft".
`web/app/components/integrations/__tests__/page.spec.tsx` ›
"waits for a pending permission save, so the next change keeps the one before it".
Gap: with RBAC off, set install to nobody, dismiss both dialogs during the save and
reopen Integrations. Setting debug to admins now sends install as everyone. Check
both request bodies and read back the pair after the writes finish in order.
`web/features/agent-v2/agent-detail/monitoring/__tests__/tracing-configuration.spec.tsx`
› "rolls back only the failed change after another setting has saved".
Gap: enable content capture, remount the panel before the save resolves,
then disable Agent capture. Let both writes succeed in order. The second
request turns both settings off. Without the remount, content stays on.
`web/features/agent-v2/agent-detail/access/components/__tests__/access-surface-cards.spec.tsx`
› "should serialize Web App toggles and cache each confirmed response".
Gap: remount under the same client during the first toggle. Open currently
becomes a link again and the two clicks send off then off instead of off then on.
Gap: count saves after the second Apply. An unchanged draft repeats the first
write. Change the draft before retrying and check the new configuration is saved.
Gap: count publications in `web/app/components/app/app-publisher/__tests__/index.spec.tsx`
› "keeps the tool form for retry when %s fails". Failing only tool creation still
calls publish twice. `api/tests/unit_tests/services/test_workflow_service.py` ›
`test_publish_workflow_numbers_versions_from_one` assigns two version numbers
for two publications of the same draft.
`web/app/components/end-user/account/__tests__/email-change.browser.spec.tsx` ›
"reuses the verified token when saving the new email fails and is retried".
`web/app/account/account-page/__tests__/email-change-modal.spec.tsx` ›
"submits the labeled verification fields with Enter through both email phases".
Gap: wait for Resend on the new address. The request carries the pending new
challenge. The service requires the verified old challenge, already revoked on
first send. Compare a refused write with a failed Console logout after a
successful write. Both retries submit the same reset again. Only the latter
has already consumed its proof.
Gap: after a status read fails, dismiss and reopen for the same version. Confirming
now sends an identical second upgrade without checking the first task. Selecting a
different version must never reuse that task.
Gap: hold one policy's removal open and reject the other. Retrying now
sends both requests again. Also finish the first removal and let the
list refresh before rejecting the other. Only the failed part is retried
in that order.
`web/features/new-rag/retrieval/__tests__/image-upload.browser.spec.tsx`
› "keeps successful images while offering retry for only the failed upload".
Repeat with both files at 100% before either response. Check that the shortcut
waits through failure and retry, then sends both accepted IDs exactly once.
`web/app/components/app/configuration/debug/__tests__/index.spec.tsx`
› "waits for a local image upload and sends its server id".
Gap: fail the upload, retry and immediately run. The request currently
omits the image. Retry twice and finish the second attempt first.
A late success changes the submitted ID. A late error removes the
image from the request. As a control, remove the image explicitly
before completing the retry and check that it stays absent.
Gap: hold the upload open, rerender and switch languages without changing
the file. Assert one upload and no installation. With two requests, the first
can fail after the second succeeds and replace the ready state with an error.
Gap: in `web/app/components/app/log/__tests__/list.spec.tsx` defer adding an annotation.
A second click on the same answer currently sends a second create. Also add to another
answer before the first completes and verify both distinct updates survive.
Gap: render `web/app/components/billing/upgrade-btn/index.tsx` with a tracking location and a
`gtag` stub that accepts the event without calling back. Assert one upgrade action before
any callback and no second action if a callback arrives later.
`web/app/(auth)/signin/__tests__/oauth-registration-handoff.browser.spec.tsx` ›
"continues the handoff when the registration acknowledgement is still pending".
Gap: repeat with a ready SDK and make `window.gtag` throw. The form currently
leaves `oauth_new_user` in the URL and never redirects. Without `gtag`, the
same sign-in removes the marker and redirects once.
`web/app/components/app/create-app-modal/__tests__/index.browser.spec.tsx` › "waits for
analytics completion before navigating without submitting twice".
Gap: leave either tracking or flushing pending after successful creation. Both currently
keep the dialog busy until the promise settles. Verify one navigation after a bounded wait.

`web/app/components/datasets/create-from-pipeline/list/template-card/__tests__/index.spec.tsx`
› "creates a dataset from the %s entry and checks dependencies before navigating".
Gap: double-click while the template read is pending. One GET currently leads to
two POSTs and one navigation. Count created datasets independently. From both
the card and details, return the pending response from DIFY-TEST-02. Both
announce success and navigate to `/datasets/null/pipeline` before confirmation.

### DIFY-WEB-03 — Never offer a whole-group action computed from part of a paginated list

**Rule.** A group, a total, or any action on "all of them" MUST be built from every member. Load
all pages needed before grouping (up to a stated cap), then page the result in the browser. When
the cap is reached, the list says it is incomplete and whole-group actions are withheld;
per-item actions remain.
For an explicit selection, keep all selected IDs separate from the fields visible on the
current page. An unloaded field is unknown. For a bulk download, verify eligibility
across the entire selection or let the server resolve the IDs. Switching pages
without changing the selection must leave the requested members unchanged.
Send a partial write only if the operation
can express the user's intent for every target. A merge can add a field yet be unable to
remove it or edit it only where it already exists. In document metadata, an empty patch
preserves the value, an explicit null clears it but keeps the binding, and omission from a
full replacement removes the binding. Load the missing data, use a server operation that
makes the distinction or withhold the unsupported action.
Where a bulk edit can also apply to matching items, use the same eligibility and scoped
identity for the offered count and the write. Send the chosen scope explicitly. Apply the
server's returned changes only to the affected IDs.
Define Select all and Clear all over the editable set. On a replacement write, preserve
saved members outside that scope. A filtered catalog can hide a grant without revoking it.
A missing display field alone cannot establish that a saved ID is obsolete.
Resolve its membership before replacing the list, or withhold the replacement.
Validate fields on the edited items and enforce uniqueness against every retained
member. Recheck the full set when publishing it, including hidden dependencies.
Duplicating a selection creates a new grant. Recheck eligibility and identify
any retained scope the picker cannot show before the user confirms.
Compute the parent check mark from membership in that editable set.
The total selected count can match its size even when the sets are disjoint.
Enforce the same boundary when a parent selects or clears its descendants. Check the
submitted IDs even when a rerender restores the check marks on locked rows.
Some controls show an implicitly included member as checked and
locked. Keep the caller's explicit IDs separate. Editing a different
row must neither add an implicit ID to the request nor remove an
explicit one just because both presentations look the same. Distinguish entering
a restricted mode for the first time from returning to it within the same draft.
Preserve its eligible selections or make any reset explicit before saving.
Apply a selection limit to the resulting bindings. At capacity, block an extra
binding but allow an eligible rebind that keeps the existing ID and count.
Recheck eligibility when confirming a bulk action. If an update protects a
selected member, exclude them from both the count and each outgoing group.

**Why.** Groups built from one API page look smaller than they are: "keep this one, disable the
rest" leaves the members on the next page untouched while the user believes the group is settled.

**Evidence.**

- `ba24745c072` fix(web): restore permission selector semantics (#39269) exposed
  visibility changes to arrow keys but kept the reset to the current user when
  entering partial access. `8902b4eaa16` fix(web): match dataset member search case-insensitively with an
  inline Combobox (#47866) displayed the current user as selected while
  preserving whether the caller included that ID. Filtering by email
  also leaves selected IDs outside the options intact.
- `e7e8dde32fb` fix(knowledge-fs): group Tidy findings across pages and harden client registration
  limits — "Open findings are now loaded across pages (up to a cap) before grouping … Past the
  cap, whole-group actions are withheld and the list says why."
- `62ac02a5680` feat: Download the uploaded files (#31068) built one archive
  request to avoid multiple browser downloads. The bar counted the entire
  selection, but the request included only eligible rows on the current page.
- `665fcad6551` fix: resolve cross-page document selection issue in metadata batch edit
  (#23000) — sent all selected IDs but constructed off-page edits from empty field lists.
  `5f61ca5e6f5` feat: Implement partial update for document metadata, allowing merging of new
  values with existing ones. (#28390) — merged supplied fields for off-page documents to
  preserve unseen values.
- `0d20df9a512` fix: add notion page in knowledge (#5430) — kept bound pages selected
  and disabled direct changes while adding pages to a dataset.
- `1971450ad80` fix: protect workspace owners in resource access (#41423) —
  filtered selected accounts before grouping removals by policy.
  `0fec636da51` fix(web): protect workspace admins in resource access (#43118)
  extended the same filter to workspace admins.
- `fda2e1f967d` fix(web): hide knowledge bases from the PAT resource picker
  (#46605) preserved saved datasets on edit. Duplicate also copies available datasets.
- `e8a1d5b0799` fix(web): hide IP policy permissions in Enterprise workspaces (#46758)
  — excluded those permissions from the visible groups and kept existing grants on save.
- `41a136014da` refactor(web): rebuild agent knowledge base dialog on inline combobox
  (#44928) — counted missing bindings toward the limit but treated their unchecked
  options as new additions. The current picker distinguishes rebinds by space ID.
  `f9a37702926` fix(web): support classic knowledge in the agent binding picker
  (#44926) reserved hidden binding names while allowing unrelated Classic edits.
- `daacbc190c5` fix: allow reconnecting only the current external agent node (#47713)
  — counted disconnected matches by original workspace and agent ID and sent
  `include_matching` with the saved draft hash. The old request always opted in.

**Test case.** `web/features/new-rag/tidy/__tests__/page.spec.tsx` › "groups copies whose findings
span API pages and merges them in one request", "stops loading at the page cap, says the list is
incomplete and withholds whole-group actions".
`web/app/components/datasets/external-knowledge-base/create/__tests__/index.spec.tsx`
› "submits the selected API and merges changes to all retrieval fields".
Gap: select the last of twenty APIs. Refresh after adding a newer API,
then repeat after deleting the selected API. Both paths show a placeholder
and submit the old ID. The first creates a binding to the API on page two.
The second is rejected. See DIFY-WEB-11.
`web/app/components/datasets/settings/permission-selector/__tests__/index.browser.spec.tsx`
› "reports member toggles in the caller value shape when it $name",
"updates visibility with arrow navigation without closing the popover".
Gap: start with partial access for three people, one absent from the options.
Escape and save a description edit. The PATCH includes all three. Pressing
Up then Down before Escape leaves partial access selected but sends only the
current user. Compare the IDs in both requests.
`web/app/components/app/configuration/dataset-config/settings-modal/__tests__/index.spec.tsx`
› "saves toggled partial members without adding the current user to the member list".
`web/app/components/datasets/metadata/hooks/__tests__/use-batch-edit-document-metadata.spec.ts`
› "updates only selected documents and preserves unseen metadata through partial updates".
`api/tests/unit_tests/services/knowledge/metadata/test_application.py` ›
`test_update_uses_canonical_names_and_preserves_partial_values`.
`web/app/components/datasets/documents/components/document-list/hooks/__tests__/use-document-selection.spec.ts`
› "should include uploaded and pipeline files with download references".
Gap: select one downloadable file on each of two pages in the classic
document list. Download on page two, return to page one and repeat.
Check both the IDs and the archive contents. Each request currently
includes only the visible file while the bar still counts two.
Gap: in `web/app/components/base/checkbox-list/__tests__/index.browser.spec.tsx`,
start with one unchecked editable row and one checked disabled row. The
parent reports all selected. Activating it clears the disabled row too.
`web/features/agent-v2/agent-editor/configuration/knowledge/__tests__/index.spec.tsx`
› "requires explicit rebind after import, supports untick/nested edit, and allows rebind at
10 spaces", "limits Agent Knowledge Bases to 10 while retaining a Classic binding",
"rejects names used by hidden bindings without validating their unavailable state".
Gap: in `web/features/agent-v2/agent-editor/__tests__/use-agent-configure-sync.spec.tsx`,
publish the renamed Classic binding alongside the retained space. A missing space
blocks both the draft write and publish in that transaction. Clear `isMissing` on the
same valid space and assert one of each request.
`web/features/agent-v2/external-agent/workflow-preview/__tests__/draft-persistence.browser.spec.tsx`
› "persists the replacement for $scope".
`api/tests/unit_tests/repositories/external_agents/test_workflow_bindings.py` ›
`test_batch_rebind_changes_only_selected_and_matching_unconnected_rows`.
`web/app/account/account-page/personal-access-tokens/__tests__/resource-scope.browser.spec.tsx`
› "keeps saved dataset resources on save while offering only apps and deployments".
Gap: duplicate a selection containing an app and a dataset with the same ID.
The picker names only the app. The create request includes both if the dataset
is available and only the app otherwise.
`web/app/components/header/account-setting/permissions-page/__tests__/role-editing.browser.spec.tsx`
› "preserves hidden IP policy grants when clearing the visible permissions of an Enterprise role",
"offers both IP policy permissions when creating a Cloud role".
`web/app/components/app/access-point/__tests__/environment-access-control.spec.tsx`
› "should submit only subjects loaded from the environment endpoint".
Gap: keep three IDs and their types constant and vary the optional account email
and group size in a schema-valid response. Confirm without editing. Omitting
either field drops that subject from the outgoing list. A group size of zero
preserves it. Verify the service's replacement semantics separately.
`web/app/components/base/notion-page-selector/__tests__/base.spec.tsx`
› "should keep bound pages disabled and selected by default".
`api/tests/unit_tests/repositories/knowledge/test_document_repository.py`
› `test_notion_selection_stages_removed_document_and_complete_cleanup_job`.
`web/app/components/access-rules-editor/__tests__/index.spec.tsx`
› "should identify and protect a workspace admin in %s access".
Gap: promote one of two selected accounts to owner or admin while the dialog is
open. Confirm and check that only the other account is submitted. Removing
the selection filter still passes the tests with initially protected rows.
Gap: keep another page selected, check and clear the parent of a bound page. The child
still appears checked but `getNotionInfo` omits it. Clearing the parent in search keeps
the child. Assert both payloads retain the child, since the repository removes an
omitted document and schedules cleanup.
Gap: select documents on two pages that both have a title and different scores. Edit the
existing titles without adding missing fields, then test deletion separately. Verify both
pages change and both scores survive. For deletion also verify the binding is gone.
The hook currently sends an empty partial update for the off-page document in both cases.

### DIFY-WEB-04 — Derive from the query; do not copy server data into state

**Rule.** A component reads server data from the query that owns it. It MUST NOT copy that data
into `useState`, an atom or a store and keep the copy in sync with an effect.
Keep a costly `select` function stable while its inputs stay the same.
If the result also depends on locale or a filter, change the selector
when that input changes. Count rows processed on a parent render.
Structural sharing can return the same array after rebuilding every row.
Derive presentation settings during render for each root. A mutable context default
is shared by all consumers without a provider, even across independent roots.
When a phase change resets a local choice, use the phase as the signal.
Preserve edits within the phase. If consecutive attempts in the same
phase need separate resets, use an attempt ID. Clock readings can repeat.
Keep editable drafts independent of cached rows. Replace each nested value you edit.
Reselecting a row before saving MUST still read the last confirmed values.
State that was
chosen from server data (a selected item, a remembered flag) is re-validated against the current
data on each render and falls back to a value that is valid now
(`const keep = ids.includes(chosen) ? chosen : newest`). Absence from a single page does not
establish that an item is gone. A picker that accepts selections across pages MUST retain the
chosen IDs when a search or page change hides them. For a deployment switch that
excludes an option, apply it to the default, the editor and the submission as
well as to the list. A saved credential alone cannot select a disabled provider.
Seed each new picker session from the current selection. A row containing only an ID cannot establish that a capability is off.
A fallback for records without an ID MUST NOT substitute a namesake when the ID is
present but its target has yet to load. Use the same identity for display, cleanup
and saving. Check where an ID is unique. A key shared by several fields needs a discriminator.
Reuse an embedded preview for export only if it contains the complete item
at the selected path. A nested file can share the root document’s name.
Keep the storage root with the path. If the list returns immediate child
names, append each name once, even if it repeats the parent’s name.
If changing one field invalidates a dependent selection, submit the
same valid replacement the picker shows or require an explicit choice.
Test this with disjoint option sets and leave the dependent field untouched.
When options change, a controlled picker can emit its initial value during reconciliation.
This MUST NOT overwrite the owner’s fallback. Check keyboard selection too. Both paths
can emit the same change reason.
When flattening groups, key each rendered occurrence within the new
sibling list. The same attachment can appear in several variables or
twice in one array. Keep the file ID for file operations. Use a separate
stable identity for each occurrence and verify removal on rerender.
When a picker accepts both a reference and a literal value, recheck equivalent targets
after lookup and apply the same duplicate policy to typed and selected entries.
Replacing a selection directly or by clearing and reselecting MUST apply the same
compatibility checks to retained values. Keep the original field type with any condition
that survives the intermediate empty selection.
Take each part of a qualified ID from its declared field. A package can expose a provider
under a different name and two providers can expose a tool under the same name.
Resolve aliases within the requested provider kind. A namesake from another
catalog MUST NOT establish availability. Within a catalog, an explicit
package ID also constrains the match. A short display name derived
during import must not broaden that lookup. Use the same resolution
for the repair action and the pre-publication check.
Offer a repair at the level where
the user can make it. A missing plugin can require installation, while a
missing tool inside an agent can be replaced in the agent editor.
Remove invalid entries only after a successful lookup establishes their absence, tell the user
which entries were removed and save the rest. A successful lookup for a previous
selection MUST NOT authorize cleanup of the current selection.
When allowed values arrive separately from size or count limits,
update the displayed choices and every validation path together.
Refresh just the allowed values while the form stays mounted. A
memoised handler can keep enforcing the previous list even when
the control advertises the new one. When switching targets, use the
destination's limits for both the control and the change handler.
Include two targets with the same limit and a third with a lower one.
Switching between the first two must preserve a valid custom value.
If a query defines a form's fields, distinguish a successful empty
schema from an unavailable one. A failed initial read MUST NOT enable
submission with no fields. Check preview and processing independently.
User edits take precedence over defaults. Apply them at the level where omission means
unconfigured. A missing parameters object may need defaults. A saved object can omit
an optional key to turn that parameter off, even when its former value was zero.
When editing an item, load its own saved settings before considering
collection defaults. The most recent settings in a collection can
belong to a different item. Test with two distinct values and save the
older item without editing it.
Keep a remembered value separate from the active setting and from the switch
for the enclosing feature. Editing an unrelated field MUST NOT enable either.
When a mode change explicitly loads new defaults, commit its discriminator and dependent
values together. Check readiness for the selected mode independently of unrelated defaults.
Display, validation and submission MUST agree on what the field type accepts. Preserve a
legal zero, a boolean `false` and an explicit clear across renders (DIFY-ARCH-06).
If a saved value lies outside a new control's range, preserve it or
require an explicit correction. Editing a sibling field MUST NOT
silently rewrite it. Compare every linked input and its accessible
value with the stored value before and after that edit.
Use a boolean condition for optional JSX. Decide separately whether the
value is present. A raw numeric guard can render a stray zero. Converting
it to a boolean can hide a valid zero. Check the unit and label with
each representation the field accepts.
Check both opening an existing record and constructing the final request. A child field
can emit the correct value while either boundary silently restores a default.
A required yes/no choice accepts either answer unless the contract requires assent.
Change only the name and verify that untouched settings stay out of the patch. A
spurious difference can turn a rename into a remote rebuild.
For numeric fields, handle an empty input before parsing. Stop after
emitting the field's empty value or documented default. Check the sequence
of changes on clear and on blur separately. A callback with the expected
value can be followed by a conversion of the same empty string to zero.
Validate typed values against the declared type and limits. A slider
increment controls interaction. It cannot enforce an integer type on a typed value or
define which integers the operation accepts. Test a fractional value
both on entry and on import. If the field rounds or truncates it, changing
the unit MUST carry forward the value the user sees. Feed each edit
back into a controlled field before exercising the next control.
Display the precision the
contract permits, including saved values between slider steps. When a
mode requires several fields, validate them together before mounting
its controls. Keep incomplete settings recoverable without fabricating
a value on an unrelated save.
If the slider uses scaled units, convert both bounds,
the value and the step together. One arrow press away from a boundary
MUST change the saved value by the same step as the number field.
Check the value when enabling the control without editing it. Defaults must
fit the configured range. Flag an out-of-range saved value before applying it.
Decode supported legacy values explicitly. When creating or changing a field, write the
canonical type. The string `"false"` is truthy in JavaScript.
Distinguish an editable switch from a flag determined by the selected mode. Derive the latter
from the active configuration on every save path. Validate and send only the fields that
apply to the active mode. Pass the same effective values back to the caller after success.
A form can remember an inactive field for a return to that mode. Excluding it from
validation does not remove it from the submitted object.
When a required field first appears on a mode switch, compare the untouched
field with one the user filled and cleared. If both display as empty, neither
may satisfy the requirement. Test with a populated inactive field.
Distinguish a disabled query awaiting input from an active first load and from a
background refresh. A missing prerequisite MUST NOT leave a spinner running. While an
initial read could still supply the value, do not announce it as unconfigured.
When parallelising reads, derive readiness from the queries that
the action needs. A wrapper that starts a group and returns before
the group settles can make the caller's `await` ineffective. Check a
delayed last response and a single failed response independently.
When a child requires a parent ID, keep child actions unavailable until the parent
exists. An empty result and a failed read both end loading without supplying that ID.
A route guard MUST withhold protected content and defer a denial redirect while the active
workspace or its permissions are loading. Only routes that need the check should wait.
Choose one redirect. A denial for the resource takes precedence over a fallback
for a subpage computed from cached data. Follow the redirect with the same
permissions. Its destination must allow the user to land. When a mode gains a
destination, check the list link, navigation and route guard with that destination's
permission alone. Broader grants can mask a missing route.
Gate an optional read on its actual capability and required inputs. Once the capability
resolves to off, skip both the request and any wait for its result. An unresolved capability
or a failed check MUST NOT be treated as permission to proceed.
Check the request with an empty cache and the rendered action with a populated cache.
A fresh entry can hide a missing request guard. A disabled reader can still return data.
When access changes while mounted, recheck whether the user may still see cached results.
Derive eligibility for the action once. Use the service's decision for that
specific action. An account can retain a status after exhausting its benefit
in another workspace. Recheck the same conditions in a dialog opened earlier,
including the service's current availability.
When a missing item could come from a local installation, resolve its source before
querying a remote catalog. A matching manifest cannot establish how it was installed.
Reserve `initialData` for values other readers can trust as a query result. Keep estimates
and display-only fallbacks local to the observer or the view. A failed optional check
MUST NOT block unrelated work or turn a fallback into an affirmative status.
Equal default values cannot establish that a remote comparison succeeded.
Decode quota limits by field before comparing usage. Use the same interpretation for
display, client checks and server admission (DIFY-OPS-06). A zero count limit can
mean unlimited while zero trigger capacity means exhausted.
Distinguish a service reporting unknown usage from a failed request, including
a failed refresh that leaves the last successful value in the cache. Recheck
the active source and applicable limits at submission. Reaching the last
step does not reserve capacity.

**Why.** After a refetch the copy is stale: confirming acts on an item that no longer exists, a
lagging store looks like a new event and restarts work, and a form re-submits values the server
now refuses so it can never be saved. Reapplying a default on every render can make an input
impossible to edit or restore a file the user removed. Treating a pending query as an empty
permission set sends authorised users away from a valid link. A cached estimate can count
as fresh for the entire stale time and suppress the first real request.

**Evidence.**

- `cdc9ea97130` refactor(web): use contract query options for installed
  plugin lookups (#47002) moved the installation selector out of the hook.
  The paginated list still normalizes each page on every render.
- `605c0fe02b8` refactor(web): avoid setState in website crawler effects
  (#39237) derived the fold signal from each phase. `38ea0de9077`
  refactor(web): avoid direct setState in effect in jina reader crawler
  (#25194) (#39216) moved the clock reads into the start and finish paths.
  If those reads agree, reopening options during a crawl survives completion
  only in the latter implementation.
- `9b34f5a9ff1` feat: unstructured frontend (#1777) showed the
  extensions returned by the server. The chooser and drop handlers
  shared a validator that could retain the initial empty list.
  #1785 included the extension list in its dependencies.
- `a366de26c4d` feat: performance optimization (#22810) launched seven
  tracing reads in a `Promise.all` without returning or awaiting it.
  The panel could finish loading before the first response. #44150
  moved the panel to query state.
- `90fa5290980` fix(billing): restore pre-1.20 Cloud pricing (#47061) reverted
  the price selector to `is_student` even when `can_redeem_discount` was false.
  The release rollback (#47049) removed the latter field from its API too.
  Main kept the field and #47068 restored the redemption check.
- `3d01e8389a7` fix(chat): derive themes per chat root (#39790) — replaced a shared
  theme builder updated after render with a theme computed from each site's settings.
- `80567681064` fix: enforce no-leaked-conditional-rendering as error and fix
  violations (#31262) removed stray numbers from conditional JSX. A
  boolean guard alone leaves the display of a zero rate dependent on
  whether its caller supplied a number or a formatted string.
- `14d1b3f9b35` feat: multimodal support (image) (#27793) — a retrieval history row
  started supplying a list of query parts. Copying the array left its text object shared.
- `ce492d13f11` feat: gpt4 max token set to 8k (#67) added a higher
  ceiling and a separate check on model selection. #360 gave another
  model the higher ceiling, but selecting it still cut 6,000 to 4,000.
  #573 used one lookup for both decisions.
- `d2814650e64` feat: prevent input of non-numeric values ​​in numer input (#21562)
  changed the native input type. The handler still emitted `undefined`
  followed by zero on clear when zero was in range. The assertion accepted
  any matching call. #25360 chose zero for that control and returned early.
- `1663df8a056` feat: hide run detail in webapps and installed apps (#4289)
  also switched prompt validation to the active editor. Switching to Jinja
  can leave its value absent. The editor displays an empty string but the
  validator accepts the absent value.
- `c26be9d3f48` fix: redirect unauthorized dataset access to /datasets for knowledge
  editors (#36073) stopped retrying a denied detail read. The layout also redirects
  from unavailable subpages using the last successful result.
- `550196e3b86` feat: app deployment v2 (#41444) enabled Deploy in the
  advanced-chat sidebar and layout. The app card kept the workflow-only condition.
- `2590d907698` fix(web): align Web App launch permissions (#42574) checked access
  for both the direct link and the configured launch.
- `f601093ccc0` fix: only enterprise version request app access mode (#20785) — checked
  `webapp_auth.enabled` and stopped loading when it was off. `fe50093c181` fix: prevent
  fetch version info in enterprise edition (#27923) — checked branding. These two reads
  have different prerequisites even within one edition.
- `34f62e7df69` fix: editor should not query billing subscriptions (#38157) — aligned
  the query with the action and checked both. The gate now depends on the cloud edition
  and workspace role.
- `b77f5f1e4a6` fix: agent tool selector marketplace checks for local and builtin tools
  (#37037) — skipped the catalog for a known local package. A cold installation lookup
  still starts both queries together.
- `b2d54cb2e91` chore: improve archived logs hint in logs list page (#39659) — resolved
  a saved All time filter to Today on Sandbox, including when a debounced filter was
  still pending. A mounted picker can send back its initial Last 7 days selection.
- `473c9458395` chore: seprate vector space quota query (#36514) split
  the usage read from workspace features. The first step waited for an
  initial fetch. A failed request could end that wait without a result.
- `4f463b1c460` fix(billing): align zero and unlimited quota semantics (#41927)
  preserved zero trigger capacity while allowing annotation imports with a zero count
  limit. `0f22916d08d` refactor(web): normalize billing quota semantics in one place
  (#45117) moved decoding to field-specific functions. `d2c7f458187` feat: report
  plan quotas as unlimited outside Cloud (#46676) applied them to creation forms
  and returned distinct unlimited values for counts and storage.
- `2b94545190f` fix check version api (#520) — let the app load without a version
  response. Both version strings then defaulted to empty.
- `210b9ebf563` fix: GitHub stars count sync not working (#20126) — moved a hard-coded count
  from `initialData` to `placeholderData` and rendered the fallback separately on error.
- `071e7800a0b` fix: add hf task field (#976) — applied the same list of fields to
  validation and save for each provider mode. The modern schema form can retain hidden values.
- `54109e39d2c` refactor(web): remove FC and redundant Readonly props wrappers in datasets,
  plugins, and tools (#47934) — changed the segment card’s fallback to `detail ?? {}`.
  Both fallbacks allow a card without a parent segment to render.
- `12a26287948` fix: max token params can not be disabled in follow-up model parameters
  (#38842) — defaulted the whole parameters object only when absent. Merging defaults
  into the saved object had restored a disabled token limit.
  `7423d58b3b8` fix(agent): resolve tool call limit acceptance issues (#47223)
  kept the last quota for editing and left it out of runtime tool definitions.
- `156390a386f` fix(web): keep typed recipient text and commit it when suggestions close
  (#48091) — a typed address can resolve to a member. Selecting a suggestion checks
  the member ID while committing typed text also checks the literal email.
- `dd19b4ff79b` fix: download skill files through authenticated API requests
  (#39499) — fetched members by path but kept a shortcut using the root
  document’s text for any file named `SKILL.md`.
  `44c5f1c0110` fix: split sandbox files into saved and temporary tabs (#40478)
  — preserved the root for reads and downloads. The tree still treats a
  child name equal to its directory as a reference to that directory.
- `9a00d853be2` fix(web): clear Storybook and file preview lint suppressions
  (#44233) moved the file key to the mapped fragment. Equal file IDs
  still collide when the log combines variables.
- `db4e6d81c5a` fix: choose dataset not selected after one page (#481) — rebuilding the selection
  from loaded rows dropped later pages. The picker retained IDs until their rows arrived.
  `49e0e1b939b` fix(web): page crash in knowledge retrieval node caused by dataset selection
  and score threshold (#33553) — kept off-page IDs but cast them to complete datasets.
- `e6c0530f89f` revert(web): restore adding datasets inside a classic knowledge card
  (#45561) — checked a saved filter against the previous and replacement fields.
  Removing the last dataset first leaves no previous field to compare.
- `254b0df42ea` fix(web): show document summaries using outline source identities (#45153)
  — matched section paths only for outlines without source IDs.
- `a5d95213de6` refactor(web): report request errors from the query cache instead of
  the fetch layer (#47220) — left dataset selection unready after a failed lookup.
  Marking it ready allows the metadata editor to remove saved conditions.
- `b892906d714` fix: fix metadata filter not survive a rename (#30174) — stored the field ID.
  `376c43e5ac3` fix(workflow): use correct field ID in KB metadata filter selection (#34149)
  — built-in fields share an ID, so the picker also checked the field name.
- `28add22f209` fix: gemini model info (#14282) — special-cased one package name.
  `545aa61cf4b` fix: tool info (#14293) — used the model provider from the declaration
  alongside the plugin ID. `44fc0c614c7` fix(web): correct deleted tools matching to use
  provider_id instead of id (#30138) — matched both provider ID and tool name. Two absent
  `id` fields had compared equal.
- `ae0b66311d7` feat: add missing plugin installation to agent DSL
  imports (#39680) preserved the qualified provider ID and derived a
  short name. The editor also accepted a match on that name alone.
- `59137f1d057` fix: show uninstalled plugin nodes in workflow checklist (#29630)
  — suppressed navigation into a locked node. `06d8301a905` fix: report
  unavailable agent tools in publish and workflow checks (#40077) — kept the
  enclosing agent editable. Both its checks index several tool catalogs by name.
- `6768fd4d879` fix: some RAG retrieval bugs (#1577) — the rerank
  check rejected missing names but accepted a namesake from another
  provider. #1858 scoped the model lookup to its provider.
- `d6a44e99903` fix: request params for internal dataset (#8940) — both editors omitted
  external knowledge settings for internal datasets. `a7b1151a2cb` fix(web): persist
  reranking_enable for Hybrid Search datasets (#42563) — both derived the flag for a
  selected rerank model. A stale default had disabled the model.
- `f14c3ce15e7` fix: system model selector loading state flash (#30572) — waited for
  default model reads before warning. `06f076e0ff4` fix: no model selected but params keep
  loading (#36342) — the disabled parameter query was pending without fetching.
- `c5acffb0344` fix: page loop in datasets and apps if current user is dataset_operator
  (#21114) — the two guards redirected the same role to each other. `db20f9bb71f`
  Fix/dataset page may redirect to apps if it still getting user info and workspace info
  (#21221) — waited for workspace loading to finish and an ID to be present.
- `635e7d3e701` fix: Cannot modify values when startNode has defaultValue (#25595) — gave
  explicit inputs precedence over defaults. `60429fd39ff` fix(web): preserve zero and false in
  opening statements (#44833) — substituted both values while keeping empty text as a placeholder.
- `5e6154fdd1a` refactor(web): align Base UI composition contracts (#39820) — adopted
  `SelectValue`. In `RunOnce`, falling back to the original default in the controlled
  value still makes a cleared field look filled.
- `02e0fadef78` feat: add editing support for trigger subscriptions (#29957) —
  compared form values with saved settings to omit unchanged fields, but a truthiness
  fallback could alter the form before comparison. `5e9017dbb83` refactor(web): finish
  legacy input migration (#42405) — accepted a required zero while still rejecting
  an explicit false in the shared validator.
- `6fe9aa69cce` feat: n to 1 retrieval legacy (#6554) shared a pair of
  weights across retrieval settings. The slider advances by tenths.
  A stored 0.45 appears as `0.4.5` in both the label and the accessible
  value. The adapter in #44169 keeps the mode but omits the pair when
  either weight is missing. The active control assumes both exist.
- `297fdc7cb85` refactor(web): migrate HTTP timeout inputs (#40953)
  changed `8.9` from truncation to rounding. Clearing a field leaves
  the duration to the server. `2ff3f7b5336` refactor(web): migrate human
  input timeout field (#41050) used one on clear. Its test passed a
  constant three and expected three after incrementing to four and
  changing units. #44864 rounded on edit and unit change. #45481
  exercised both actions with the value returned by the first.
- `64f55d55a1b` fix: update TopK and Score Threshold components to use InputNumber
  and improve value handling (#27045) rounded Top K to an integer. The shared
  slider can still offer increments of one hundredth for small integer ranges.
- `6914c1c85e0` fix(web): make iteration panel respect MAX_PARALLEL_LIMIT environment
  variable (#23083) (#23104) — shared the maximum across both controls. The node
  still defaults to ten.
- `9050f92e5b2` fix: parameter input (#8076) — separated integer and float steps but
  left both manual input paths using the same numeric conversion.
- `f9b4c313444` fix: MCP tool time configuration not work (#28740) — read the timeout
  fields from nested `configuration`. The remaining `||` defaults still replace zero.
- `0c0120ef27f` Feat/workflow retry (#11885) initialized missing HTTP
  retry settings with a 100 ms interval. The editor substituted 1000 ms
  for an existing zero. `bd4cfd5a7a3` refactor(web): migrate retry units
  to number field (#40923) changed input handling but retained the
  fallback when updating the retry count.
- `9e55d5351f7` fix(web): preserve numeric zero defaults in Studio previews (#45005) — restored
  zero in both number controls and required-field checks while still rejecting boolean false.
  `b2cfc31292a` fix: normalize knowledge pipeline checkbox defaults (#47382) — preserved a
  saved `false` over a checked default. Numeric fields still use a truthiness check.
- `1db542c706c` fix(workflow): correct loop boolean break condition values (#41186) —
  accepted legacy strings for display and used a real boolean both when adding a condition
  and when switching the selected variable to a boolean.
- `aeb882288dd` — "a selected copy that left its group falls back to the newest"; "Editing a
  connection drops knowledge bases that are blocked or gone".
- `a4047a3880a` feat: connect external A2A agents (#47361) — opening the connection editor
  refetched fresh details to initialize a local copy before the user had made any edits.
- `30d7fbbf4cc` fix(web): stop overview snapshot polling once tasks finish and re-enable skipped
  specs (#47127) — a second store "can briefly report an older result after a task finishes".
- `9d920ce8bb1` refactor(web): read tool actions, code defaults and log rows from queries instead
  of copies (#47134); `ccbf7b061a5` refactor(web): derive the share conversation list from the
  query cache (#47125); `6f59eedac4f` refactor(web): derive the GitHub bundle item payload from
  its query (#47135).
- `5613273ee01` fix(web): eliminate all eslint-react/set-state-in-effect suppressions (#47675).
- `f62bb4f6431` refactor(tooling,web): migrate native React lint rules and modularize lint
  config (#47744) — moved the effect check to the native React rule. The variable picker
  reads options from a keyed query. The inspector tracks the source of an editable draft
  separately (DIFY-WEB-11).

**Test case.** Lint `react/set-state-in-effect` and `react/no-deriving-state-in-effects`
(`packages/tooling/lint/react.ts`).
`web/app/components/datasets/create/website/base/__tests__/options-wrap.browser.spec.tsx`
› "folds options after a crawl starts and lets the user reopen or close them".
Gap: hold a crawl open, reopen the options and complete it. Repeat with
a fixed clock and with the clock advanced by one millisecond. The final
visibility should be identical for both runs of each provider.
`web/app/components/plugins/plugin-detail-panel/tool-selector/hooks/__tests__/use-plugin-installed-check.spec.ts`
› "finds marketplace metadata for the requested plugin".
Gap: keep twenty installations cached and rerender five times. The ID
lookup reads no declarations again. Its former inline selector reads
100 and returns the same array. Replace one record in the cache and
check that the new value appears without a fetch.
`web/app/components/app/tracing/__tests__/panel.spec.tsx` ›
“keeps the loading placeholder until configs are ready, then shows an enabled trigger”.
Gap: release all but the selected provider. Check the control before
and after its response. Repeat with only that request rejected.
`api/tests/unit_tests/controllers/console/workspace/test_account.py`
› "test_get_exposes_redemption_separately_from_student_status".
`web/__tests__/billing/pricing-modal-flow.test.tsx` › "offers ordinary checkout
in Sandbox after a student redeems in another workspace". Run this case alone
too. The workspace mock currently registers after the test store is seeded,
so the isolated case exercises a non-manager and fails before checkout.
`web/app/components/datasets/create/step-two/__tests__/index.spec.tsx` ›
"initializes document settings from saved rules and saves edits before notifying the owner".
Gap: save a document with separator `--` and length 512, then another
with `==` and 720. Reopen the first. The editor currently takes the
second rule from `dataset_process_rule` even when `document_process_rule`
contains the first. Saving unchanged replaces the first document's rule.
`web/app/components/base/chat/embedded-chatbot/__tests__/index.spec.tsx` ›
"keeps themes isolated between chat roots", "renders a new theme when site configuration changes".
`web/app/components/billing/billing-page/__tests__/index.spec.tsx` › "hides the billing
action from non-manager members".
`api/tests/unit_tests/services/agent/test_skill_package_service.py` ›
`test_shallowest_skill_md_preferred_during_normalization` preserves both paths.
`web/features/agent-v2/agent-editor/configuration/skills/__tests__/index.spec.tsx`
› "should note a truncated SKILL.md and download the full file from the server".
Gap: give the root and `references/SKILL.md` different short contents. Selecting
the child highlights it but previews and downloads the root. A child named
`guide.md` correctly uses its own path.
`web/features/agent-v2/agent-editor/preview/__tests__/working-directory-panel.spec.tsx`
› "should separate persistent and temporary files by their sandbox path roots".
Gap: under each root, list `notes.txt/notes.txt` and `notes.txt/other.txt`.
Expanding and entering the folder currently show only `other.txt`.
Gap: in `web/app/components/datasets/documents/detail/completed/__tests__/permissions.spec.tsx`,
open full-document mode with edit access. Return a parent, an empty page and a failed read.
The last two cases still let Add submit `segment_id: ''` to the child mutation.
Gap: in `web/app/components/header/account-setting/model-provider-page/model-modal/__tests__/index.spec.tsx`,
make an endpoint apply only to a custom source. Enter it and switch to hosted.
Save and its callback still include the endpoint. Switch back before saving to verify
that the form remembers it.
Gap: render `web/app/components/base/chat/chat/answer/more.tsx` with
no rate and with `0`, `"0"` and `"0.00"` tokens per second. Only the
strings display a rate today. Check for both stray text and missing units.
`web/app/components/workflow/nodes/_base/components/retry/__tests__/retry-on-panel.spec.tsx`
› “persists retry edits and restores them after disabling and enabling retry”.
Gap: initialize an HTTP node with a 0 ms interval. Increment only the
retry count. The graph now contains 1000 ms. With 50 ms the graph and
number input keep 50, but the slider reports 100. With no configuration,
the initializer correctly supplies 100.
Gap: remove the seeded invoice URL. Check zero invoice requests for a non-manager or a
non-cloud edition, one for a cloud manager. The visibility tests pass even with the request
enabled unconditionally.
Gap: in `web/app/components/plugins/plugin-page/plugin-tasks/__tests__/index.spec.tsx`,
remove `plugin.install` after loading a running task. Invalidation sends no request, yet
the indicator still opens the cached task and message. Compare a fresh cache without access.
`web/app/components/app/log/__tests__/index.spec.tsx` › "should use today when a cached
period is unavailable to a Sandbox workspace".
Gap: select All time, then update the Cloud plan cache to Sandbox without remounting.
The filter settles on Last 7 days. Ignoring all `none` changes restores Today but also
breaks typing `b` on a closed `Chip` with All and Beta. Test both interactions.
`web/app/components/billing/__tests__/quota.spec.ts` › "reports whether the quota is
reached for $name".
`api/tests/unit_tests/services/test_annotation_import_service.py` ›
`test_quota_accepts_available_capacity_and_nonpositive_unlimited_limits`.
`web/app/components/datasets/documents/create-from-pipeline/__tests__/index.spec.tsx`
› "keeps Sandbox users on source selection until an unavailable capacity check succeeds on retry".
Gap: reject the initial request. Separately, return available space, advance,
then refresh with a full quota or an error. Check the final request and the
queued work independently of the later indexing check. In all three cases
the form can send a run and the published pipeline can enqueue it.
Gap: hold the processing parameters request, then reject it. Preview can
send empty inputs while loading and Save can send them after the failure.
With a required text field the published endpoint rejects the write.
Compare a failed refresh after the field has loaded. Validation still
blocks an empty value in that case.
Gap: in the same form, upload a PDF and switch to a local source that
lists only TXT or no formats. Compare with selecting that source first.
The picker changes its accepted formats, but the earlier PDF still goes
to the new node. Verify the published node, saved input and dispatch.
Gap: compare dataset creation in `web/app/components/datasets/create/step-one/__tests__/index.spec.tsx`
with the Cloud vector-space check in `api/tests/unit_tests/controllers/console/test_wraps.py`.
At zero usage and zero limit, the client blocks Next while the server decorator calls
the view. Both allow a limit of −1 and block usage equal to a positive limit. This
comparison stops before indexing.
`web/app/components/datasets/hit-testing/__tests__/index.spec.tsx` › "loads a history
record into the query input when selected". Gap: edit its text without submitting. Check
the cache and reselect the same row. Both currently contain the draft despite unchanged
row text on screen.
`web/features/new-rag/tidy/__tests__/review-cards.spec.tsx` › "falls back to the newest copy when
the chosen one leaves the group on refresh";
`web/features/new-rag/agent-access/__tests__/mcp-connector-panel.spec.tsx` › "drops knowledge
bases a connection can no longer have, says so, and saves the rest".
`web/features/agent-v2/agent-editor/configuration/knowledge/__tests__/index.spec.tsx` ›
"preserves off-page selections across disjoint remote searches and keeps footer alert visible
after fixing an invalid name".
`web/app/components/workflow/panel/__tests__/inputs-panel.spec.tsx` › "accepts a zero default or
explicit numeric override (%s)", "submits the selected file and preserves clear semantics when
optional".
`web/app/components/share/text-generation/run-once/__tests__/index.spec.tsx` › "should clear
select input to undefined".
Gap: in `web/app/components/datasets/documents/detail/settings/pipeline-settings/__tests__/index.spec.tsx`,
restore a saved overlap of 0 and an unchecked box with defaults of 25 and `true`.
Save without editing. The request carries 25 and `false`. Retyping 0 preserves it.
`web/app/components/plugins/plugin-detail-panel/subscription-list/edit/__tests__/index.spec.tsx`
› "validates and saves edited %s subscription fields".
Gap: rename a manual subscription with a saved `false` and default `true`, and an OAuth
subscription with a saved 0 and default 5. Both requests carry the default. In
`api/services/trigger/subscription_service.py` the first changes local properties
and the second unsubscribes and subscribes again. Re-entering 0 sends just the name.
Reselecting False in a required field blocks the request.
Gap: in
`web/app/components/app/configuration/debug/__tests__/chat-user-input.spec.tsx`,
start with an optional numeric default of 12. Clear it and type 3 in the
same mounted form. The component currently restores 12 during the edit
and emits 123. Check the control and the final input together.
Gap: clear a required select with a default. The callback emits `undefined` and Run rejects
the missing input while the trigger still displays the default.
`web/app/components/base/features/new-feature-panel/__tests__/follow-up-setting-modal.browser.spec.tsx`
› "removes disabled max tokens from saved parameters and keeps it disabled after reopening".
`api/tests/unit_tests/services/test_message_suggested_questions_generator.py` ›
`test_non_positive_token_limits_are_removed_without_mutating_configuration`.
`web/features/agent-v2/agent-editor/configuration/tools/provider-tool/__tests__/call-limit.browser.spec.tsx`
› "restores the saved limit after disabling and loading a new editor session".
`api/tests/unit_tests/core/workflow/nodes/agent_v2/test_dify_tools_builder.py`
› `test_call_limit_survives_preparation_on_every_dify_tool_route`, `test_disabled_tools_are_skipped`.
Gap: in `web/features/agent-v2/agent-editor/__tests__/use-agent-configure-sync.spec.tsx`,
load a disabled API tool with a remembered quota of 7 and an active limit of `null` or 3.
Edit only the prompt. Autosave currently sends `enabled: true` in both cases.
The builder then prepares a tool it previously skipped.
`web/app/components/header/account-setting/model-provider-page/model-parameter-modal/__tests__/parameter-item.spec.tsx`
› "should render int controls and clamp numeric input".
Gap: switch between models with ceilings of 8,000, 8,000 and 4,000.
Start at 6,000 and verify the displayed limit, any warning and the saved
value after each switch. The second model still permits 6,000.
`web/app/components/workflow/nodes/knowledge-retrieval/components/metadata/condition-list/__tests__/condition-number.spec.tsx`
› "preserves signed decimal precision and clears without producing zero".
`web/app/components/datasets/settings/index-method/__tests__/keyword-number.spec.tsx`
› "keeps the slider in sync with the keyword count, including clearing and the configured limit".
Gap: record the changes on clear before leaving each field. The numeric
condition should emit only absence and the keyword count only its minimum.
After blur, check the final value and any writes made by the parent.
`web/app/components/workflow/nodes/llm/__tests__/default.spec.ts` ›
"should return a valid result when the provider and prompt are configured".
Gap: with memory off, switch a single basic prompt to Jinja in both chat
and completion modes. Require the same rejection for a missing `jinja2_text`
as for an explicit empty string. A filled Jinja prompt must pass even with
an empty basic prompt.
`web/app/components/app/configuration/debug/__tests__/index.spec.tsx` › "displays and sends a
required numeric zero default in %s preview", "keeps a required numeric false value invalid".
`web/app/components/base/chat/chat/__tests__/utils.spec.ts` › "replaces a $type variable with
$expected", "keeps the label placeholder for an empty input value".
`web/app/(console)/datasets/layout.spec.tsx` › "waits for access data before redirecting a
creation route: %o", "renders non-guarded routes immediately while workspace or permissions are
pending: $pathname $options", "requires the matching permission for %s", "allows the dataset
list without create or connect permissions".
`web/app/(console)/datasets/[datasetId]/__tests__/layout-main.spec.tsx` › "should
redirect to datasets page when dataset detail returns %s".
Gap: mount Evaluation after a failed 403 refresh with a cached dataset lacking
pipeline-test permission. The router receives both the list path and the dataset's
documents path. With no cached dataset it receives only the list path.
`web/utils/app-redirection.spec.ts` › "returns deploy path when a workflow app ACL can only deploy".
Gap: give a non-maintainer only Deploy. For advanced-chat, the sidebar links
to Deploy and the layout accepts it, but the app card points back to `/apps`.
For workflow all three agree. Ordinary chat has no Deploy destination.
`web/app/components/app/access-point/__tests__/web-app-card.spec.tsx` › "allows
configuring workflow inputs but prevents launching without Web App access".
Gap: while the form is open, revoke access or disable the site. Both remove
the direct link. Only the first prevents the form from calling `window.open`.
`web/app/components/header/github-star/__tests__/index.spec.tsx` › "shows the fetched star
count after the request completes".
`web/app/components/plugins/plugin-detail-panel/tool-selector/hooks/__tests__/use-plugin-installed-check.spec.ts`
› "does not query marketplace when the cached installation is a local package".
Gap: render `MultipleToolSelector` with an unresolved tool and no installation cache.
Delay the source lookup and return a matching Marketplace manifest for another version.
With install permission, Install appears even with Marketplace disabled. It disappears
on a local result but remains after a lookup failure. Check the request and the button.
`web/app/components/workflow/nodes/http/components/timeout/index.spec.tsx` ›
"stores integer values and maps an empty field to the backend default".
`web/app/components/workflow/nodes/human-input/components/__tests__/timeout.browser.spec.tsx` ›
"keeps the keyboard-edited timeout when switching units",
"normalizes an imported fractional timeout when switching units".
Gap: open both controls with the same duration, clear it and blur.
Check the serialised requests. Only the optional field should disappear.
Gap: open About in `web/app/components/main-nav/__tests__/index.spec.tsx` before the
version read completes and after a 503. Both currently say the installed version is
the latest. Even a successful response can be a fallback. See
`api/tests/unit_tests/controllers/console/test_system.py` › `test_http_error_fallback`.
`web/app/components/datasets/settings/form/hooks/__tests__/use-form-state.spec.ts` › "should
persist reranking_enable=true when a rerank model is configured but the stale flag is false",
"should leave reranking_enable untouched for semantic search".
Gap: in `web/app/components/workflow/nodes/code/__tests__/panel.spec.tsx`, load Python
defaults first. Select Python once while JavaScript defaults are pending. In both an app and
a knowledge pipeline, the graph currently retains JavaScript code and variables under the
Python label even after both reads finish. Keep the snippet case without server defaults.
Gap: in `web/app/components/header/account-setting/model-provider-page/model-parameter-modal/__tests__/index.spec.tsx`,
type `1.5` into an integer parameter and blur. The parent currently receives `1.5`.
Check that the float variant accepts the fraction and that an integer field allowing
0 through 500 accepts `12` even with a slider step of 10.
`web/app/components/app/configuration/dataset-config/params-config/__tests__/weighted-score.browser.spec.tsx`
› "keeps displayed semantic and keyword weights complementary when the keyboard changes the weight".
Gap: open the dataset settings form with 0.45 and 0.55, then with 0 and 1.
Compare the labels, accessible value and request after renaming only.
Repeat with either weight missing. The form must remain usable without
silently persisting an invented pair.
`web/app/components/base/param-item/__tests__/top-k-item.browser.spec.tsx`
› "keeps numeric edits and native slider keys synchronized within configured top-k bounds".
Gap: start at 2 and press ArrowRight. With a maximum of 4 the parent still
receives 2. With a maximum of 5 it receives 3. Check both controls and compare
the score threshold, where a step from 0.50 to 0.51 is intentional.
`web/app/components/workflow/nodes/iteration/__tests__/integration.spec.tsx` ›
"saves numeric parallelism and the selected error policy on the canvas".
Gap: with a maximum of three, enable parallel mode on a default node. The slider
shows three while the number field and graph retain ten. Typing eight and leaving
the field sets all three to three.
Gap: in `web/app/components/app/configuration/dataset-config/settings-modal/__tests__/index.spec.tsx`,
save an internal Hybrid Search dataset with a rerank model and a stale `false` flag. Assert
that external fields are absent and compare `reranking_enable` in the request and `onSave`.
The request currently has `true` while the callback still receives `false`.
`web/app/components/workflow/nodes/knowledge-retrieval/__tests__/integration.spec.tsx` › "should
resolve built-in metadata fields by name because their ids are shared".
`web/app/components/workflow/nodes/loop/__tests__/condition-item.spec.tsx` › "should render
legacy boolean string $value as $expected", "should reset the value to boolean false when
selecting a boolean variable".
`web/app/components/tools/mcp/sections/__tests__/configurations-section.spec.tsx` › "edits
connection and SSE timeouts independently and accepts zero".
Gap: extend `web/app/components/tools/mcp/__tests__/modal.spec.tsx` › "submits edited timeout
settings" to open and submit both timeouts at zero. The modal currently substitutes 30 and
300 on both paths. If zero is invalid, reject it at the field.
`web/app/components/app/configuration/hooks/__tests__/use-configuration-utils.spec.ts` ›
"should build the published config with external tools and agent metadata".
Gap: add a namesake under another provider and a sibling tool under the same provider.
Neither should inherit the deletion marker. In `web/app/components/plugins/plugin-detail-panel/model-list.tsx`
give the plugin, display name and declared provider different names and inspect the query.
`web/app/components/workflow/header/checklist/__tests__/index.spec.tsx` ›
"groups real missing-plugin and invalid-node warnings, then selects the invalid node",
"selects an inline agent warning and opens its editor panel".
`web/features/agent-v2/agent-editor/__tests__/use-agent-configure-sync.spec.tsx` ›
"should toast and skip publish when a configured tool is not installed".
`web/features/agent-v2/agent-composer/__tests__/store.spec.ts` ›
"should preserve a plugin tool identity when hydrating and publishing imported config".
Gap: pass that hydrated tool to the editor with only `other/google/google`
installed. The install action and missing-provider warning both disappear
although serialization still names `langgenius/google/google`. Compare
an empty catalog and one with the requested package.
Gap: remove a saved API provider, then add an MCP provider with the same name
and a different ID. The warning disappears from the inline agent checklist
and the editor calls both save and publish with the missing API provider ID.
Gap: in `web/app/components/workflow/nodes/human-input/components/delivery-method/recipient/__tests__/index.browser.spec.tsx`,
enter a member's email before the members load. After load, repeat with Enter or Tab.
Enter currently adds a second entry and Tab does not. The legacy repository resolves
both to one member in `api/tests/unit_tests/core/repositories/test_human_input_repository.py`
› `test_build_email_recipients_prefers_member_over_external_by_email`.
Gap: in `web/app/components/workflow/nodes/knowledge-retrieval/__tests__/panel.spec.tsx`,
replace A with B while A's details load. Add a condition unique to B and inspect the
draft before and after A responds. A late success restores A on screen and strips the
condition from B's next draft. An early success or a late failure preserves the condition.
Gap: confirm an unchanged multimodal selection with its row on page one, then on an
unloaded page. Only the latter clears `query_attachment_selector` in the draft. Remove
the row outside the picker, reopen and confirm. The stale selection adds it back.
`web/features/new-rag/documents/detail/__tests__/model.spec.ts` › "does not attach an unloaded
source summary to a different chunk with the same path".
`web/features/agent-v2/agent-editor/configuration/knowledge/__tests__/index.spec.tsx`
› "$title when changing datasets". Gap: replace a string field with a numeric namesake
using the `empty` operator. Direct replacement requires reconfiguration. Removing the
last dataset first currently lets the editor save the old condition against the new ID.
A numeric field replaced with another numeric field should work both ways.
Gap: reverse two datasets with the same field name and different IDs. The shared field can
still be displayed by name while `metadata-trigger.tsx` removes its condition by ID.
`web/app/components/header/account-setting/model-provider-page/__tests__/index.spec.tsx` ›
"should not show warning while loading".
`web/app/components/plugins/plugin-detail-panel/model-selector/__tests__/llm-params-panel.spec.tsx`
› "does not request rules or show a loading spinner without a model".
`web/app/(webapp)/_components/__tests__/authenticated-layout.spec.tsx` › "should let the user
in without an access check when Web App auth is disabled", "should check access for the App
in the current address and session".
Gap: in `web/app/(auth)/activate/activateForm.tsx`, open a link without a token, then test
a rejected token check. Both currently show the loader with no request running. A response
with `is_valid: false` reaches the invalid-link state.
Gap: mount with a positive `staleTime` and an empty cache. Assert one request starts and the
cached data stays undefined until the response arrives.

`web/app/components/datasets/create/file-uploader/__tests__/index.spec.tsx`
› "connects Browse to the file chooser and exposes supported file types",
"does not offer Browse when no file types are supported".
Gap: on one mount, change the support query from empty to PDF, then
to TXT while the upload limits stay fixed. Try a PDF through both
the chooser and drop zone after each change. Expect an upload only
while the control offers PDF.

`web/app/components/base/file-uploader/__tests__/file-list-in-log.browser.spec.tsx`
› "reveals mixed log attachments with native hover and keyboard disclosure, then removes the empty disclosure".
Gap: render two references to A in the collapsed list, then replace
the outputs with B alone. `web/app/components/workflow/run/result-panel.tsx`
currently shows A and B. Replacing two distinct IDs leaves only B.

`web/app/components/datasets/common/__tests__/check-rerank-model.spec.ts`
› "should return false when provider not found in list".
Keep the requested model name available under a different provider
and verify that the missing selection still fails validation.

Gap: in `web/app/components/base/features/new-feature-panel/text-to-speech/__tests__/voice-settings.browser.spec.tsx`,
switch from English with Echo selected to Chinese with only Lin available.
Change autoplay and publish. The picker shows Lin, but the request still
pairs Chinese with Echo. The API configuration manager accepts that pair.
Gap: in `web/app/components/datasets/create/website/__tests__/index.spec.tsx`,
disable Jina and enable Firecrawl with credentials for both. Check the initial
selection and the outgoing crawl request. The Jina option disappears, but
the initial form can still submit a Jina job.

### DIFY-WEB-05 — Poll only while something can change on its own

**Rule.** Use a query's `refetchInterval` only for work that can progress on the server
without another user action. Derive the interval from job state. Stop when every item has
settled or needs intervention, then refresh any separate result once. Stop polling when the
last owner leaves. Check teardown both while waiting for the next tick and
while a read is outstanding. A stop flag that needs another render cannot
reliably cancel work on unmount. Bind the transition that triggers completion
to the same job as the callback, even if the component stays mounted.
An accepted retry can finish before the next read. Track the retry
from acceptance so its owner receives completion exactly once even if no poll sees it
running. Mounting an already completed job must not replay that notification.
A failed status read says nothing about whether the job failed. Define
which read failures can recover on the next poll. Stop on a definitive loss of access or
a missing target. Disabling query retries alone does not stop the interval. Check the latest
read error before using a cached active task to schedule another poll, including polls of
dependent snapshots. Separate job status from item outcomes. Use job status for polling
and retry eligibility. Item counts can refine a completed job's label without changing
which actions the server allows. Check every poll for the same work, including a parent
reading summary data while a child reads progress. An unknown status cannot establish
success, even if the client schedules another read. When item states drive both the
poll and the summary, cover mixed states too. One item may still be queued after
all the others finish. Check the exact status strings each adapter returns.
An adapter can preserve provider states that another maps to one terminal
error. Exercise both with serialized responses and count subsequent reads.
Coalesce timers only when the next tick covers all work that is still due.
If two imports can be accepted, track each job by ID or poll both in one read.
Include the interval before the server returns a job ID. If the UI
admits another submission in that interval, verify that the observer
receives both acknowledgements in either order.
Closing the dialog may leave a job running. Its completion may refresh the list
but MUST NOT close a new dialog.
Stopping a poll does not establish success. Check the visible summary
and the per-item announcements for a batch with no successful items.
A filtered or paginated list can omit an active task. Keep observing it by ID while its owner
remains active. Retaining the row while repeatedly reading a page that excludes it
cannot establish its final status. An endpoint returning only the latest operation
can also lose sight of an accepted ID. Allow for stale reads, then resolve the
original ID separately or surface uncertainty with a recovery action. A later
operation's success cannot settle the first. Refresh status filters when membership changes. A percentage update alone
does not change membership. Give discovery of new list entries a separate refresh policy.
A paused item can be terminal for progress even when other items may enter that filter.

An idle page asks for nothing or for one small summary at a long interval and re-reads on
mount and window focus. If a poll can tolerate delayed updates beyond the first page,
reuse the remaining pages while the first page and summary count are unchanged.
Keep that shortcut out of refreshes that require the complete visible list.

**Why.** A tab left open polls several endpoints every few seconds for data where nothing is
happening, or keeps polling after every task finished: load on the API and its dependencies per
open tab, for nothing.

**Evidence.**

- `7aba539e820` feat: app deployment v2 (#39829) matched the accepted operation
  against `latest_operation` in the publisher. A different terminal ID keeps
  the three-second poll active.
- `5dde35f8cc9` refactor(web): adopt @langgenius/dify-ui/use-timeout in component timers
  (#48345) — the annotation importer now cancels pending polls on unmount. Starting the
  same timer for a second job also cancels the first job's next poll.
- `56b627899eb` fix(knowledge-fs): address low-severity review findings — "polls only while a scan
  is active; when idle only the summary is read, once a minute."
  `d80a16f715c` feat(knowledge-fs): add Tidy review and agent connections over MCP
  (#45514) — the list query also reuses later pages during a focus refresh.
- `e8b9a3c7fae` fix(web): search all New RAG documents and restore scrolling (#44818) —
  retained active task subscriptions and event cursors across partial list refreshes.
- `bde68983de5` fix(web): show 'Task could not be completed' for evaluation runs that failed
  before finishing (#47163) — a stopped run can be retried. A completed run whose every row
  failed cannot.
- `30d7fbbf4cc` fix(web): stop overview snapshot polling once tasks finish and re-enable skipped
  specs (#47127) — read task state when each interval is evaluated. A stopped snapshot needs
  an explicit refresh when a task starts or a new terminal task appears.
- `4d546379219` chore: replace all set interval (#3411) serialised status reads
  but copied a stop flag from state in an effect. #4754 switched document detail
  to a ref, preventing the next read after unmount. A terminal response already
  in flight could still invoke the old callback. The query observer now detaches.
- `762657eeef4` Fix: stop indexing status check when api of status checking failed (#3156)
  — stopped on failed reads. `b98e363a5c0` fix: leave progress page still call indexing-status
  api (#3345) — an interval could outlive the page.
- `a19243068b7` fix(web): fix document detail page status inconsistency with list page
  (#33740) — refreshed the summary while the progress view was mounted. The two views
  use different stopping conditions.
- `d6382f10e74` refactor(web): poll batch indexing status with a query (#47132) — a failed
  fetch can recover on the next tick. A returned job status of `error` stops that item's work.

**Test case.** `web/features/new-rag/tidy/__tests__/page.spec.tsx` › "asks for nothing but the
summary while no scan runs and polls again once one does", "polls a list of several API
pages with one request while its first page is unchanged".
Gap: with polling off, replace one finding on page two without changing the count.
Focus the window and then remount with the same cache. Both reads currently keep
the old second page. Explicit invalidation fetches both pages.
`web/features/new-rag/upgrade/__tests__/knowledge-upgrade-card.browser.spec.tsx`
› "replaces live progress with the completed total and a usable knowledge link after polling settles".
Gap: retry a failed card and return `queued` from the mutation. Compare a read of
`running` followed by `succeeded` with an immediate `succeeded` read. Both cards link
to the destination, but only the first sequence calls the owner's `onSettled` and
`onSucceeded`. Check its tracked job and destination separately from the card.
`web/app/components/app/annotation/batch-add-annotation-modal/__tests__/index.spec.tsx`
› "keeps polling and calls onAdded when the dialog is dismissed while processing".
Gap: submit A, dismiss before upload returns, then reopen and submit B. Return processing
for both jobs and completed on each next read. In either order, only the last job gets
a second read. Check the IDs at completion and unmount with both still pending.
Gap: in the document detail page, submit a one-row CSV and then a
two-row CSV before the first POST returns. In either response order
the page requests only the second job's status and reports two rows.
The import service can save all three. Compare sequential submission
after acknowledging the first result.
`web/features/new-rag/overview/__tests__/page-indexing.browser.spec.tsx` › "stops refreshing
overview sections after the task request fails".
Gap: repeat after loading a running task. A persistent 403 or 404 on the task list currently
keeps the task, statistics and attention requests running. Compare a transient 503 and verify
that a permitted recovery can still restart the dependent views.
`web/features/new-rag/documents/__tests__/page.spec.tsx` › "tracks a filtered-out document
outside loaded task history through retry_wait", "tracks a filtered-out document outside
loaded task history through succeeded".
Gap: in `web/app/components/plugins/plugin-page/plugin-tasks/__tests__/index.spec.tsx`,
move a running task behind 100 completed tasks. Three more polls still request page one
and show 101 cached tasks. Resolve the missing ID separately and verify polling stops.
Returning the completed ID on page one currently stops the poll.
`web/app/components/app/app-publisher/__tests__/state.spec.tsx` ›
"refreshes environments when a selected deployment has succeeded".
Gap: track A. Return B then A, both successful. The publisher refreshes once
after A. With A in progress followed only by B successes, six more intervals
make six more reads, keep A pending and never refresh the list. Check the
same case with `latest_operation` omitted.
Compare the separate deployment list with a cached starting row. Three
further intervals make three requests after a 403 or 404. They make none
after a successful empty list.
`web/app/components/datasets/create/embedding-process/__tests__/use-indexing-status-polling.spec.ts`
› "should continue polling on fetch error", "should treat error and paused as completed
statuses", "should cleanup on unmount".
Gap: in `web/app/components/datasets/documents/detail/embedding/hooks/__tests__/use-embedding-status.spec.tsx`,
unmount before a terminal response, then repeat by switching from indexing A
to already completed B without unmounting. The first case delivers no callback.
The second still fires B's callback even though mounting B alone does not.
`web/app/components/evaluation/components/batch-test-panel/__tests__/history-tab.spec.tsx`
› "labels the run when %s".
Gap: use identical failed-row counts for a failed and a completed run. Open both menus
and verify that only the failed run offers retry.
Gap: in `web/app/components/datasets/documents/detail/__tests__/index.spec.tsx`, count detail
and indexing requests for three intervals after the initial read. Paused stops only the
indexing poll. A null display status keeps the detail poll running but shows Available.
Compare the settled Available state, which stops both.
`web/app/components/datasets/documents/__tests__/index.spec.tsx` › "continues polling
an empty indexing filter so newly queued documents can appear".
Gap: serve one paused document with and without the paused filter. The same five seconds
currently yield three list reads with the filter and one without it. Check the intended
discovery interval separately from the stopping condition for that document.
`web/app/components/datasets/create/embedding-process/__tests__/index.browser.spec.tsx`
› "polls real indexing progress and announces completion without retaining a progress bar".
Gap: return one paused and one failed document, then replace the failure with a
waiting item. Polling correctly stops only in the first case, but the first header
announces “Embedding completed” even though neither document completed.
Gap: Return a persistent 404 for a deleted batch. Assert no further polls while the view stays
mounted. `indexingStatusBatchQueryOptions` currently schedules another poll after 2.5 seconds.
`web/app/components/datasets/documents/create-from-pipeline/processing/embedding-process/__tests__/index.spec.tsx`
› "should handle mixed status documents".
Gap: pair a waiting item with a completed or failed one. The query still polls, but
the summary is blank until processing starts or the last item settles.
Gap: in `web/app/components/datasets/create/website/firecrawl/__tests__/index.spec.tsx`,
pass `failed`, `canceled` and `cancelled` through the API serializer and
generated client schema. Each currently schedules another read like
`pending`. Only `error` stops with an error on the first read.

### DIFY-WEB-06 — Cache effects of a write live in the operation's policy

**Rule.** The operation MUST declare what to refresh after a mutation in its domain policy.
When several policy trees contribute to one branch, pass them separately to
`mergePolicies`. Spread only disjoint branches. A shallow spread can erase an
awaited callback before the duplicate check runs. Test the assembled operation
with the primary read still pending. A background refresh can mask the loss.
Await the primary source (the list or detail the entity is read from) or write the response
into it after `cancelQueries`. Before rebasing a draft, verify that the required read
succeeded. An awaited invalidation can resolve after a failed refresh.
Preserve the result status across adapters. A failed refetch can return the
previous data even when the request still belongs to this editor. Keep editing
blocked until the restored configuration has reached both the cache and the editor.
Leave the rest of the domain to the background fallback. A background read can
still govern the next action. If a successful write may exhaust a limit, report
that success immediately but gate the next dependent write on fresh eligibility.
Keep the next draft editable if the check fails and let the user retry the check.
Declare other domains with `alsoInvalidate`. Invalidate with
`invalidateQueryKeys`, never `client.invalidateQueries` directly, and never `refetch()` by hand
after a write. Call sites pass callbacks to `mutationOptions({...})`; they MUST NOT spread the
options and override a callback, or repeat the invalidation. An optimistic update cancels the
matching reads first and rolls back only the field its own failure owns.
If both layers use `onMutate`, complete policy preparation first. Preserve each layer’s
rollback data even when later preparation fails before dispatch. Other callbacks can start
together. Keep the mutation pending until both finish, including when one rejects.
When the response only acknowledges a write, merge the request into cached data only
if it represents what the server stored. An optional field can reset to a default on
omission. Compare the immediate cache write with an independent read before relying on it.
A mutation response may be complete for a detail view and omit fields owned by a list.
When one operation supplies both ordinary and infinite queries, restrict each direct update
to the cache shape it understands. Preserve unaffected fields and pagination metadata.
Refresh every affected shape the update cannot reconcile, including changes to membership
or ordering. Derive single-item and owner-wide invalidation from the
same generated key as the read. Test both scopes with sibling items and another owner.
After a confirmed deletion, evict the deleted resource's detail and dependent keys. Preserve
unaffected IDs. Determine the scope from the server operation. The last ID in a deletion
URL may identify one relation while the operation removes the entire resource. Count
removed resources in the same units as the list total (DIFY-WEB-10).
If the deleted detail is open, leave it only on success. Suppressing a refetch during
teardown MUST NOT leave the deleted detail fresh for the next subscriber.
A list read started before deletion MUST NOT restore the removed row.
If deletion suspends autosave, track pending attempts per resource through navigation.
Resume only when all fail. A late failure MUST NOT undo a confirmed deletion.
Limit error suppression to the expected dependent request and status.
For asynchronous jobs, distinguish acceptance from the point when the resource changes.
At completion, refresh the affected readers across domains. If items can commit
independently, derive the affected set from their outcomes. A failed batch can
contain a successful installation. One success can justify refreshing the
shared catalog. Restoring disabled tools requires success for each tool’s
own dependency. Verify that unrelated caches
stay fresh and that marking an inactive query stale does not start a request.
When several independent writes feed one refresh, await every individual
write before refreshing. A nested array of promises counts as one
immediate value. A flat list can still finish early on the first rejection.
Keep the error visible after the remaining writes settle (DIFY-WEB-02).
Within one refresh, merge overlapping key groups. Assign one owner per key even across
awaited callbacks. A parent can repeat a read the child just finished. Check the total with both the operation
policy and the domain fallback enabled. Count read attempts on a warm, observed
key separately from completed requests. A cancelled attempt can disappear at the transport
boundary. Preserve the restart of a read that predates the write.
Count that necessary restart separately from later refreshes. Watch
a sibling resource too. A resource-specific policy can narrow its own
refresh while the fallback still reaches every resource in the domain.
Distinguish an imperative result that a caller is awaiting from a speculative read
for a future screen (DIFY-WEB-15). Both can have zero subscribers. Letting a caller
finish MUST NOT make a pre-write snapshot fresh for the next mount.
Scope cancellation as carefully as the cache write. Restarting a query for its
subscribers does not resolve a promise already rejected for an unrelated caller.

**Why.** Call-site invalidation is forgotten on one screen and duplicated on another; a callback
passed the wrong way silently replaces the policy, so the write succeeds and the screen keeps the
old row; an invalidation joins a read that started before the write and keeps the pre-write
response.

**Evidence.**

- `web/service/console/README.md` › Policy ownership, Cache updates after writes.
  See the domain policies in `web/service/console/policies/`.
- `a8746bff308` fix oxlint warnings (#26634) flattened the list of tag
  removals. The old handlers caught individual failures. The current
  tag mutation waits for additions and removals even if one rejects.
- `380b4b3ddc3` fix: refresh list on delete (#178) — a card refreshed a different cache entry
  from the paginated list. The fix targeted the list's own cache. Today the policy owns that
  choice for every caller.
- `1264e7d4f68` fix: use invalid last run (#25911) corrected the key for one node.
  `e8c47ec8ac8` fix: incorrect last run result (#29128) fixed the same mismatch in the
  operation that invalidated all nodes in a workflow.
- `3942e45cab8` fix: update refresh logic for plugin list to avoid redundant request and
  fix model provider list update issue in settings (#14152) — separated the poll interval
  from the catalog refresh after a nonempty batch finished with at least one success.
  `95166806ae7` refactor(web): remove configuration mitt context (#39796)
  passed per-plugin results to the configuration view. The view kept the old
  behaviour of restoring every selected tool after any success.
- `6453fc49735` fix: refresh datasource list after install datasource (#25949) refreshed
  the pipeline catalog. `9088f151d91` fix: invalid data source list in plugin refresh hook
  (#26813) added the separate authorization list for the same installation.
- `15a5317bd3e` fix(web): refresh model provider plugins after updates (#40002) —
  the provider card awaited both the provider catalog and installed model plugins.
  The current action refreshes the catalog itself before invoking the card callback.
- `8414caa4cb9` refactor(web): eliminate circular dependencies in datasets, model-auth,
  and plugins service (#47536) — extracted a shared refresh service. Its installed-plugin
  and tool-catalog groups both include the same built-in tools key.
  `cdc9ea97130` refactor(web): use contract query options for installed
  plugin lookups (#47002) removed a duplicate ID lookup refresh within
  one helper. Uninstall also refreshes that key in the detail header.
- `5768f17caf4` refactor(web): converge legacy workflow and plugin service query hooks
  (#47575) — the plugin policy merges permission inputs on success. The API supplies
  defaults for missing fields in `api/controllers/console/workspace/plugin.py`.
- `ca9738e43ed` fix: preserve agent publication status when renaming (#45949) — merged
  returned fields into roster rows while replacing the detail. Replacing a row had erased
  its publication and reference data.
- `aa15427c703` fix: paginate workspace members and search access permission candidates
  (#47461) — scoped the direct member removal to ordinary queries. The broader refresh
  still covers the infinite candidate list, whose rows live inside `pages`.
- `6ec4738a73c` fix(web): restore row focus after deleting resource access tokens (#46908)
  — deleting through one relation revokes the token. Remove all its rows from matching
  pages and decrement each affected token count once.
- `e61a3548652` fix(web): skip refetching deleted records and translate empty knowledge
  errors (#47467) — excluded matching detail and child queries from domain refreshes
  and evicted those with no observers at deletion time.
- `8e1c259a66c` fix(web): prevent workflow errors after app deletion (#40977) — counted
  pending deletions by app and retained successful IDs for late workflow 404s.
- `5550ec8ebf7` fix(web): redirect after deleting an agent (#40994) — removed the deleted
  agent's detail and composer together and returned to the roster from the success callback.
- `6b6bb591dbc` refactor(web): move shared mutation invalidation into cache policies (#47144)
  — waited for the restored agent's composer before rebasing and grouped question
  deletions by space.
  `7e29f20494c` fix(web): preserve inline agent layout and clarify configure
  ownership (#44534) — shared the delayed Build refresh. Its callback checks
  the generation but the declared result exposes only the data.
  `1843f6dfa8e` refactor(web): split console cache policies by domain and centralize read
  freshness (#47145) — merged domain and freshness defaults by procedure path,
  rejecting a second owner of the same option.
- `17cb5171621` fix(web): keep mutation cache policies when call sites pass callbacks
  (#47143) — sequenced preparation, separated rollback snapshots and awaited both outcomes.
- `a8aa445900c` fix(web): restart pre-write reads when policies invalidate (#47148) —
  cancelled first loads that would otherwise absorb the invalidation.
  `3b85d997f78` refactor(web): deduplicate plugin/trigger normalizers and
  unify query invalidation (#47516) applied that protection to plugin lists,
  tasks and resource access settings.
  `1df903c036d` fix(web): preserve annotation drafts with a positioned dialog
  (#44810) waited for quota on creation. #47148 moved that read to the
  background so a chat action could finish. Continuous entry needs its result.
  `f28697fd68b` feat(web): refresh a mutation's domain after every console write (#47328)
  added a background fallback that leaves unobserved reads running for their callers.
- `82878829527` refactor(web): invalidate queries after writes instead of refetching (#47124).
- `65f87a36120` fix(web): harden webAppQuery mutation policies, invalidation, and scoped keys
  (#47503).
- `482cdf5f65d` refactor(web): leave dataset and knowledge refreshes to the invalidation
  fallback (#47343), `9eb9cefc48b` refactor(web): leave app and agent refreshes to the
  invalidation fallback (#47329), `271dbaf8195` refactor(web): leave platform refreshes to
  the invalidation fallback (#47344) — separated direct writes and reads that block
  the next action from background refreshes. See DIFY-WEB-02 for dependent writes.

**Test case.** `web/service/console/__tests__/mutation-coverage.spec.ts` (fails for a write no
policy, declaration or opt-out covers);
`web/service/console/__tests__/freshness-policies.spec.ts` › "throws when two trees set the same option".
`web/app/components/app/annotation/add-annotation-modal/__tests__/index.spec.tsx`
› "rechecks quota after creation before allowing the next annotation".
Gap: start at 9 of 10, add one and submit a different second item. Two requests
leave the form if the quota refresh is pending or fails. Only one leaves if
10 of 10 arrives first. Check dispatch separately from server acceptance.
Gap: add a second policy setting only `auth.plugin.datasource.list.get` freshness.
Passing it as a separate tree keeps the credential update pending until the list
refreshes. Spreading it over the existing `auth` branch instead passes the coverage
check but reports success while the list still shows the old value.
`web/service/console/__tests__/first-load-invalidation.spec.ts`; lint rules
`dify/no-mutation-policy-bypass` (`packages/tooling/lint/restrictions.ts`) and
`dify/prefer-invalidate-query-keys` (`packages/tooling/lint.config.ts`).
`web/service/console/__tests__/mutation-invalidation.spec.ts` › "leaves an unobserved
read running instead of cancelling it", "does not refetch a deleted record's own queries
and drops the unobserved ones".
`web/features/agent-v2/agent-editor/__tests__/page-draft-actions.spec.tsx` › "shows the
selected version read-only and restores it through the composer action".
Gap: restore a version with the same prompt and temperature 0.8 instead of 0.2.
Exhaust retries on the composer refresh, then let the fallback succeed after the editor
remounts. The cache holds 0.8, yet editing only the prompt autosaves 0.2. Check the
next write as well as the success notice.
`web/features/agent-v2/agent-editor/__tests__/use-agent-configure-build-draft.spec.tsx`
› "returns to the normal draft without a toast when a later refresh finds no build draft".
Gap: also connect `useAgentBuildDraftRefresh`. After a successful read, return
404 or 500. Both currently pass the previous draft to the rebase callback.
`web/service/console/__tests__/knowledge-policies.spec.ts` › "refreshes the golden
question list once after a bulk delete settles".
`web/features/tag-management/__tests__/tag-bindings.spec.tsx` ›
“refreshes Agent tags, lists and the edited detail after both writes settle on partial failure”.
Reject the addition, hold the removal open and check the cache both
before releasing the removal and after the error reaches the caller.
Gap: mount two spaces and fail the last of five deletes in one. The isolated policy
refreshes that space once. With the domain fallback it refreshes twice and the other
space once. Exclude the initial reads from both counts.
`web/service/console/__tests__/apps-policies.spec.ts` › "writes the site switch into every
agent of the app and leaves other agents untouched".
Gap: keep `getAgentAccessAppId` pending for B while toggling A's site. The write selects
cached agents by app but first cancels all agent detail reads. With a subscriber the
cache recovers B's ID, yet the original caller still receives a cancellation.
`web/service/console/__tests__/platform-policies.spec.ts` › "merges partial permission
updates with the cached setting and skips incomplete initial writes".
Gap: replay that partial input with debug permission initially `noone`. The policy retains
`noone` while the refresh is pending. The server stores `everyone`. Current UI callers
supply both fields, so test the partial case directly through the operation.
`web/service/console/client.spec.ts` › "settles the workflow deletion guard after the
initiating observer leaves on success". Gap: detach two observers deleting the same app.
Fail both, then repeat with a success and a failure in either order. Verify the guard
and the handling of that app's workflow 404 after each settlement. Keep a 500 visible.
Gap: detach the last app detail observer just before or just after deletion settles.
Resubscribe immediately using the browser query client. Only the latter order currently
returns the old detail as fresh without a new read.
Gap: prefetch the home page's recent apps, rename one in Studio, then resolve the
pre-write list last. In `web/features/home/home-content/__tests__/home-content.spec.tsx`,
the old name currently wins even over a server snapshot taken after the rename but
before that response arrived. Keep the list observed throughout as a control.
`web/service/console/__tests__/mutation-policies.spec.ts` › "keeps each side on its own
onMutate result when both define onMutate", "keeps a mutation pending until the policy
finishes even when the caller callback rejects".
Gap: supply a caller `onMutate` that rejects after the document status policy archives a row.
The request never starts and the optimistic archive remains. The same policy restores the row
when the request itself fails. Current document callers do not add that second `onMutate`.
`web/service/__tests__/workflow-queries.spec.tsx` › "scopes $resource.kind last-run
invalidation to one node or the whole owner".
`web/app/components/plugins/install-plugin/hooks/__tests__/use-refresh-plugin-list.spec.ts` ›
"keeps strategy caches fresh when a %s plugin changes", "refetches a model list that is on
screen after a model plugin changes".
Gap: observe the populated built-in tools query and refresh a tool plugin once. In
`web/service/plugin-refresh.ts` both groups trigger the request function. The existing
checks on the inactive key pass even when the request starts twice.
`web/app/components/plugins/plugin-detail-panel/detail-header/__tests__/index.spec.tsx`
› "restores the removal confirmation after a failed request and permits retry".
Gap: observe the installed IDs through one successful removal. The reader
starts twice with explicit refreshes and three times with the domain fallback.
`web/__tests__/access-control/resource-pages.spec.tsx` › "persists automatic
inclusion and returns to the first page when it is disabled".
Gap: hold the first user list read during a whitelist write. Release it last.
The policy alone starts one replacement and keeps the new result. With
the domain fallback the target starts again, as do observed lists for
another app and dataset. Check which of those lists the write can change.
`web/app/components/app/configuration/__tests__/configuration-flow.spec.tsx` ›
"updates removed Agent tools after dependency installation succeeds",
"keeps removed Agent tools when dependency installation fails".
Gap: leave both plugins selected. Fail one request and repeat with outcomes
reversed. Both tools currently lose their removed state in either case.
`web/app/components/header/account-setting/model-provider-page/provider-added-card/__tests__/index.spec.tsx`
› "invalidates provider catalogs and installed model plugins after removal through the real menu".
Gap: keep an observer on the populated `modelProviders.get` key. A single removal
currently calls the provider read twice in sequence. Verify one read and continued
invalidation of the installed model list.
`api/tests/unit_tests/repositories/test_resource_access_token_repository.py` ›
`test_delete_relation_removes_token_and_all_relations`,
`web/service/console/client.spec.ts` › "removes every relation for a deleted token from
matching list caches".
`web/service/console/client.spec.ts` › "preserves roster publication and reference data when
renaming an agent with published state %s", "should clear deleted agent queries and declare
tag catalogs and log export results for the fallback".
`web/features/agent-v2/agent-detail/__tests__/navigation.spec.tsx` › "keeps confirmation open
while deleting and returns to the roster only after success", "keeps the current agent open
when deletion fails".
Gap: in `web/service/console/__tests__/workspace-write-policies.spec.ts`, seed ordinary and
infinite member queries. Delete a member, verify the ordinary row disappears and both
queries go stale. Verify the new total and remaining candidates after refresh.
Gap: mount two `usePluginTaskList` readers on a running batch. Complete it, then re-read
its terminal response. Check that the catalog refreshes once for a changed installation
and never for an all-failed batch. Compare one success and one failure reported
separately with the same outcomes under one failed task. For that grouped input,
`PluginTasks` lists the success while `usePluginTaskList` leaves the tool and
model provider caches fresh. Confirm how the daemon reports partial completion.

### DIFY-WEB-07 — Each failure is shown once, by the surface that owns it

**Rule.** Give each actionable failure one owner. The query and mutation caches report eligible
HTTP failures. Verify who handles an unexplained read, a network failure or a call outside the
cache. When a surface presents the failure itself, set `meta: { errorToast: false }` on its
query or mutation and keep the explanation visible where the user acted. For shared keys,
a disabled observer mounting or rendering during a request MUST NOT change who presents its
failure. Query metadata belongs to the shared entry. Resolve the error by
`code` (`describeRequestError` / `useRequestErrorMessage`), preserving actionable detail
allowed by DIFY-EXT-03. Use the caller's fallback for unknown codes. Rethrowing an already
reported error MUST NOT trigger another toast. Keep presentation out of transport options.
Handle cancellation silently. A `queryFn` MUST NOT report errors or set state.
It sees cancellations that never become query errors. Report failures from
the query cache or the query's `error`.
Preserve the original error through nested actions. A draft save made directly and the
same save made during publication MUST follow the same mapping. Check both the inline
alert and the notification host for a single failure.
Scope delayed notifications to the originating screen instance. A dedicated manager shared
by every instance of a feature can still show a previous app's failure in the next app.
Deduplicate repeated polling failures for a bounded interval per query and message. Recovery
or removal ends that interval, even if translations are still loading. Each independent
write needs its own outcome. Report only the stage the caller can confirm.
Obtaining a link and dispatching a click cannot establish that the browser
finished a download. Read the job status even on HTTP 202. An immediate
failure and a later failure need the same outcome in the action and its notification.
When one status can mean either throttling or loss of write access, recheck the capability.
Show the failure on the same task if access holds. Withdraw the action if access is lost.
Preserve confirmed writes when the response contains warnings
or the next read fails. Tell the user what still needs attention. A retry for a failed
refresh MUST NOT repeat a completed write. If a write may have succeeded,
only suppress the failure when the readback can establish the intended result.
A masked field cannot confirm a replacement (DIFY-SEC-12). Preserve the
uncertainty until a version or operation result distinguishes the two values.
When retrying a failed render backed by a query, reset that query error boundary
before retrying the render. Scope recovery to the failed subtree. Another panel
mounting during that retry MUST NOT inherit permission to retry its own failed read.
During server rendering, distinguish expected navigation from a failed read. Translate
a confirmed missing resource into the route's not-found state. Propagate other failures.
If a caller handles an expected status, suppress only its redundant log and preserve
the typed error for that caller. Distinguish a missing reference from a denied read.
When the same status can mean a missing parent or an empty child, require a stable
discriminator before offering the empty state's actions. Preserve that distinction
through the query client. A TanStack Query function MUST return a defined value for
a successful empty read (such as a declared `null`) and propagate the typed failure
for a missing parent. Resolving to `undefined` replaces the original cause.
A cached success MUST NOT silence a later denial in a preflight check.
Keep an error owner through the conversion from a successful read to a write payload.
The HTTP error presenter does not handle local conversion failures.
When opting out of error toasts for a stateful read, verify that the
terminal error view takes precedence over any cached loading state.
Test the next polling interval too (DIFY-WEB-05).
If an optimistic change removes the item that opened a dialog, keep an
error owner until the write settles and any failure is visible (DIFY-UI-06).
Rollback may legitimately leave no original items when newer edits must survive.

**Why.** The same failure appears as two toasts, or as a toast behind a dialog that also shows
it, or — for queries that opted out — as an empty panel with no explanation; generic fallback
text replaces the server's reason (quota, name conflict, model not ready).

**Evidence.**

- `web/docs/toasts.md`.
- `d51900974f5` fix: offset legacy app error toasts below model controls (#40040)
  — routed stream errors to a separate configuration viewport via a module-level manager.
- `a4b2c10fb85` Feat/compliance report download (#14477) — requested a document
  link and announced completion as soon as the anchor click returned.
- `405c39692da` fix: improve archived logs accessibility (#44535) — announced a
  transition from preparing to failed. Its immediate failure test preserved the
  earlier success toast.
- `ec32a3d2c31` refactor(web): share one create-from-template dialog across Studio,
  Home and the template picker (#48111) — the shared handler catches a failed template
  read. Resolving the import source moved outside that check.
- `b816754c065` fix(web): use stable error boundary retry (#41811) — both route
  fallbacks reset query errors before calling the router's retry.
  `d10296bcae6` fix(web): wire QueryErrorResetBoundary and dark-mode tokens into
  ErrorBoundary (#47593) — gave each component boundary its own reset state.
- `c3221f578a4` fix(web): keep error feedback at business boundaries (#45151)
  — retained a workflow variable save error until the editor had checked the
  persisted draft. A lost response can follow a successful model change.
- `660425faae9` fix(web): refine HITL and contact interactions (#47725)
  handed migration confirmation from the node picker to the canvas when the
  picker unmounted. Its visibility still depends on pending work or a legacy node.
- `a5d95213de6` refactor(web): report request errors from the query cache instead of the fetch
  layer (#47220); `38dc09c73d8` refactor(web): remove the silent request option (#47228);
  `61528c0797d` refactor(web): report request errors through one entry point (#47349) —
  marked errors before awaiting translations so a second handler can recognise the failure.
- `2695025ecff` fix(web): give opted-out queries that showed nothing an error state (#47246);
  `830c01f3211` fix(web): show each request failure once where its owner presents it (#47252)
  — kept task failures through the access recheck. Both a plan limit and a revoked
  permission can return 403.
  `6cda00f7e40` refactor(web): state request error ownership in knowledge call
  sites (#47216) delegated failures to the knowledge space shell. Its loading
  branch still runs before the error view for a cached provisioning space.
- `36953d44311` fix(web): report failed marketplace lookups instead of failing silently (#47245);
  `df053963e41` fix(web): report failed editor draft loads and saves (#47247).
- `d4b93ecb3db` fix(web): show the server's message in workflow and app error handlers (#47242);
  `188802b10dc` fix(web): show why a chat answer failed and keep its conversation (#47592).
- `5833d1caaf6` fix(web): show the server's message in account, member, contact and skill
  error handlers (#47249) — retained the original draft-save error for the caller.
  `0863455d8c8` fix(web): show the server's message in knowledge error handlers (#47248)
  — passed the message to the settings form while retaining a separate inline error key.
- `b70ad7d4240` fix(web): show DSL import warning details (#41502) — showed the returned
  warnings on direct completion and after version confirmation. Both paths created an app.
- `4de27bfd359` fix(web): show 404 for unknown marketplace creators (#46596) — mapped
  only the publisher lookup's 404 to a missing profile.
- `752a98cfeb2` feat(web): allow previewing Evaluation before publishing workflows and
  snippets (#47972) — the preview expects an empty result or a missing publication.
  The existing snippet adapter also catches a missing parent.
- `0ed6c7958d5` fix: show deleted external agents as disconnected (#47717) — distinguished
  a missing binding from an unavailable lookup in the Checklist and before publication.
- `bdec67c63a3` fix(web): quiet expected SSR auth and bootstrap control-flow logs (SNP-1312)
  (#47458) — kept the rejection that selects the redirect while skipping the error log.

**Test case.** `web/features/new-rag/tidy/__tests__/page.spec.tsx` › "leaves a failure of a
cancelled confirmation in the dialog, not on the page";
`web/features/new-rag/settings/__tests__/save-error.spec.ts`;
`web/features/agent-v2/agent-editor/__tests__/use-agent-configure-build-draft.spec.tsx` › "stays
silent when resetting the build draft cancels its running refresh".
`web/features/new-rag/space/__tests__/shell.spec.tsx` › "shows a terminal not-found state for a %i response without retrying".
Gap: first return `provisioning`, then persistent 403 or 404. The spinner remains and
another read follows. With 500 the shell repeats the retry sequence without offering
Retry. Check both transitions against `knowledge-spaces` › Show loading and failure states of the workspace.
`web/app/components/workflow/block-selector/__tests__/human-input-migration.browser.spec.tsx`
› "keeps a migration started from a legacy output actionable through a failed save and retry".
Gap: edit the sole migrated node's title while saving, then reject the save.
The edit survives but the dialog and its error disappear. A position change
alone preserves the error and retry. Report the failure even when repeating
the migration would do nothing.
`web/features/agent-v2/agent-editor/__tests__/use-agent-configure-sync.spec.tsx`
› "should show the translated reason when an explicit save fails".
Gap: reject the draft write with `agent_version_conflict_error`. Save translates it.
Publish shows the raw message even though the publication request never runs.
`web/features/new-rag/settings/__tests__/form.spec.tsx`
› "shows the server message when saving fails without a mapped error".
Gap: mount `AppToaster` and fail the name update with `invalid_input`.
The toast shows the server text while the inline alert reports a generic save failure.
`web/app/components/app/configuration/debug/debug-with-single-model/__tests__/index.spec.tsx`
› "shows a transport error through the configuration toast host".
Gap: send in A, unmount its debug view and mount B before the sender rejects.
With the real stream dispatcher, A's error appears in B's configuration viewport
while the global viewport stays clear.
`web/features/new-rag/documents/__tests__/page.spec.tsx` › "keeps a rate-limited interrupt
failure visible once write access is confirmed", "drops an interrupt failure when the
recheck confirms write access was revoked".
`web/app/components/workflow/panel/env-panel/__tests__/index.spec.tsx` ›
"does not report a follower save failure when the server already committed it".
`api/tests/unit_tests/controllers/console/app/test_workflow.py` ›
`test_workflow_response_masks_secret_environment_variables`.
Gap: reject both saves and read back the unchanged draft. For a secret-only
replacement the editor compares two masks, suppresses the panel error and emits
an update. Changing the description too exposes the failed save.
`web/app/components/header/account-menu/__tests__/compliance.spec.tsx` ›
"should trigger download mutation successfully" stubs the download helper.
Gap: use the real helper and cancel the anchor's default action. Repeat with an
empty URL, which skips the click. Both paths still announce “Download Completed.”
`api/tests/unit_tests/services/retention/workflow_run/test_archive_log_service.py` ›
`test_create_download_marks_matching_claim_failed_when_dispatch_fails`.
`web/app/components/header/account-setting/workflow-log-archives-page/__tests__/index.spec.tsx`
› "preserves the existing notification for an immediately $status task ($error)".
Gap: compare successful dispatch with a failed enqueue. Both return HTTP 202.
For the failed task the row offers Retry while the toast says preparation is underway.
`web/app/__tests__/error.spec.tsx` › "retries the $name after resetting query errors".
`web/app/components/base/error-boundary/__tests__/index.browser.spec.tsx` › "isolates
query error resets to the retried ErrorBoundary without leaking to siblings".
Gap: mount B with a cached failure in the same render that retries A. With only a
shared reset boundary, B retries too. The existing test still passes because B
remains in its fallback throughout.
`web/app/__tests__/query-error-toast.spec.ts` › "reports a failing poll once per window and
again after it recovers", "reports every failed write, even with the same message".
Gap: delay `requestErrors` until a failed query succeeds or is removed. The old callback
currently shows the stale failure and suppresses a new failure with the same key and message
within ten seconds.
`web/features/new-rag/upload/__tests__/quota.spec.ts` › "reports document quota lookup
failure without retrying or querying vector usage".
Gap: return a 503 with a message after rerendering `useKnowledgeBatchUpload` during the
lookup on Community. Its disabled features observer clears the opt-out. The cache toasts
and the preflight returns a local failure. Without the rerender only the latter occurs.
`web/features/home/home-content/__tests__/home-content.spec.tsx` ›
"reports a template detail failure without starting an import".
Gap: compare a refused read with a valid Agent detail that lacks both a published
version and a package URL. Only the former shows an error. Both paths must prevent
import and explain the failure once.
`web/features/app-creation/__tests__/use-app-import.spec.tsx` › "shows response warnings and
skips the redirect when asked", "completes a confirmed import with the callbacks given when
it started".
`web/app/components/share/text-generation/hooks/__tests__/use-text-generation-app-state.spec.ts`
› "should keep the saved list and report a failed reload after saving".
`web/app/components/plugins/marketplace/creator-profile/__tests__/data.server.spec.ts` ›
"reports an unknown creator as missing so the page can render its 404", "still fails when
the Marketplace cannot load the creator".
`web/service/console/server.spec.ts` › "does not log expected server control-flow error $code
($status) to console.error", "does not log a %i the caller expects, and still logs it when
it does not", "logs unexpected server errors to console.error".
Gap: in `web/app/components/workflow/hooks/__tests__/use-checklist.spec.tsx`, repeat
"shows $message in the Checklist and blocks publication after an Agent detail $status"
after a successful detail lookup. With cached data, a 404 still shows a disconnected
binding. A 403 blocks publication but the Checklist loses the unavailable warning.
Gap: `api/controllers/console/app/workflow.py` raises 404 for both a missing draft and
a missing last run. Repeat "offers single run for a missing last run without reporting an
error" in `web/app/components/workflow/nodes/_base/components/workflow-panel/last-run/__tests__/index.spec.tsx`
with a missing draft. Both currently offer the action and suppress the error.
`web/app/components/evaluation/__tests__/evaluation-target-workflow-guard.browser.spec.tsx`
› "previews snippet evaluation and links back to the editor before the snippet is published".
Gap: both publication reads preview on `null`. Return a parent 404 instead. The app guard
previews even for `app_not_found`. The snippet query resolves to `undefined`, so the guard
sees a query error and offers a retry. Check the parent and the publication separately.
Gap: no lint rule reports
`meta: { errorToast: false }` on a query whose component renders no error state.

### DIFY-WEB-08 — Search, filter and page on the server, and keep the list on screen meanwhile

**Rule.** A search box or filter over a paginated collection MUST send the term and filter to the
API and page the matches on demand. In a search across sources, send
each source the same term it would receive when selected alone. Strip
only the leading scope marker. The same text inside the term is data.
Debounce typing. Clearing the input cancels any pending
term and takes effect immediately. Retire an in-flight search before
returning for an empty term, even if clearing starts no new request.
Neither its results nor its error may repopulate the picker.
Clearing also retires the last applied term. If the user immediately
types again, keep the cleared view until the next term takes effect.
This applies to local filters as well as server queries.
Do not search just the loaded pages or fetch every page
to find matches. If the target ID is already known, use a keyed lookup so opening its
detail works independently of which pages the user has visited. For a batch of IDs,
verify whether the endpoint returns all visible matches or applies pagination to the subset.
A detail view can contain a second paginated collection. Follow its
own continuation signal and retain the parent ID, filters and order
on every request. If the view is intentionally limited, label the
preview and provide a route to the remaining records.
Bound requests for optional row details too. Batch lookups or load them
on demand. Keep each result tied to its execution and poll only pending
items. Count the initial requests separately from later polls (DIFY-TEST-04).
Give relative date filters stable keys. Resolve the selected period when applying it, using
the calendar and zone the filter promises (DIFY-ARCH-08). Today and month-to-date can
describe the same interval on the first day and different intervals tomorrow. Changing
the host time zone MUST NOT shift an account's selected day. Match the API's precision
and inclusive or exclusive bounds. For a complete day with an exclusive end, send the
next local midnight. Adding 24 hours can cross a clock change.
Check an initial range and a manually selected preset against the same
calendar. When requests carry zone-less dates that the server reads in
the account zone, calculate those dates in that zone before formatting.
Editing one date MUST preserve the other boundary. A custom interval must
agree with both the selected option and the labels on the calendar.

When a nested pane controls visibility, observe a sentinel with stable dimensions against
that pane. Reattach when the pane or sentinel is replaced, even if the query stays
mounted and the pagination flags are unchanged. If a visibility observer batches
several changes to the same target, use the latest entry to decide whether to fetch
another page. To load only on the first visit,
act on any visible entry in the batch and stop observing. For reverse scrolling, use the
actual scroll container to detect the boundary. Choose the cursor from the server's data
order independently of the visual direction. A new search starts at the top of the results.
If a page contains no eligible rows, keep the next page reachable.
Hide a manual paging control only when automatic paging can actually
run. If observation is unavailable, leave a keyboard-accessible way
to request the next page through the same loading and completion checks. Recheck progress
after each successful page even if the sentinel never leaves view.
Drive automatic paging from cursor progress. A fast response can hide the transition
through `isFetching`. A missing or repeated cursor while `has_more` is true means the
read is incomplete. Apply a requested sort before pagination. Check
the boundary between successive pages in both directions. If the control
only sorts the current page, label that scope explicitly.
When a global sort requires every page, defer it until the
collection is complete (DIFY-TEST-04). A bounded preview can
link to the full search with the same filters. Keep that link available even when local
deduplication removes every preview row. Only successful exhaustion can establish an empty result.
For a browsable list, keep the previous rows mounted while loading the next page or filter
result. Scope this placeholder data to the same resource so the input keeps focus and
the list does not flash a skeleton.
Match the full owner path, including resource type and nested run ID, even during an
unfinished page transition. Mark those rows busy until the new result arrives.
In a search menu, keep the input mounted but make the old query's
destinations and commands inactive as soon as the search changes.
A busy indicator alone leaves stale options actionable. Check ArrowDown
and Enter during the debounce, during the request and after the response.
Apply the same check to local commands that debounce their arguments.
Cancel queued paging work for the old
filter and never fetch another page from placeholder rows. If changing the filter clears
selection, a pending result MUST NOT let “Select all” repopulate it with rows from the
previous filter. Preserve intended cross-page selection within a filter (DIFY-WEB-03).
Derive snippets, highlights and
empty messages from the query that produced the displayed result. When a filter
collapses, clear its effect or keep the active constraint visible and removable.
An empty placeholder
MUST NOT announce that the new search found no matches. Clearing the last filter MUST
also wait for an unfiltered result before offering first-use actions or explaining how to
request access. On a transient page failure, keep loaded rows and
selections. After retries are exhausted, suspend automatic paging until the user retries.
A still-visible sentinel can otherwise restart the failed request indefinitely.
Retry the failed operation. An append resumes at its failed page. A failed
refresh of the same page may need to rebuild the sequence from page one.
If a later page or capability check denies access to the collection, hide previous rows
and actions immediately. Do not present a denial as an empty result or invite a retry.

**Why.** Client-side search only looks at the pages already loaded: an item on page 21 cannot be
found. Replacing the list with a skeleton unmounts the search field. Checking only the first
entry in a batch can miss a visit or trigger a fetch after the user has scrolled away.
Using the wrong end of the list as a cursor keeps fetching rows the user has already seen.

**Evidence.**

- `96f7e3fee55` feat(web): add End User Auth flows (SNP-910) (#47264) chained pages
  to filter starred apps and sort personal apps. Only the personal list treated
  a repeated cursor with more data as a failed read.
- `11bb82c731f` fix(web): align agent roster card interactions (#41436) mapped
  next-page failure and refresh failure to different retry callbacks in the same footer.
- `9ef22843684` fix(web): use links in the document navigation menu (#44694)
  moved loading into the list and withheld links while the typed and
  requested keywords differed or the new query was pending.
- `d0462275870` feat: Refactor the GotoAnything component, add plugin search
  (#23516) also restored the term for global app searches. In #23459 on
  `feat-node-search`, the app action read its second argument. Only a scoped
  search supplied it. #23687 kept successful results when a peer failed.
- `798a238e633` fix(web): align goto anything autocomplete behavior (#41258)
  — isolated remote results by scope but kept the previous choices during a
  search in the same scope. A command submenu also retains its previous choices.
- `e8b9a3c7fae` fix(web): search all New RAG documents and restore scrolling (#44818) — the
  client-side filter atom was removed; the list query takes `{ search, filter }`.
- `d2f05511708` Fix plugin detail panel not show when installed plugins more than 100 (#26405)
  — requested the selected provider’s installation by plugin ID. The page had searched only
  the loaded installations.
- `84f3c410c4e` fix(datasets): update empty state handling and permissions messaging
  (#39360) — separated a first visit without creation rights from a filtered empty result.
- `642ad2fffee` fix(web): align workspace switcher states and semantics (#41713)
  — announced empty matches. Closing the search disclosure leaves the filter active.
- `3ba0e701383` fix(agent): show permission denial in External Agents roster (#47690)
  — a list or capability 403 superseded even a previously loaded page.
- `33990426c13` fix: add ids in FetchDatasetsParams (#13459) — exposed the ID filter.
  In `api/services/knowledge/datasets/adapters.py`, the ordinary ID lookup returns all
  visible matches, while `for_selection` still pages the filtered set.
- `a0bd15245ac` Fix/app logs today filter (#689) moved the start to
  midnight. The machine and the account can reach midnight on different
  dates. A browser-local boundary alone cannot identify the account day.
- `218380ba43d` fix:end of day (#7426) — moved the end of the Overview filter to the
  end of today. Formatting to the minute sends 23:59. The statistics query excludes it.
  `2c62a77cf47` Chore: change query log time range (#28052) — added separate
  date controls. A custom edit sent the raw calendar values while the preset
  calculated the beginning and end of each day.
- `ca6efd73f3c` fix: date filter key not unique (#10645) — separated preset IDs from day
  counts. `0efd3c1cc09` fix(web): compute log period starts from the current date (#45360)
  — moved the clock read from initialisation to selection so an open page can cross midnight.
- `c18ea799b84` fix(dify-ui-docs): stop search results from flickering while typing (#47815)
  — kept the resolved query with its results while the input advanced.
- `90a6b8c998a` refactor(web): simplify debounced filter state (#40951)
  bypassed the delayed value for an empty field. Typing again before
  the timer expired made the previous term active again.
- `05eaef84bbb` fix: cancel marketplace debounced search when clear search keywords (#16614) —
  cancelled the timer so a cleared search could not reapply the old term.
- `58b8fc21d4f` fix(plugin): align local install modal spacing (#36689)
  also changed the async combobox examples. Clearing the single picker
  returned before cancelling the old lookup. The multiple picker cancelled
  first. #47754 removed the stories.
- `c9e3c8b38d7` fix: dataset pagination state keeps resetting when filters changed (#15268)
  — replaced the scroll handler when its pagination callback changed and cancelled queued work.
- `2275abae62b` fix(web): load paged lists only when they scroll near the end (#47869) —
  reset the results viewport for new searches and retained a sentinel when local eligibility
  checks removed the entire first page.
- `bfd5636bf08` fix(web): hide installed plugins from workflow marketplace selectors
  (#43191) — filtered installed IDs from loaded pages. The datasource selector ties its
  full-search link to the presence of a remaining match.
- `5dfd83e9abd` feat: optimize integrations initial loading (#40118)
  switched category lists to automatic paging. The panel hides the
  button even when the observer cannot start. When it can start, the
  callback checks only the first entry in a batch.
- `76c33f30cd4` fix(web): observe the tool catalog within its scroll container (#47350) — used
  the enclosing pane as the observer root and kept a one-pixel marker from shrinking.
- `bc56e758b89` fix(web): use the latest infinite-scroll intersection (#47890) — checked the
  sentinel's final visibility before paging. `17148be3da1` fix(web): handle batched marketplace
  visibility entries (#48047) — activated the catalog even when a hidden entry preceded the visit.
- `7f40f178ed0` fix(app-log): fetching messages correctly when scrolling message list (#31655)
  — handled negative offsets on the reversed history container and paged from the first
  answer in chronological order.
- `7bcfd26e1cd` fix(web): stop re-requesting a failed knowledge space page until retried
  (#47103) — checked the next-page error before fetching again on scroll.
- `aa15427c703` fix: paginate workspace members and search access permission candidates (#47461).
  `3ff7599c4fe` refactor(web): remove the access-control service hooks (#48095) — kept
  the server's pagination metadata when filtering candidates without a usable identity.
- `1b3e8e9943f` chore(agent-v2): sync daily changes (#38298) added
  the Agent log drawer. The conversation table can page, but the
  drawer reads only the first 100 messages in ascending order.
- `42bde2e983e` feat(tracing): configure Agent tracing and link workflow runs
  to traces (#44186) — attached a trace query to every answer. A
  `not_collected` response hides the row after the lookup.
- `a0adc7fafc8` fix(web): keep Chatflow log search focused while typing (#46805);
  `f22f3b4e985` perf(web): keep previous list data across pagination and filter transitions
  (#47594) — matched the resource and query type before retaining rows and withheld the
  empty state until the new search resolved.
- `b110a7dd748` fix(web): use keepPreviousDataForKey for entity-scoped queries (#48027)
  — scoped evaluation run details by target type, target ID and run ID, allowing page changes.

**Test case.** `web/app/components/datasets/documents/__tests__/index.spec.tsx` › "clears
document selection and resets the bookmarked page when the search changes", "keeps page 1
documents visible with aria-busy while page 2 is pending".
`web/app/components/evaluation/__tests__/queries.spec.tsx` › "keeps the previous page while
another page of the same run loads". Gap: while page two is pending, switch from an app
to an agent with identical target and run IDs. Page one must disappear immediately.
Removing the target type from the placeholder key alone still passes the existing suite.
`web/features/agent-v2/agent-detail/logs/__tests__/page.spec.tsx` ›
“should open chatbot-style log detail drawer with generated messages contract when a row is clicked”.
`web/app/components/plugins/plugin-page/__tests__/plugins-panel.spec.tsx`
› "loads another integration page once per intersection and announces pagination without replacing the status".
Gap: return 30 tools and one more page. Without `IntersectionObserver`,
the last tool is unreachable. With it, send hidden then visible in one
callback and reverse the order. Only the latter currently loads page two.
Gap: open a conversation with 100 messages and then one with 101.
Reach the newest answer and verify the second request carries the
same conversation and source. The drawer currently stops at 100
even when the API reports another page.
`web/features/agent-v2/agent-detail/logs/__tests__/log-tracing.spec.tsx`
› "keeps each %s message trace attached to its real execution".
Gap: with 1, 10 and 100 messages the drawer issues 1, 10 and 100 separate
trace reads even when none were collected. Check a bounded initial count,
then mix pending and finished traces and verify each link after polling.
`web/app/components/tools/labels/__tests__/selector.browser.spec.tsx` ›
"filters the real tag catalog, reports no matches, and restores choices when cleared".
Gap: wait for `rag` results, clear the field and immediately type
`agent`. Both choices return on clear. The selector currently goes
back to showing only `rag` before the new filter takes effect.
Gap: search for Reference in a list with Guide and Reference. Select all
during the debounce or while the rows are busy. Wait until only Reference
remains before disabling the selection. In both cases the classic list
sends both IDs and the console route disables both documents. Selecting
all after the result arrives disables only Reference. Verify by reading
the unfiltered data after the write.
`web/features/new-rag/documents/__tests__/page.spec.tsx` › "finds a document beyond
twenty unfiltered pages and clears an exhausted search", "clears search immediately and cancels
the pending server search".
Repeat after dispatch. Release the filtered response after clearing
and check that both matching and nonmatching rows remain. Repeat with
a late failure and verify that no obsolete alert appears.
Gap: in "disables selected documents through the bulk availability API",
delay an empty search result. Select all and disable while the table is
busy. Both previous IDs reach the mutation before the empty result arrives.
`packages/dify-ui-docs/src/ui/__tests__/search.spec.tsx` › "keeps the shown results while a
refined query resolves and clears from the keyboard".
Gap: delay the next response after a search with no matches. Verify the message still names
the previous term while the input shows the new one.
`web/app/components/app/log/__tests__/index.spec.tsx` › "keeps a typed Chatflow search focused and
requests the first page once the keyword settles", "does not retain previous app logs when
switching to another appId", "keeps page 1 chat logs in the DOM without skeleton flash while
page 2 is pending".
`web/app/components/app/log/__tests__/list.spec.tsx` › "loads older messages at the top using
the oldest answer as the pagination cursor".
`web/app/components/datasets/hit-testing/__tests__/index.spec.tsx` ›
"requests the next records page through pagination".
Gap: create twelve records on distinct days. Request ascending time
and combine both pages. The table announces ascending order, but
days 3–12 precede days 1–2. The API still pages newest first.
`web/app/components/end-user/my-apps/__tests__/index.spec.tsx` ›
"consumes all cursor pages before applying name sorting and opens actual Webapps".
Gap: compare three pages of 100 rows with immediate and delayed responses.
In the unit fixture, an immediate second response left the query idle with
another page due. With a delay, the list completed but passed 900 rows to
the sorter across renders before showing 300. Check both progress and work.
`web/app/components/explore/published-apps/__tests__/index.browser.spec.tsx` ›
"loads subsequent installed-app pages before showing all starred applications".
Gap: omit or repeat the cursor on page two with more data and no stars so far.
The starred view currently announces no results.
`web/app/components/workflow/nodes/knowledge-retrieval-v2/components/__tests__/add-knowledge-space.browser.spec.tsx`
› "retains the loaded page and its selection while retrying the failed next page".
`web/features/agent-v2/roster/components/__tests__/agent-roster-list.spec.tsx` ›
"preserves loaded cards and exposes a retry action when the next page fails".
Gap: keep the parent query real. Fail page two during append and during refresh
of two loaded pages. Retry should request page two alone and pages one and two,
respectively. A supplied callback cannot check that distinction.
`web/features/agent-v2/roster/__tests__/external-roster.browser.spec.tsx` ›
"hides previously loaded agents when a later page is forbidden".
`web/app/components/integrations/__tests__/tool-provider-list.spec.tsx` › "loads an installed
plugin detail and closes it without losing the catalog".
`web/app/components/datasets/common/document-picker/__tests__/document-pickers.browser.spec.tsx`
› "shows only settled search results while keeping native keyboard focus in the menu",
"announces a failed search and retries without closing the menu".
`web/app/components/goto-anything/__tests__/index.spec.tsx` ›
"preserves results until the next response replaces them, then announces an empty result",
"keeps page choices visible while a new argument is being debounced",
"turns a typed scope prefix into a token and sends only the term to that provider".
Gap: compare the outgoing app queries for `research` and `@app research`.
Repeat with `@app research @app`. Keep the trailing marker in the term.
Fail the dataset lookup during global search and select the matching app.
Gap: refine `stable` to `stable next`. ArrowDown then Enter opens the old app
both before dispatch and while waiting. After the response it opens the new app.
In the theme submenu the same keys persist the dark theme while `unknown`
is debouncing. Once settled the same argument offers no choices.
`web/app/components/datasets/list/__tests__/index.spec.tsx` › "does not paginate stale results
while changed filters are pending".
Gap: clear the last creator filter after an empty result. Delay an unfiltered page with
one row. The live region stays silent, but the page briefly invites creation or says
there is no accessible knowledge, depending on creation rights.
`web/app/components/main-nav/components/__tests__/workspace-card.spec.tsx`
› "announces an empty workspace search result".
Gap: collapse search after matching one workspace, then after matching none. The
subset or empty message remains with no filter indication. Reopen and clear to
restore the full list.
`web/app/components/tools/marketplace/__tests__/builtin-marketplace-panel.browser.spec.tsx` ›
"loads marketplace tools when native scrolling reveals the catalog".
`web/app/components/app/log/__tests__/index.spec.tsx` › "should start each period on the
current date after the page stays open past midnight".
Gap: in `web/features/new-rag/overview/__tests__/page-activity.browser.spec.tsx` ›
"applies member and date filters to activity requests", mount at 23:59 and first open
activity at 00:01. The Today label still sends yesterday’s `from_at` and `to_at`.
`web/app/components/app/log/__tests__/log-filters.spec.ts` › "uses the account day and calendar
month for Conversation and Completion", "includes the full selected custom day in the account
timezone".
Gap: run the two filter tests with both `TZ=UTC` and `TZ=America/New_York`. In the second
process, the Shanghai month starts at 01:00 and the selected Los Angeles date of March 8,
2026 becomes March 7.
`api/tests/unit_tests/repositories/test_app_statistic_query_repository.py` ›
`test_app_statistic_repository_maps_results_and_preserves_query_scope`.
Gap: use the Today filter from `web/app/components/app/overview/app-chart-utils.ts`.
At 02:00 UTC on March 1, 2026, run the Cloud overview in Los Angeles
with a UTC account. The chart requests February 28 while the log filter
requests March 1. Repeat in Shanghai at 16:00 UTC. The chart now requests
March 2. Compare the actual message IDs or counts for each day.
Messages at 23:58:59, 23:59:00, 23:59:59 and the next midnight currently count as one
for that day. The next midnight as the exclusive end counts three.
`web/app/components/app/monitoring/__tests__/date-range-picker.spec.tsx` ›
"limits monitoring ranges to 30 days and updates only the selected endpoint".
Gap: mount it through `web/app/(console)/app/[appId]/overview/time-range-picker/index.tsx`.
At 12:34, move just the start back four days. The outgoing end changes from
23:59 to 12:34. Set the end to the same day as the start. Both bounds now
read 00:00 and a message at 10:00 disappears. The trigger reads Custom
but Today still has `aria-selected="true"`.
`api/tests/unit_tests/services/knowledge/datasets/test_adapters.py` ›
`test_list_visibility_restricts_even_requested_ids`. Also check 29 visible IDs with a
page size of 20 in both modes. Expect all 29 for the lookup and 20 with more for selection.
`web/app/components/workflow/block-selector/snippets/__tests__/index.browser.spec.tsx` ›
"starts a new search from the top instead of loading pages under the old scroll position".
`web/app/components/app/configuration/dataset-config/select-dataset/__tests__/index.browser.spec.tsx`
› "keeps loading when the first page has no selectable knowledge".
Gap: fail the first page or the page after an entirely filtered one. Both currently offer
to create knowledge as if the list were empty. The next-page test expects that empty state.
Check that failure is distinct from exhaustion and that retry keeps the selection.
`web/app/components/app/app-access-control/__tests__/add-member-or-group-pop.spec.tsx`
› "should list only candidates with a usable identity".
Gap: in `web/app/components/app/app-access-control/__tests__/group-picker-layout.browser.spec.tsx`,
return groups without names on two full pages before one valid group. The first filtered
page triggers the second. The picker then shows no results with no scroll range and
never requests the third. Also load two full pages of valid groups, close the
popover and reopen it without unmounting the picker. Cached groups remain
selectable during refresh (DIFY-WEB-14). After both pages refresh, scrolling
to the bottom misses page three. Tracking the replacement sentinel restores
pagination independently of candidate freshness.
`web/app/components/datasets/documents/create-from-pipeline/data-source/online-drive/file-list/__tests__/index.spec.tsx`
› "clears an unmatched drive search from the empty-result action".
Gap: provide 30 rows and a second page. Search for a name only on page
two, clear the empty result and scroll to the bottom. The replacement
sentinel enters view but the page cursor stays empty. Compare a search
that keeps the list mounted.
`web/app/components/workflow/block-selector/__tests__/data-sources.spec.tsx` ›
"shows installed datasources once and keeps other marketplace results available".
Gap: put 40 installed matches on page one and a new plugin on page two. The selector
shows the new plugin with both pages cached. Starting cold, it neither fetches page two
nor offers the matching Marketplace search link.
Gap: search for the 101st installation in the auto-update picker with a cold cache and
again with both pages cached. `tool-picker.tsx` filters only loaded rows.
Gap: deliver visible then hidden and the reverse for one target in a single callback.
`datasets.tsx` and `plugins-panel-results.tsx` still page on the first entry. Expect paging
only for the second sequence and one-time catalog activation for either.

### DIFY-WEB-09 — View state lives in the URL

**Rule.** The tab, filter, page and cursor a list shows are URL state (`nuqs`, with a literal
parser over the registry of allowed values), so a link reproduces the view and an unknown value
falls back to the default; several links to the same view share one parser definition. Where the
API pages forward only, "Back" is the trail of cursors already passed, kept in memory; a view
opened from a link has no trail and its Back leads to the first page. Changing tab or filter
resets cursor and page. "Next" is disabled while placeholder data of the previous page is shown.
For a detail that opens over a list, specify which actions add history entries. If Back
should close the detail, push its ID when opening. If Back after explicit dismissal should
skip the dismissed detail, replace the entry when clearing its ID. Preserve unrelated filters.
If dismissal needs to suppress a dialog until the URL catches up, scope the
suppression to that transition. A later link MUST work on the same mounted list,
including a fresh link to the same item after the parameter has cleared.
For live search, keep input immediate. Rate-limit URL writes and data
requests independently. A delayed URL write can still expose every
keystroke to a query. Count both operations on a burst and on clear,
including secondary lists that share the same search.
Finish delayed filter writes before adding the destination to history. If navigation
waits for that flush, only the current intent from the still-mounted owner may
navigate. A shared flush can wake several waiting links.
When renaming a destination, test the complete link produced by the previous
version. If old links remain supported, normalize them before validating the
current registry. Emit only the canonical form. Document deliberate retirements.
Resolve mutually exclusive URL parameters once. If both occur, reject the combination
or choose one target for the redirect, data lookup and rendered action.
A valid explicit URL value MUST take precedence over a remembered default. When fields
identify one event, choose the source once for the entire group. A new campaign with no
slug MUST NOT inherit the previous campaign's slug. Read and write shared
browser preferences through their owning storage module. When replacing a storage
helper, preserve the existing key, encoding and meaning of a missing value, or migrate
them explicitly. Persist the user's choice, never a
temporary adjustment imposed by the viewport. A resize key that cannot move the handle
at a temporary limit MUST NOT save that limit as the preferred size.
A shared default may seed a tab's selection
once per user and deployment. An explicit empty selection still belongs to the tab. Preserve
the live selection if persistence fails and ignore unreadable defaults.

**Why.** A shared link can show the recipient's previous selection. Back from a later page can
jump to the start, and a double click on Next during a transition can skip a page. Shrinking a
window can permanently replace the width the user chose.

**Evidence.**

- `56b627899eb` — "Back returns to the previous page of handled findings and scans."
- `b5599b29459` fix: prevent panel width localStorage pollution during viewport compression
  (#22745) (#22747) — saved widths only on user resize.
  `a233b2f53a1` fix: make panel and node resizing keyboard accessible (#41963)
  separated automatic height compression from key presses. Even a clamped key calls the writer.
- `5e336c47fda` feat: marketplace and oauth fixes (#35509) removed only
  the selected template from the URL on close. A separate flag remembered
  dismissal for the lifetime of the list and suppressed later links.
- `f816ae2e958` fix: handle integration marketplace install callbacks (#38236) —
  preserved package and bundle parameters through the redirect. The lookup chooses
  a package first while the dialog chooses a bundle whenever its parameter is present.
- `8225f985658` fix(web): use nuqs for log conversation url state (#34820) — preserved
  the log page while pushing a conversation ID on open and replacing it on close.
- `5a7a9552105` fix: prioritize URL conversation_id over localStorage in embedded chatbot
  (#35519) — a remembered conversation had overridden the one named by the link.
- `35eeb743d17` fix(web): capture blog UTM/slug attribution reliably under CSP (#38022)
  and `063e390c5d7` fix(web): preserve attribution from auth redirect (#38583) —
  captured campaign fields before sign-in, including from a same-origin redirect.
- `ecd6cbaee67` Fix/use embedded chatbot with no track mode (#582) — supplied in-memory
  storage when browser access threw. A readable store can still reject writes.
- `84e348c52be` fix: prevent cross-tab chat conversation switching (#40709) — separated
  the shared last conversation from this tab's active one, including New Chat.
- `e530e847724` refactor(web): migrate NOTE_SHOW_AUTHOR_STORAGE_KEY to
  useLocalStorage/useSetLocalStorage (#36915) kept the raw string on both
  sides. JSON encoding the string adds quotes and changes the next note's default.
- `9eca75c7fcc` refactor(web): migrate shared localStorage to createLocalStorageState (#37408)
  — collected each preference's key and format in a module shared by its readers and writers.
- `4573aaa7170` fix(web): polish onboarding main nav and preferences tab (#37844)
  kept `language` readable while emitting `preferences`. The later URL migration
  changed both the parameter names and the accepted values.
- `59dab7deac1` refactor(apps): simplify query state and debounce URL
  writes (#36043) used the immediate keyword for the field and a
  delayed value for the request. The URL parser applied its own delay.
- `6a2da8a7d53` refactor(web): share nuqs contracts for navigation links (#46937).
  `7106ba8a5a9` fix(web): preserve Studio list filters across navigation (#44429)
  stored a return URL per workspace and list and flushed pending edits on departure.
- `web/docs/test.md` › Dify Test Setup (use `web/test/nuqs-testing.tsx` and assert URL updates).

**Test case.** `web/features/new-rag/tidy/__tests__/page.spec.tsx` › "goes back one page of
handled findings at a time", "goes back to the first page from a linked page, whose earlier pages
it cannot know".
`web/app/components/apps/__tests__/list-navigation.spec.tsx` › "finishes pending URL writes before navigating to the editor".
`web/app/components/apps/__tests__/list.spec.tsx` ›
"clears search in the URL and restores the unfiltered catalog".
Gap: type four characters within the delay. Check each character in
the field, one final URL write and one request per list. Repeat
with a clear before the deadline. No request may use a discarded prefix.
`web/app/components/integrations/__tests__/page.spec.tsx` › "waits for permission before
opening the installer from a marketplace URL when allowed".
`web/app/components/header/account-setting/__tests__/settings-modal.spec.tsx` ›
"opens preferences from the URL control, switches real pages, and closes with shallow replace updates".
Gap: pin the migration policy for `?action=showSettings&tab=language` and the
same link with `tab=preferences`. Neither opens the current settings modal.
`?settings=preferences` does, while `?settings=language` is ignored.
Gap: use a trigger link with `package-ids`, then one with `bundle-info` for a one-item
bundle. Each opens an actionable dialog. With both present the installer reads only
the package and displays a zero-item bundle with installation disabled.
Gap: with the snippet filter hook, activate two destinations before the queued
URL update runs. One URL write currently issues two router pushes. Unmounting
the list before the flush also leaves the pending push active.
`web/app/components/apps/__tests__/index.spec.tsx` › "imports a real marketplace
download, retains attribution, and removes only its URL parameter".
Gap: cancel template A, apply the replacement URL and open B without remounting.
B currently stays closed even though a fresh mount with the same URL opens it.
Repeat with A after the URL has cleared.
`web/app/components/app/log/__tests__/list.spec.tsx` › "opens a conversation with push
navigation while preserving the page", "restores focus to the entry and refreshes after
closing a conversation opened by %s".
`web/app/components/base/chat/embedded-chatbot/__tests__/hooks.spec.tsx` › "should prioritize
URL conversation_id over localStorage".
`web/app/components/base/chat/chat-with-history/__tests__/hooks.spec.tsx` › "should ignore
last conversation updates from another tab", "should preserve a new chat selection in
the current tab".
Gap: in the embedded hook select B from A, then deliver a shared update to C. Denying
session storage currently fetches C. Rejecting only the session write leaves A active
while the shared value says B. Verify that B stays active in both cases and that invalid
JSON in either store cannot prevent loading an explicit URL conversation.
`web/app/components/__tests__/external-attribution-recorder.spec.tsx` › "overwrites
a stale utm_info cookie with the latest campaign params".
Gap: keep `web/utils/create-app-tracking.ts` real. Seed a cookie with an old slug.
Supply only a new source, directly and through a same-origin redirect. The replacement
cookie omits the slug, but the session and the `create_app` event still include the old one.
`web/app/components/detail-sidebar/__tests__/index.browser.spec.tsx` › "uses the real compact
viewport without overwriting the desktop preference".
`web/app/components/workflow/nodes/_base/components/workflow-panel/__tests__/index.spec.tsx`
› "compresses the panel when preview space grows without overwriting the preferred width".
`web/app/components/workflow/variable-inspect/__tests__/index.spec.tsx`
› "constrains its height after the canvas shrinks without replacing the saved preference".
Gap: shrink the height from 440 to 240, press Up at the new maximum, then remount
on the original canvas. The panel loads at 240. Skipping that key restores 440.
`web/app/components/workflow/note-node/__tests__/index.spec.tsx` › "hides the author and
remembers the preference for new notes" checks the write. In
`web/app/components/workflow/operator/__tests__/control.spec.tsx` › "creates a note
candidate attributed to the current user", also seed the old raw value `false`.
Create a note, change the preference and create another. Check the author visibility
of both candidates, including when the operator stays mounted.
`packages/tooling/lint/restrictions.ts` restricts direct `localStorage` access.

### DIFY-WEB-10 — A count and the list beside it describe the same set

**Rule.** When a tab, badge or filter shows a count, every item it counts MUST be reachable in
the list under that tab or filter. Presentation may link related items but MUST NOT fold one item
into another so that it disappears from its own section. Every value the API can filter by is
offered. Compare the complete option set with the generated request schema.
Check that a local “All” choice clears the filter and every other choice sends
its wire value across locales. Search MUST preserve active category and eligibility
filters. Include the name displayed when the requested translation is missing (DIFY-UI-08).
When only child labels match, show just the matching children in each group.
A match on the group itself may include all eligible children.
When a list merges multiple sources, count the same distinct items after merging. A timing
map may omit failed runs that the details still show. Define membership separately from
related activity. Mention counts, reply counts and the number of distinct participants
measure different things. Use the same membership rule before and after a refresh.
When an export promises the preview's filters, resolve relative time once. Reuse the
same absolute bounds at submission or refresh the preview before confirmation.
Underlying records may change even with identical bounds.
For online people, group active sessions by account before applying the display
limit. Keep each session available for routing and cleanup. A person leaves
the list when their last session ends.
In a hierarchy, count items of the named kind. Grouping files into directories
changes the number of rows in the tree but leaves the file count unchanged.
Keep source identities separate when an author and a category share a label.
Where the tree promises provider order, derive it before grouping the flat list by initial.
If pagination promotes children to visible roots, compute the position, count
and both navigation targets from the resulting ordered group. Two children
can have different missing parents and still appear in the same group.
For totals, define how missing measurements affect the contributing set. A day with
known tokens can have an unknown price. Apply the same policy in the sum, tooltip
and visibility check. Label a partial total or show that it is unavailable.

**Why.** The user sees "1" and an empty list, or an item in a state the UI has no filter for can
never be found again.

**Evidence.**

- `534cd0a00e1` fix(web): align the log export dialogs with the updated design (#47819)
  — kept the Agent preview anchored to dialog open but recalculated the interval at
  submit. The new shared session carried forward this difference from #46799.
- `e94b323e6c9` fix: use English as the default i18n language (#2663) — made fallback
  model labels searchable when a provider omitted the requested language.
- `3bc4dc58d70` fix: search model not work as expected (#11225) — filtered the models
  within each provider before dropping empty groups. `c7c3296572b` fix: MCP search results
  include only MCP providers (#36871) — kept the type check when a search term was present.
- `699489b95f0` fix(web): localize workflow statuses across logs and run details
  (#42699) made scheduled, running and paused runs selectable under their
  translated labels. The request already accepted all three.
- `b95d3131289` refactor(web): improve workflow block selector (#39377) — distinguished
  author and category groups but built the tree from the flat view's letter buckets.
- `01567efb734` fix(tidy): keep the overlap card when a pair also has conflicts — folding one item
  into another "made it vanish from the list while the kind filter still counted it".
- `aa15427c703` — the members page keeps the workspace total while paging.
- `0900748cf26` fix: exclude mention-only users from workflow comment participants
  (#46916) — removed mentioned users from both the local participant preview and the
  persisted summary. A mentioned user joins by replying. The mention count stays unchanged.
- `a073e54d415` fix(dify-ui): draw avatar group separators inside the avatar size
  (#46941) — moved deduplication into the app card. The workflow header consumes
  the room's sessions directly.
- `0257f20b487` fix(openapi): exclude directories from skill import file counts (#45393)
  — counted file entries on both create and overwrite, matching the skill tree.
- `f549d53b682` fix: sum costs return error value on overview page (#12534) — used
  decimal addition. This still requires deciding which inputs are valid amounts.
- `7a81e720d44` fix: iteration node cannot be viewed(#27759) (#27786) — included failures
  missing from the duration map and counted a failed iteration only once across sources.

**Test case.** `web/features/new-rag/tidy/__tests__/kinds.spec.ts` › "offers every status the API
can filter by, outdated decisions included".
`web/app/components/app/workflow-log/__tests__/filter.browser.spec.tsx` ›
"selects and clears %s while retaining the keyword and period".
Gap: removing `stopped` still passes that suite. Compare the options with
`zGetAppsByAppIdWorkflowAppLogsQuery.shape.status` and check the serialized filters.
`web/features/agent-v2/agent-detail/logs/__tests__/page.browser.spec.tsx`
› "keeps identities selectable after narrowing the list and exports both selected types".
Gap: advance the clock three minutes after the seven-day preview. Both submitted bounds
shift. Put a message just inside the old start and another just beyond the old end.
Compare message IDs in the two CSVs. Both can contain one row and share no messages.
`web/app/components/header/account-setting/members-page/__tests__/index.spec.tsx` › "loads the
next page while keeping the workspace total".
`web/app/components/header/account-setting/model-provider-page/model-selector/__tests__/popup.spec.tsx`
› "filters by %s without exposing unrelated providers or models", "keeps scope requirements
when a search matches the provider: %j", "searches and renders fallback labels when the
locale is unavailable". Gap: use an unrelated model ID. Searching for “writer” still
finds the test model by ID even if the index drops every translated model label.
`web/app/components/integrations/__tests__/tool-provider-list.spec.tsx` › "matches localized
labels within the category and restores the list when search is cleared".
`web/app/components/workflow/run/iteration-log/__tests__/iteration-log-trigger.spec.tsx` ›
"should reconstruct structured iteration groups from execution metadata and include failed
missing details".
`api/tests/unit_tests/repositories/app/test_workflow_comment_repository.py` ›
`test_list_comments_resolves_accounts_and_participants`,
`web/app/components/workflow/comment/__tests__/participants.spec.ts` › "lists the author
first, then each other participant once".
`web/app/components/apps/__tests__/app-card.spec.tsx` › "shows each online collaborator
once, however many tabs they have open".
Gap: in `web/app/components/workflow/header/online-users.browser.spec.tsx`, supply
three people, one with two sessions. The header announces four collaborators
and lists the same person twice. Close one tab, then the other. Check the person
count and keep the remaining tab's panel presence until it closes.
`web/app/components/app/overview/__tests__/app-chart.spec.tsx` › "should render cost
summaries with token pricing details".
`api/tests/unit_tests/controllers/openapi/test_skills.py` ›
`test_import_file_count_excludes_directories`.
Gap: pass the last ten items of `web/app/components/base/chat/__tests__/realWorldMessages.json`
through the history builder and the chat view. One parent is outside the page.
Both branches count, but the second has index zero. Previous is disabled and
Next selects the same answer. Check a round trip with both buttons.
`web/app/components/workflow/block-selector/__tests__/tool-list-data.spec.ts` ›
"keeps author and category group identities separate without sentinel keys",
"sorts the flat view by letter without changing the tree view provider order".
Gap: give three distinct authors X, Y, Z the labels Alpha, Beta, Amber. The rendered
tree currently orders them X, Z, Y. With labels 甲, 乙, 丙 it shows X, Y, Z.
Gap: check the same two files at depths zero, one and two in the detail tree and list summary.
Gap: return prices `"1.25"` and `null` for two days. The chart shows `~$NaN`.
Replacing the second price with `"0"` gives `~$1.2500`. Verify the token total in both cases.
Gap: check the iteration badge as well. It shows two timed iterations while opening the
list returns three, including the failed iteration.
Gap: pass an MCP and an API provider with the same name to `MCPList`. Both a single
letter and the full name should find only the MCP provider.

### DIFY-WEB-11 — Preserve drafts through refresh and finish saving before closing the editor

**Rule.** A dialog or inline editor closes only after its mutation succeeded and the cache it
reopens from holds the saved value (the policy writes the response into the list, or awaits its
refresh). It MUST NOT close optimistically or start a conflicting save. Mount the editor only
once the current resource has its initial data and required access. Track readiness separately
from the editable value. An edit or background refresh of the same resource MUST NOT by itself
unmount the form, block further edits or discard pending input. A fresh object for the
same ID can carry an unrelated field change. Reconcile that change without resetting
the whole draft. If “latest” can resolve to a different resource while editing,
bind the draft to the concrete ID at opening. A refresh MUST NOT redirect
the write to the new resource. On confirmation, apply only edited fields to the latest compatible
value or require conflict resolution. For a picker that saves on close, compare
the final selection with the one the user opened. A server change alone
MUST NOT count as an edit, even if the write carries the latest revision.
If a completed refresh shows a selected dependency was removed
or is no longer usable, preserve unrelated edits and require a valid choice before
saving. A rename alone should update the label without changing the selected ID.
Absence from the current page is inconclusive. Keep a visible selection
while resolving it by ID or show that verification is pending. A picker
showing no selection MUST NOT submit an invisible prior choice.
For a form embedded in a streamed answer, appending prose outside
the form MUST preserve the user's edits. A fresh parse can create new
nodes for unchanged fields. Check the submitted values as well as focus.
When a generated field arrives, merge it into the current draft.
A failed generation must also preserve unrelated edits made while it was pending.
During a save, lock the fields
being submitted or retain later edits as unsaved when the earlier write succeeds.
For independent field saves over a full replacement API, send the chosen field
with the last confirmed values of its siblings. Preserve their drafts locally,
including a failed edit. Advance that baseline and retire the submitted
overrides only on success. Let a
later refresh update untouched siblings.
Check what a patch replaces. An upsert by ID can replace every field
on that item. For a queued edit, retain which fields the user changed.
Apply them to the latest confirmed item at dispatch and handle conflicting
edits explicitly. Test concurrent changes both to another item and to
another field on the same item.
A schema or authorization revision
may stay the same when choices change. Editing an available credential MUST
NOT silently select it for use.
Restore the last confirmed revision across the entire editor, including feature
switches and model parameters. A failed publication MUST leave that baseline
intact. Restoring a local draft cannot itself publish a change.
A provider may construct its private store during initialization. Publish
its initial history to a shared store only after React commits that render.
A store that survives rerenders MUST apply a child field's update to
the latest draft in that session. Pass a field change or use the current
callback. A callback captured at mount can erase sibling edits even
when the upload starts after those edits. If the editor splits file inputs
into a separate list, distinguish reselecting the same target from removing
its final file. Only the first should retain that attachment.
Build both the autosave comparison and the outgoing request from one current
draft. Do not mix a store update with a selection from the last render.
Apply defaults only where the operation accepts an implicit choice.
Expose the canvas once that store has installed this editor's baseline.
Later edits, undo and redo must keep the same editor mounted.
If dismissal is allowed during a save, only the editor instance that submitted
the change may close on success. A new draft for the same resource has its own
lifetime. Reconcile the saved value in the cache independently of closing the editor.
When an edit invalidates
dependent fields, reset only those fields to their schema defaults or clear them if no
default exists. Preserve unrelated edits. When one keystroke updates a row and appends the
next, apply the append to the edited list and retain the active row's editor identity.
Route commands that edit one draft to a single live editor. When editors share an
event channel, a missing target MUST NOT match every editor without an ID.
Scope updates to the editors that share the data. For inline controls
that outlive a render, check the active callback and editability of existing
controls as well as the next insertion.
Commit generated text and its input declarations together. A delayed editor callback
from the replacement MUST NOT restore the prior form, even if rendering suspends.
When a selection requires asynchronous validation, commit the selection and compatible
parameters together. Reject stale results if a newer selection started or the user edited
the parameters being validated. If validation is required, keep the previous valid
configuration on failure. If the picker allows the current choice with empty parameters
when a lookup fails, apply that fallback only to the latest choice. Discard stale
warnings too (DIFY-WEB-14).

An action that requires the latest server draft MUST wait for a successful save. A canceled
write can settle without an error. Allow a saved version without a fresh write only when the
action explicitly targets that version or permits read-only access. When several controls
offer export, identify which one saves pending edits, which reads the stored draft and
which targets a published revision. Make the choice clear before the download.
A versioned graph and the input declarations needed to run it MUST come from
the same revision. Check the downloaded declarations against the graph's selectors.
Keep the editable
draft for the entire history session. Previewing it must not consume the backup needed
when the user returns from a second preview or deletes the version on screen.

Before renaming or moving an edited file, check that the write of the
current contents succeeded under its old path. A queue can recover from
a rejected write to accept another independent edit. The dependent move
must stop on that rejection and leave the text available for retry.
A timestamp shared by several writes cannot establish which contents
the move will carry.

A debounced save MUST combine edits to different fields using the latest local draft.
If the latest edit is invalid or its upload is incomplete, cancel the
superseded timer for that field before returning. Rejecting the new
value alone leaves the previous write scheduled. Preserve pending
edits to independent fields.
On reset, cancel pending writes and reconcile any write already in flight so it cannot
silently undo the reset. Unmount cleanup alone does not cover either case.
For queued saves of one draft, capture the content at enqueue time. Read its revision when
the write starts, after applying the preceding save's result. Use that revision only for
an edit known to follow the save. If another writer for the same draft finished a newer
edit during a check, discard or reconcile the older snapshot. Never attach the revision
of a different draft to a captured edit. After a conflict, keeping the canvas for
recovery MUST NOT silently authorize a retry against the other writer's revision.
Merge their changes or require an explicit resolution. If publishing can change the draft revision,
wait for the new baseline or reconcile a conflict before committing a dependent edit.
A published version's creation time cannot stand in for the draft's revision.
For an edit based on execution inputs, compare those inputs under the write lock
and preserve concurrent layout changes (DIFY-DATA-05). The App graph hash changes
when a node moves and can stay equal when a conversation variable changes.
Ignore presentation only at its defined paths. A node’s `position` describes layout,
but `data.position` can be configuration. Keep branch handles and ordered inputs.
Compare the intended change with persisted
content before asking for confirmation (DIFY-UI-01). Consent permits that change and
MUST NOT bypass a revision conflict.
A draft save on route exit or unload is best effort. Capture pending edits before teardown
resets the editor and recheck write authority before sending. Local writes are a fallback only
if the configuration permits them and the editor has never joined a shared session. After
losing an established connection, recover the authoritative state first.
A refresh scheduled when the tab becomes visible MUST preserve an active run.
Recheck before starting a deferred read and before applying the returned graph.
A run can start during either wait. When two visibility changes trigger overlapping
reads, apply the same freshness check to the graph, its revision and the loading flag
(DIFY-WEB-14).

**Why.** Reopening inside the refetch window shows the old value and a second save overwrites the
first. Comparing live data to the initial snapshot can hide the editor on the first change.
A delayed save can miss the last edit on exit. A disconnected editor can overwrite other
people's changes if it assumes it is the sole writer.

**Evidence.**

- `fbc33cae439` test(web): follow-up fixes from cleanup review (#45420)
  tested a remote change to a different variable during queued saves and
  a newer value on the same variable after a single write. With two queued
  description edits to one variable, the second request still carries its
  earlier value even after a refresh returned the remote edit. The repository
  introduced in #47875 replaces the whole item under the draft lock.
- `96f7e3fee55` feat(web): add End User Auth flows (SNP-910) (#47264) — reused
  selection saving for key replacement. The provider retained the full response
  as local overrides for subsequent writes.
- `9d5299e9ec2` fix: segment error tip & save segment disable when loading (#949) — both create
  and edit left Save active during the write. The fix disabled both buttons while saving.
- `fbf95d3a044` fix(web): close golden question edits after the save succeeds (#46934).
- `53a22aa41be` feat: collaboration (#30781) sent the complete edit history on every change.
  Continuous prompt edits could delay autosave indefinitely and leave the editor accepting
  input while a reconnect restored an older draft (#45992).
- Review of #48581 found that a rejected incremental edit blocked later edits on other clients.
  A pending prompt could also miss the page-close save or restore a message that a peer deleted.
- `7cd11ab7ab6` fix(web): preserve annotation editor drafts and dialog sessions
  (#44825) separated each field's input from the last saved question and answer.
- `72faca25921` fix(web): preserve form state during config refetch (#37357) — blocked initial
  display until required data arrived, then kept the form mounted during refresh.
  `bf56c2e9dbd` fix: fix custom tool content is not update (#30250) reloaded the
  saved provider and kept the submitted labels. Resetting the form on every new
  payload also affected edits in progress.
- `3e380c082a1` fix: reset some config not work: like var required status,
  dataset, feature status (#305) — extended the saved configuration and reset
  path to cover the selected datasets, opener and feature settings.
- `9d1a271f74b` fix: typing into the trailing Params/Headers row in the HTTP node no longer
  destroys the row (#39552) — the append read the previous render's list. The fix reads the
  latest edit and preserves row IDs when the serialized value comes back in the same order.
- `b535806c4ac` fix(web): align app and metadata picker lifecycles (#44698)
  tested reselection with files. The existing fallback to previous files
  also runs when the image field is cleared.
- `d930c42f9e3` fix(web): keep generated variables when applying the prompt generator
  (#45274) — flushed the editor's second change report before applying the generated
  configuration. A later report kept `{{city}}` in the prompt but erased its input.
- `425ea4e5b60` fix: model changed but completion params not change (#16156) — cleared
  the old parameters and switched models in separate calls. `b7360140ee8` fix: resolve
  stale closure values in LLM node callbacks (#27612) (#27614) — updated callbacks to read
  the latest inputs. The panel now checks both request order and the original configuration.
  `4e7c9dd2ae0` feat: Retain llm setting for agent node (#21842) — the plugin selector
  filters retained parameters but also commits a model after the lookup fails.
- `5fa40f1a5f5` fix(web): keep agent configure model selection explicit (#42488)
  — read the selected model from the standalone Agent draft at save time.
  A draft without a model could be saved but could not be published.
- `ab2e6c19a41` Fixes #13415 reset model-provider-page form value use schema.default (#13416)
  — looked up each affected field's own default when its controlling value changed.
- `ac1791279d4` test(web): verify canvas updates and debounced variable
  edits (#44361) checked a valid number followed by an invalid draft.
  Its JSON and file cases began with an invalid or pending value, so
  neither had a scheduled write to cancel.
- `0d799b2b3b1` feat(dify-ui): export useTimeout utility and documentation (#47973)
  — documented explicit cancellation on reset. `3ccab4c3a94` refactor(web): replace
  ahooks useDebounce and useDebounceFn with foxact and useTimeout (#47952) retained
  the inspector’s 500 ms delay. It clears on invalid numeric input but a successful
  reset leaves the same editor and timer mounted.
- `984658f5e98` fix: workflow sync before export (#6380) — waited for draft synchronization
  before requesting the file. `e1f871fefe8` fix: ensure consistent DSL export behavior
  across UI entry (#25317) — the sidebar warns that export reads the saved draft and
  directs users to the canvas to include pending edits.
- `6635ea62c2b` fix: change existing node to a webhook node
  raise 404 (#28686) — generated the URL only after the server knew about the new trigger.
- `5338cf85b16` fix: restore draft version correctly in version history panel (#30296)
  — selected the local backup for the draft and the stored graph for a published version.
- `248df5dd25f` fix(snippet): support snippet history version export (#41012) —
  selected the requested workflow ID but still read input fields from the mutable snippet.
- `4e7c1f4f449` fix: fix visibilityState event handle (#31354) — skipped a draft
  refresh if a run or trigger listener was active on return to the tab. The check
  precedes a 500ms delay and a separate asynchronous read.
- `6a9efa8ffde` fix(web): keep workflow ref updates out of render (#40428)
  initialized shared history in a layout effect. The first edit then
  replaced the history object used to decide whether to show the canvas.
  The provider test stopped at the initial render.
- `7fffd515353` fix(web): preserve workflow canvas after history updates (#40489) — removed
  the comparison with live history.
- `7aba539e820` feat: app deployment v2 (#39829) recorded the initial snapshot
  separately from edits in `web/app/components/workflow/store/workflow/history-slice.ts`.
  The version editor still reads its target from the latest publication. A collaborator
  publishing during an edit changes the target while the dialog retains the old text.
- `bf8333bc773` fix(builder): avoid layout conflicts and serialize draft updates
  (#42601) on `feat/dify-builder` distinguished execution revisions from storage
  hashes. In #47022 the writer rechecks the execution revision under lock and merges
  canvas changes into the proposed edit.
- `f686197589f` feat: use latest hash to sync draft (#31924) — read the hash just before
  sending. Capturing both the graph and hash at enqueue time can make the second save conflict
  with the first. `f3c840a60ea` fix: workflow canvas sync (#33030) — refreshed
  the hash on conflict while retaining the local graph. Here the new hash belongs
  to a different edit.
- `bdfb485e4d2` fix(web): keep list loading, Skills edits and timed-out
  forms consistent (#47704) queued a file save before the rename and
  compared files when a refresh shared the same timestamp. The queue
  also runs the rename when that save rejects, moving the old text.
- `863ce1d70d8` fix(skills): fix import, tags, duplication, model selection, and TXT icons
  (#42653) previewed tags until save settled. The existing close handler
  compares that draft with the latest server tags.
- `bc845ea7485` fix: fix skill display name rename conflict (#41229) — stopped advancing
  the metadata revision to the publication time. Publishing can also update the skill row.
- `c497e930a6b` fix(workflow): confirm before saving an empty canvas (#43668) — allowed
  an empty graph with `force` while retaining the hash check. `290590c5a36` fix: only confirm
  clearing nonempty workflow drafts (#45028) — checked for a populated draft after prior saves.
  Separate hook instances still have independent queues.
- `eb74946b251` fix(web): save agent configure draft on route leave (#38620) — read the dirty
  draft on unmount even when the debounced save had yet to run.
- `75c54bd40b7` fix(workflow): stop dropping unsaved edits when collaboration never c… (#39579) —
  distinguished a never-connected editor from one that lost its connection.
  `3f89a3c742e` fix(workflow): fall back when default socket is unavailable (#40191) — limited
  local fallback to the built-in endpoint. A configured service outage keeps editing blocked.
- `c63c55737d5` fix(web): prevent conflicting endpoint sessions during saves (#47393) —
  locked the opener against a second session. The endpoint editor still allows Escape before
  completion, so this covers the conflict guard only.
- `7935f52b070` fix: share the Agent task output editor (#47805) — preserved the open
  form across declaration updates. Confirming still replaces the entire declaration.
- `63069f5f47e` fix(web): protect model configuration while saving (#46867) — made the fields
  inert during submission. A separate `isFetching` guard blocked saving during background
  refreshes. `b9081dc682e` fix(web): allow saving model configuration during background refresh
  (#46873) narrowed that guard to changes that affect the draft.
- `web/service/console/README.md` › Policy ownership ("Editors and flows copy these values into
  local state right after a save …, so a late refetch would let them act on the old row").

**Test case.** `web/app/components/rag-pipeline/hooks/__tests__/use-nodes-sync-draft.spec.ts` ›
"captures the graph before a queued sync runs after the canvas is torn down",
"uses the latest hash when sending a previously captured queued graph".
`web/app/components/workflow/panel/env-panel/__tests__/index.spec.tsx` ›
"preserves a remote update to an untouched alias across queued local saves",
"keeps a newer server value for the same alias after a delayed local response".
`api/tests/unit_tests/repositories/app/test_draft_definition_repository.py` ›
`test_an_environment_patch_keeps_untouched_variables_and_their_order`.
Gap: queue two description edits for A. Before the first response,
change A's value and B's value remotely. Return both on refresh. Apply
the second request to the refreshed draft and reload. B keeps the remote
value but A currently reverts. Check both values and the second description.
`web/app/components/workflow/nodes/agent-v2/__tests__/panel.browser.spec.tsx` ›
"keeps the open output editor focused when the graph updates output declarations".
Gap: confirm the pending rename. Updating `string` to `number` before opening
retains `number`. The same update during the rename leaves the token showing
`number` but confirmation writes `string` back to the graph.
Gap: connect the real refresh hook and have the first save conflict with a peer's
rename. The next save sends the original title with the peer's hash. The service
accepts that pair but rejects the original hash.
`api/tests/unit_tests/controllers/console/app/test_workflow.py` ›
`test_sync_draft_workflow_force_does_not_bypass_hash_conflict`.
`web/app/components/app/app-publisher/__tests__/index.spec.tsx` ›
"edits a published workflow version and shows the saved title and notes when reopened",
"refreshes the visible version and workflow store after receiving a collaborator publication".
Gap: publish B before editing, then repeat with publication during a title edit
on A. Both requests target B. In the latter case the workflow service stores
the edited title and A's untouched notes on B. Verify both versions after Save.
See DIFY-UI-01 for the same risk when Back changes the active environment.
`api/tests/unit_tests/services/dify_builder/test_revision.py` ›
`test_canvas_changes_preserve_execution_revision_but_change_persistence_hash`,
`test_execution_dependencies_outside_graph_invalidate_revision`.
`api/tests/unit_tests/services/dify_builder/test_dify_port.py` ›
`test_repair_preserves_layout_committed_while_builder_was_planning`.
`web/app/components/workflow-app/hooks/__tests__/use-nodes-sync-draft.spec.ts` ›
"confirms a queued clear when an earlier save populates an initially empty draft".
`web/app/components/plugins/plugin-detail-panel/app-selector/__tests__/index.spec.tsx`
› "preserves inputs and files when the current app is selected again".
Gap: remove a workflow image, edit a text field and reopen. An ordinary file
variable stays cleared. The `#image#` input disappears locally but the selector
still emits the old `files` entry and displays it again on reopening.
`web/app/components/app/annotation/edit-annotation-modal/__tests__/index.spec.tsx` ›
"uses the last successful values when editing the other field and restoring an edit".
Gap: save question Q1, reject Q2, then save answer A1. Both the chat and list
editors submit Q1 with A1 and keep Q2 for retry. Retrying Q2 must send A1.
Gap: in `web/app/components/base/prompt-editor/plugins/__tests__/update-block.spec.tsx`,
mount two editors without IDs and one with a unique ID on the same channel.
An addressed replacement changes only the third. An unaddressed replacement
or quick insertion currently changes both unnamed editors, even a read-only
preview. Check their text and change callbacks.
Gap: in `web/app/components/base/prompt-editor/plugins/context-block/__tests__/context-replacement.browser.spec.tsx`,
update the parent without replacing the existing token. Its count changes,
but it still invokes the old Add callback after adding is disabled. With two
independent dataset lists on one event channel, the last event updates both
counts even when the editors have distinct IDs.
Repeat with `web/app/components/base/prompt-editor/plugins/history-block/__tests__/component.spec.tsx`.
Updating role names changes the display while Edit still invokes the old
handler. A second editor can replace the displayed names even when its
own history block is hidden.
`web/app/components/app/configuration/__tests__/configuration-flow.spec.tsx` ›
"preserves feature drafts across reopening and restores the last published features".
Also change the prompt and switch together, accept or reject a second publication,
restore, then publish again. Compare both fields with the last accepted request.
`web/app/components/workflow/nodes/trigger-webhook/__tests__/panel.spec.tsx` ›
"should request a webhook url when the node is writable and missing one".
Gap: edit the response status from 200 to 204 while the URL is pending. A late
success and a late failure both restore 200 in the field and the canvas. Resolving
the URL before the edit preserves 204.
`web/app/components/workflow/variable-inspect/__tests__/value-content.spec.tsx` ›
"cancels a pending numeric value while the draft is invalid, then saves recovery".
Gap: repeat for JSON and a file. At 499 ms replace valid JSON with an
unfinished array, or a completed file with a pending one. Both currently
emit the old value at 500 ms. The numeric control emits nothing.
`web/app/components/workflow/variable-inspect/__tests__/right.spec.tsx` ›
"resets an edited node variable from its named command".
Gap: change 2 to 3, then reset to 1 just before the timer fires. The next PATCH still
sends 3. Repeat with the PATCH already sent. A late success restores 3 in the store.
Toggle both entries of `[false, false]` within one delay. Only the second change survives.
`web/features/skills/__tests__/detail-page-file-mutations.spec.tsx` ›
"saves edits made just before renaming the open file and shows it under the new name".
Gap: reject the pending save before commit. Check that no rename runs,
the edited text stays under the old name and retry moves the saved text
exactly once. Repeat with a concurrent change within the same second.
`web/app/components/share/connections/__tests__/api-key-connections.spec.tsx` ›
"replaces a valid key from its menu without changing the selected connection".
Gap: wire `WebAppConnectionSetup` into
`web/app/components/share/connections/__tests__/connection-actions.spec.tsx`.
Replacing a spare key currently sends a PATCH then a PUT selecting it.
Separately, save A, refresh after another writer changes B, then change A.
The cache receives the new B but the PUT restores the old B. Without the first
save, the new B survives. Replay both writes in
`api/tests/unit_tests/controllers/web/test_connection_configuration.py` with
the same authorization revision and read back both choices.
`web/features/skills/__tests__/detail-page-metadata.spec.tsx` ›
"previews selected workspace tags immediately and saves once when the selector closes",
"keeps the skill timestamp for metadata updates after publishing".
Gap: open tags with Search, refresh the detail to add Productivity, then
close without editing. The PATCH sends only Search, even with a newer
`expected_updated_at`. The service accepts it and removes Productivity.
Gap: run with the publish policy active. Give the prior skill, published version and refreshed
skill three different timestamps. Rename currently sends the first during refetch and the
third afterward. The service rejects both of the first two as stale in this case.
Gap: in "keeps a newer successful save when another hook finishes an older metadata refresh",
vary the empty graph's viewport between saves. The late refresh leaves the newer hash
intact, then submits the older viewport with that hash.
`web/app/components/tools/provider/__tests__/detail.spec.tsx` › "persists custom tool
labels when the refreshed parent still has the old labels".
Gap: edit a provider name in `web/app/components/integrations/__tests__/tool-provider-list.spec.tsx`.
Refetching an unchanged list preserves the edit. Changing only the provider tags
currently restores the saved name with the editor still open.
Gap: in `web/app/components/base/chat/chat-with-history/sidebar/__tests__/history-actions.browser.spec.tsx`,
submit a rename, press Escape and type a new draft. Resolving the first save
currently closes the second dialog and discards that draft. Repeat with the
same conversation and with a different one.
Repeat with the real list and drawers in
`web/app/components/datasets/documents/detail/completed/__tests__/index.spec.tsx`.
Save child A, close it and edit A or B while the PATCH is pending. The first
success currently closes the new draft in both cases. A disabled Save button
in the first drawer does not guard the second session.
`web/features/new-rag/quality/__tests__/golden-question-edit.browser.spec.tsx` ›
"closes after saving and reopens with the saved value while the list refreshes";
`web/app/components/header/account-setting/model-provider-page/provider-added-card/__tests__/model-load-balancing-modal.spec.tsx`
› "blocks dismissal and duplicate submissions while saving and allows retry after failure",
"saves an edited draft while credentials refresh in the background".
Gap: select Backup and let a background refresh remove it or mark it unavailable.
The trigger reports the change, but Save still sends its ID. Rename it instead and
the trigger keeps the old label.
`web/app/components/header/account-setting/model-provider-page/model-modal/__tests__/Form.spec.tsx`
› "resets dependent fields while preserving unrelated edits".
`web/app/components/workflow/panel/version-history-panel/__tests__/index.spec.tsx` ›
"keeps the draft backup for the whole history session and clears it on close".
`web/app/components/workflow/nodes/llm/__tests__/panel.spec.tsx` ›
"preserves parameter edits made while another model rules request is pending",
"commits the direct model and its supported parameters together",
"preserves the current model and parameters when the rules request fails".
`web/app/components/plugins/plugin-detail-panel/model-selector/__tests__/index.spec.tsx`
› "still selects a model with empty parameters if its rules cannot be fetched".
Gap: choose A, then B. After B loads, let A succeed or fail. Both paths currently
replace B with A. The failure also reports A's error. Check both completion orders.
`web/app/components/workflow/nodes/http/__tests__/key-value-row.browser.spec.tsx` ›
"keeps the $field row focused and saves the complete value while typing".
`web/app/components/app/configuration/__tests__/configuration-flow.spec.tsx` ›
"keeps generated variables when the render after Apply waits for a translation namespace".
`web/features/agent-v2/agent-editor/__tests__/use-agent-configure-sync.spec.tsx` › "should save
the latest dirty draft when Configure unmounts before autosave runs",
"saves a newly selected model from the draft without waiting for a render".
`web/app/components/workflow/nodes/agent-v2/__tests__/hooks.spec.tsx` ›
"saves the effective inline model when the form draft is unchanged".
Gap: in the inline editor, let A autosave and change only the model to B.
The comparison still sees A and skips the next autosave. Saving in the
same turn sends A again. Saving after the render sends B.
`web/app/components/workflow/collaboration/core/__tests__/collaboration-manager.socket-and-subscriptions.spec.ts`
› "allows local draft fallback only before the first connection", "blocks local editing after an
initial failure for a non-default socket URL".
`web/app/(webapp)/_components/__tests__/authenticated-layout.spec.tsx` › "should preserve the
draft while App, access, and account data refetch in the background".
Gap: in `web/app/components/workflow/index.tsx`, dispatch a visible event.
With `usePipelineRefreshDraft`, starting a node before the event preserves its
running state. Starting it during the timer or the draft read currently replaces
that node with the saved version while the workflow still reports a running execution.
`web/app/components/workflow-app/hooks/__tests__/use-workflow-refresh-draft.spec.tsx` ›
"keeps the syncing guard active until the newest overlapping refresh completes".
Gap: the test passes an explicit guard. Return twice to a non-collaborative workflow
and resolve the second read first. The first response still replaces both node titles
and the draft hash after the loading flag clears.
`web/app/components/workflow-app/__tests__/provider-contract.spec.tsx` ›
"shares one workflow store between initialization and the initialized canvas".
`web/app/components/workflow/__tests__/index.spec.tsx` › "keeps its children mounted when
workflow history advances after initialization", "initializes new history before mounting
children again in the same workflow store".
`web/app/components/workflow-app/hooks/__tests__/use-DSL.spec.ts` › "does not export a stale
draft after synchronization reports a failure", "allows export when draft synchronization
is skipped for read-only access", "downloads the default package bytes and forwards
the selected workflow version".
`web/app/components/app-sidebar/app-info/__tests__/app-info-trigger.spec.tsx` ›
"confirms the export of a workflow app in a dialog".
Gap: give the canvas, stored draft and published version different node names. Verify
the exported file from each entry, including the version history menu.
`api/tests/unit_tests/services/test_snippet_dsl_service.py` ›
`test_export_snippet_dsl_uses_requested_published_workflow` compares the graphs.
Gap: publish a snippet using `start.topic`, then rename the input to `subject`
in the draft alone. The published export still selects `topic` but declares only
`subject`. The virtual Start built for that published graph also declares `subject`.
Gap: Cancel the empty-graph confirmation while exporting an editable draft. Assert no download.
`web/app/components/workflow-app/hooks/use-DSL.ts` checks only the error callback, which
`web/app/components/workflow-app/hooks/use-nodes-sync-draft.ts` skips on cancellation.

Gap: use the Markdown source in
`web/app/components/base/markdown/__tests__/streamdown-wrapper-form.spec.tsx`.
Edit a text field, append a paragraph after the closing form tag, then
submit. The same input remains mounted but sends its original value.
Compare with a rerender of the unchanged answer and a replacement that
actually changes the default, as in
`web/app/components/base/markdown-blocks/__tests__/form.spec.tsx`
› "replaces an edited selection when a new form source arrives".

Gap: in `web/app/components/base/chat/chat-with-history/inputs-form/__tests__/content.spec.tsx`,
edit a text field before, during and after uploading a file in an existing
conversation. Check both drafts. In the first two cases, upload success
restores the original text in the active conversation. The new conversation
draft keeps the edit.

### DIFY-WEB-12 — Do not put a client timer on work whose length the server decides

**Rule.** The browser MUST NOT abort an upload, stream or other long request on a fixed client
timeout. Cancellation is the user's (an explicit cancel through `AbortController`) or the
server's (an error response). Offer cancellation for long exports and generations. Keep an
upload pending until the server accepts it, even when all request bytes have been sent. A
progress timer MUST NOT mark an operation complete. Elapsed time alone MUST NOT enable
a destructive retry while the server still reports the operation in progress.
Check cancellation while preparing a request body and while waiting
for the response. The first MUST prevent dispatch. In the second case,
the server may already hold the full upload.
For remote work, distinguish asking to cancel, stopping the local wait and receiving
confirmation. Only show a remote stop when confirmed. A task may finish while cancellation
is pending, and a confirmed stop does not undo earlier actions.

**Why.** A fixed timeout aborts large files and slow connections that would have completed, with
an error that blames the content.

**Evidence.**

- `9be943313a7` refactor(web): send dataset file uploads through the console
  contract client (#47051) checked the signal again after reading the
  body. XHR reports upload progress while the response is still pending.
- `78b74cce8eb` fix: upload remote image preview (#9952) — capped estimated progress below
  completion and waited for the returned file identity.
- `bf38ee59228` fix(web): stop aborting new RAG document uploads after 30s (#44965).
- `a6ea1b0f9bd` fix(web): allow canceling workflow DSL exports (#46901).
- `b68912cea63` fix: keep archive deletion loading until completion (#44203) — removed
  the one-minute retry threshold and kept polling for the server's decision.
- `a8287351f94` fix: show confirmed cancellation in external agent tests (#47718) —
  mapped an ended run to Stopped only with explicit confirmation, including the
  screen reader announcement and the outcome reported after dismissal.
- `9177a7fe0d6` refactor(web): stream completion and workflow generator events through contract
  clients (#47054) — the first frame can arrive after the ordinary request deadline. The
  shared transport forwards the stream flag and abort signal together.

**Test case.** `web/service/__tests__/event-stream.spec.ts` › "when the first frame arrives after
the request timeout" › "still delivers the stream", "can still be aborted while waiting".
`web/service/__tests__/xhr-fetch.spec.ts` › "aborts the XHR when the signal aborts".
Gap: abort while reading the request blob. Check zero sends. In a browser
let a local receiver read the entire multipart body and withhold the response.
Verify a subsequent rejection and cancellation separately (DIFY-TEST-06).
`web/app/components/base/file-uploader/__tests__/hooks.spec.ts` › "advances pending remote
progress only to 80 percent and completes from the response".
`web/app/components/datasets/create/file-uploader/__tests__/index.spec.tsx` › "preserves
existing documents through upload progress, server acceptance, preview and removal".
`web/features/new-rag/documents/__tests__/page.spec.tsx` › "keeps a slow exact 15 MiB staging
request alive until it settles", "cancels exact 15 MiB staging and ignores a late failure".
`web/app/components/header/account-setting/workflow-log-archives-page/__tests__/index.spec.tsx`
› "keeps a long-running %s deletion disabled and polling without offering retry",
"offers retry only after the server reports that an active deletion failed".
`web/features/agent-v2/external-agent/overview/__tests__/test-run.browser.spec.tsx` ›
"shows the matching status and result when cancellation is $cancellationState",
"polls the fixed anchor, cancels its latest retry child, and gives completion priority over pending cancellation".

### DIFY-WEB-13 — Do not depend on browser APIs that exist only in secure contexts

**Rule.** Code that runs in the console or web app MUST work when the page is served over plain
HTTP. Client ids, idempotency keys and row ids come from the `uuid` package, not
`crypto.randomUUID`; `Date.now()`/`Math.random()` fallbacks are not unique enough for an
idempotency key. Any other secure-context-only API needs a feature check with a working
alternative. For clipboard writes, handle both an unavailable API and a rejected write.
Remove any temporary selection on success or failure. Announce success only after a write
succeeds. Start activation-sensitive writes during the user gesture. If preparing the
bytes takes time, pass a promise to `ClipboardItem` and handle its rejection even
when the browser refuses the write immediately. Match the bytes to the declared
format. A failed Copy MUST NOT silently start a download.
Where an embedded app needs clipboard access, keep its iframe permission consistent
in generated snippets and both shipped scripts.

**Why.** Self-hosted deployments reached over plain HTTP could not start an action at all: the
call threw before any request was sent.

**Evidence.**

- `71fa14f7915` fix: resolve clipboard.writeText failure under HTTP protocol (#12936)
  — added a fallback with explicit failure and cleanup. `2a468da4407` fix: copy to clipboard
  failed in non-secure (HTTP) contexts (#32287) — checked the context and waited for the write.
- `e18c171f74c` fix(marketplace): fix preview overlay and image clipboard actions (#42411)
  — started the clipboard write before fetch settled and converted JPEG pixels to PNG.
- `a2c67372ed4` fix(web): allow clipboard writes in embedded apps (#39511) — updated the
  iframe snippet, embed script and minified artifact together.
- `1848a09d8e3` fix(web): generate client IDs without crypto.randomUUID over plain HTTP (#46720)
  — moved request, upload and editor identifiers to `uuid` and restricted native access
  in production browser code.

**Test case.** `no-restricted-properties` with `insecureContextRestrictedProperties`
(`packages/tooling/lint/restrictions.ts`).
`web/features/skills/detail/__tests__/draft-and-file-cache.spec.ts` › "keeps simultaneous
uploads distinct when randomUUID is unavailable" retains `crypto.getRandomValues`.
`web/utils/clipboard.spec.ts` › "copies through the legacy API when the clipboard is %s and
removes temporary content", "rejects legacy %s and still removes the temporary selection".
`web/app/account/account-page/personal-access-tokens/__tests__/clipboard.browser.spec.tsx`
› "keeps the one-time secret available after clipboard denial and clears the error after retry".
`web/app/components/app/overview/__tests__/app-card-utils.spec.ts` › "should generate an
iframe snippet with the provided URL".
`web/__tests__/embed.spec.ts` › "should delegate clipboard-write permission to the chatbot iframe".
`web/app/components/base/image-uploader/__tests__/image-preview-actions.browser.spec.tsx`
› "starts clipboard writing during the native click before the PNG request settles",
"converts real JPEG pixels into a decodable PNG for the clipboard".
Gap: pass the same JPEG as a data URI and as bare Base64. Check the bytes returned by
`ClipboardItem.getType('image/png')`. The bare input keeps the JPEG signature.

### DIFY-WEB-14 — Scope reads and cleanup to their owner and discard superseded results

**Rule.** A cache shared across screens MUST distinguish every input that changes the answer,
including context supplied outside the request body. Use the generated key with its scope
(resource, session revision, locale as applicable). An explicit query key must carry
its own scope and match the prefix used by writes. Group pending writes by the saved
resource even when separate UI sessions each need fresh validation and their own errors.
Match pending values to the visible resource before displaying them. Serialising
writes by resource does not reset a mounted observer when its target changes.
Apply the same identity check to shared promises. A new caller can accept an old
reply even when the original caller correctly ignores it.
Keep server-side user data in a request-local cache. A read that needs
an incoming request MUST wait for that request before it starts, even
when its result is optional. Even for a public catalog, deduplicate work tied to a server request
only within that request. Across requests, cache settled, complete successes. When two
misses race, do not let a superseded result renew the shared entry’s lifetime.
Distinguish freshness from retention and ownership. `staleTime: 0`
can still show cached data and join an earlier request. If a preflight requires
a read started after the action, verify that boundary. When an endpoint means
“latest”, bind dependent rows to the requested revision before showing them.
`gcTime: 0` schedules removal only after
the last observer leaves. Suspense can raise the effective retention time.
An exact key can still have several readers. Before removing
shared results on cleanup, check for remaining subscribers. A mounted
consumer can keep displaying a removed entry that later invalidations
can no longer find.
A view that only displays cached results MUST NOT keep another view's cancellable
request alive. A disabled query still subscribes. If late values matter, observe
the cache without retaining the request.
A per-session snapshot MUST survive edits within that session without
leaking the original values into a new one. If an editor requires
a fresh baseline on open, gate its first submission on that read. Later background
refreshes of the same edit have different semantics (DIFY-WEB-11).
When the owner comes from asynchronous URL decoding, distinguish “still decoding”
from “no identifier supplied”. Resolve the current URL before starting work that
depends on the result. A previous request can finish before cleanup runs.
Scope deferred commands to the same owner as the data. A reset requested in one mode
must not clear a different mode that mounts before the command is consumed.
When a successful sign-in replaces the owner of a stable profile key,
reset its previous data and errors before redirecting (DIFY-WEB-06). If navigation
requires the new profile, await a read even when nothing observes the key. Resetting
alone refetches only active queries. Leave the profile alone on refused sign-in or
a change to an independent session.
When ending a console session, retire account-scoped observers and stores too.
Clearing the query cache can leave a mounted provider serving the previous owner's
results. Verify the view under the next account, including a permission that it lacks.
When a read supersedes another, only the current request may change the view, clear its
loading state or report a failure. For work outside the query lifecycle, check
the captured session and request sequence when the result arrives, including on error.
Recheck ownership before turning a read into a write. If a user-approved
operation can outlive the view, keep its target fixed and isolate its
completion from the new view's URL and navigation.
Distinguish failures of one attempt from terminal outcomes for the whole session.
Keep the preview title, content, counts and next preview request tied
to one selection. Check a failed switch as well as a late response.
Hiding content during loading can reveal the previous item again on error.
On returning to a step, restore the whole selection or clear its preview.
When a dialog reopens with shared history, select the generated result
by the request that owns the active dialog. An older completion may
belong in history without being selected. An index computed from the
list length at submission can point to another request by the time the
result is appended.
For concurrent edits to one field, distinguish commit order from response order. A late
response to an earlier commit MUST NOT undo a confirmed later edit. If the responses
cannot establish order, reconcile with the saved value once both writes have settled.
Scope local overrides to the actor as well as the item. Retire an override when it
would mask a newer authoritative value.
A functional state update preserves unrelated edits. Before selecting an item
created asynchronously, check whether the user already chose a different item
while creation was pending. Check the input revision separately
before committing derived fields together. Apply a delayed layout to current nodes
only if its inputs still match. Never save an old graph snapshot under a fresh draft hash.
For debounced checks, retire the previous attempt
as soon as the input changes.
After A → B → A the value matches again, but the first check may already be obsolete.
An agent binding that changes from A to B and back to A has a new revision. A task
edit or an unchanged binding keeps its revision. Conversely, a cache refresh initiated
by the active session MUST NOT replace that session. Preserve its input and completion
handler across the refresh. Keep the unsent draft independent of the history
revision. When later messages arrive from elsewhere, make the choice to follow
the new tip or stay on the displayed branch explicit. The next send MUST target
the branch shown to the user.
For an untracked result, verify ownership independently of the cache key. A timestamp
with only second precision cannot order two events in the same second.
When a fresh observation triggers reconciliation, track it even if the reference
and timestamp stay the same. A cache write count can trigger a check. It cannot
prove a server read occurred because a local write also increments it.
For a file import, bind the selected file, the completed read and the submit
action to the same selection. Include local decoding in the operation's
single-submit guard (DIFY-UI-02). Ignore reads from removed files. A delayed submit
MUST NOT switch inputs or start after the user cancels it. A dialog can close
without unmounting its timer.
When a command waits for one prerequisite, recheck the others before sending it.
A newly disabled control cannot stop a handler that is already waiting.
If asynchronous setup delays a sign-out request, recheck the session before sending it.
Check again before cleanup. Even on failure, clear only state belonging to that session.
For work shared across tabs, scope the lock to the attempt. Waiting, timing out or unloading
MUST NOT release another attempt's lock. Cancel the timeout when the owner settles.
Waiters MUST observe the shared operation's outcome or recheck its postcondition.
A released lock alone cannot establish that a session was renewed.

**Why.** Switching accounts can briefly expose the previous account's data. Even within one
account, two refreshes of the same row can finish in reverse order and restore an older value.
A late sign-out can end a newer session or cut off access to a visitor's saved work.

**Evidence.**

- `5e336c47fda` feat: marketplace and oauth fixes (#35509) fetched
  template content before calling the parent's import action. The download
  kept the old callback, including the old list filters.
- `5dfd83e9abd` feat: optimize integrations initial loading (#40118)
  removed a filtered category query on panel cleanup, even when
  another panel still observed that exact query.
- `fd2db631842` feat: KnowledgeFS and New Knowledge (#44165) — observed task
  list updates despite structural sharing and checked the exact task when a
  later active list entry had the same timestamp as a terminal event.
- `550196e3b86` feat: app deployment v2 (#41444) — displayed pending switch values
  on each deployed access point and shared in-flight Web App reads by environment.
  The latter key omitted the effective embedded user.
- `e59087762fc` fix(web): resolve HITL IM and contact management regressions (#45293)
  — rechecked recipients before publish, verified the latest sync run before and after
  report assembly and protected terminal form states against late verification replies.
- `feb37102397` fix: block Chatflow Preview when checklist has errors (#48008) —
  checked the current checklist both before and after testing connections. Sending
  and regenerating share the same guard.
- `1b8e80a722d` fix: Ensure chat history refreshes when switching back to conversations
  (#30389) — on returning to the same thread, show its cached messages and refresh them.
- `5d08bfc86a3` fix(web): align plugin icons across Dify (#47495) — let installation
  tasks observe cached manifests while the install dialog retained ownership of the reads.
- `ee5fe8bf3a1` fix(web): stabilize Logs loading and conversation dialogs (#44338)
  kept messages fresh indefinitely during editing and requested immediate eviction on close.
  The installed Suspense adapter retains them for at least a second.
- `139ce494306` fix(web): refresh provider credentials after editing (#42679) — set both
  timers to zero and checked the value after the second request completed.
- `ccbf7b061a5` refactor(web): derive the share conversation list from the query cache
  (#47125) — stopped a late generated name from writing after the chat unmounted.
  `4df585534a6` fix(web): show the new name after renaming a pinned share conversation
  (#47586) updated both lists. Neither guard orders two names for the same conversation.
- `c7d2a135242` fix: improve chat message log feedback (#29045) — separated a user's
  rating from the administrator's. Each local override still follows response order.
- `abbad7b313c` fix: prevent build reset from clearing preview chat (#39490) — stored reset
  flags by mode in the standalone Agent editor. The workflow editor still shares one flag.
- `822374eca57` chore: integrate @tanstack/eslint-plugin-query and fix service
  layer lint errors (#30444) separated model credential reads by configuration
  source. Both cache times were zero, yet simultaneous reads had shared a reply.
- `ad3be1e4d02` fix: include locale in appList query key for localization support inuseExploreAppList
  (#31921) — changing language had reused the list fetched in the previous language.
- `91ac4659829` fix(web): use default profile query cache (#36832) — allowed profile reuse
  across mounts. `6805d9bfc0a` fix(auth): reset profile query after login (#36851) — cleared
  that same key on sign-in. `web/service/console/policies/account.ts` now owns the reset.
  `c68e5e5ed3e` fix(auth): prevent open redirects in post-login flows (#38864) also
  made the verification page wait for an inactive profile to load.
- `4808976d0c2` fix(web): reset frontend session after logout (#43055) — replaced
  the document on successful console logout. The root providers had survived route
  changes and Jotai could retain observers of queries removed from the cache.
- `2f6b14525ea` fix(workflow): isolate run records while preserving selected tabs (#43263) —
  keyed the detail view by record and numbered its refreshes so stale successes, failures and
  cleanup could no longer replace the current result.
- `929c22a4e8c` fix: tools edit modal schema edit issue (#6396) — read the latest draft
  after parsing. This preserved edits but allowed a slow parser to pair its type with new text.
- `6736f4005b3` fix(web): improve import DSL dialog states (#39432) moved the
  app import's text read into submission, eliminating the independently
  cached file contents. The pipeline has a separate reader.
- `5cdf4e405bf` fix(web): debounce email check when change email (#36421) — checked the
  address on success, failure and cleanup. That distinguishes A from B but cannot
  distinguish two checks of A.
- `e891bf8ba95` fix: scope external agent last run to the current binding (#47721) —
  scoped reads and local run state to the binding revision. The Last Run endpoint can
  return an older execution even on a fresh request.
- `c8ccfba9607` fix: the input of agent chat would be replaced if conversation history
  updated (#39289) — separated input identity from the history timestamp. `b7e9a2957e9`
  fix(web): keep Agent chat completion when continuing a loaded conversation (#47745)
  — retained both keys during the send to protect its completion (DIFY-TEST-05).
- `96f7e3fee55` feat(web): add End User Auth flows (SNP-910) (#47264) — stopped delivering
  frames after the account changed. `65f87a36120` fix(web): harden webAppQuery mutation
  policies, invalidation, and scoped keys (#47503) — appended the address and session revision
  to generated keys while preserving prefix invalidation. Explicit keys bypass that step.
- `c6bb97c4b86` fix: address end-user regressions (#47477) — successive unsent chats share
  a saved connection choice. The next chat waits for an outstanding save, then checks the
  choice again without inheriting the old chat's confirmation.
- `aad0b3c157b` build: include vinext in docker build (#34535) — deferred the workflow
  layout engine (DIFY-UI-11). The organiser captures the entire graph before loading it.
- `e316d5b5a85` fix(web): stop sharing an in-flight Marketplace fetch across requests
  (#46615) — moved pending template reads into the React render cache. Later renders can
  reuse a successful catalog without waiting on a fetch owned by an abandoned render.
- `324ddb361d7` fix(web): gate system features requests by connection (#40939)
  awaited `connection()` before fetching deployment settings. Later tests
  count shared reads but no longer delay the incoming request.
- `08f1188a0d4` perf(web): hydrate app and dataset detail layouts on the server (#47599) —
  isolated each request's query client so a failed prefetch could not hydrate another user's data.
- `40c5e6d67a2` fix: Page may lock if user close the page when refresh access_token (#10550)
  — added unload cleanup. `0c2729d9b30` fix: fix refresh token deadlock (#30828) allowed
  waiters to clear a stuck marker too. Unconditional cleanup can clear a later owner's lock.
  `09fa51d44fc` fix(web): normalize HTTP failures as ORPCError (#43950) propagated
  transient refresh errors to the caller that requested the refresh. Waiters still
  observe only the lock.
- `29afc0657db` Fix/27468 in dify 192 the iframe embed cannot pass the user id in
  system variable (#27524) — parsed the embedded ID in the provider. The child
  can read the previous ID while the next URL is being decoded.
- `4d592eb066b` fix: preserve deferred Web App conversations on logout (#47470) — checked the
  app's login mode inside the session guard so account logout retains guest history while
  legacy logout still removes the current app's passport.

**Test case.** `web/features/system-features/__tests__/server.spec.ts` ›
"reuses a successful optional lookup from the request query client".
`web/service/__tests__/use-plugins.spec.tsx` › "removes filtered category pages when leaving the page".
Gap: mount two readers with the same search and tags. Unmount one,
change the server result and invalidate the category. The remaining
reader currently shows the first response. With both filters removed
it requests and displays the second response. Check both cases and
then release the last reader.
Gap: hold `connection()` open for two consumers. Expect zero calls before
release and one afterwards. Removing the wait still passes the reuse check.
`web/features/new-rag/documents/__tests__/use-query-data-update-count.spec.tsx`
› "observes a real same-reference refetch when response timestamps collide".
`web/features/new-rag/documents/__tests__/page.spec.tsx` ›
"observes a structurally shared same-version retry when response timestamps collide".
Gap: freeze the clock and hold the scheduled retry. A successful list refresh should
trigger a second task lookup before that retry. Ignoring the update count delays the
lookup until the timer fires, which can still satisfy the final assertion.
`web/app/components/app/access-point/__tests__/environment-access-point-cards.spec.tsx` ›
"optimistically serializes environment Web app changes without a success toast".
Gap: start with both environments enabled. Turn off A and switch to B while
the write is pending. B shows off and clicking sends enable. Check both the
Web App and Service API. With a fresh observer B shows on and clicking sends disable.
`web/app/components/workflow/hooks/__tests__/use-checklist.spec.tsx` ›
"revalidates cached contacts before publishing and exposes deletion in the checklist".
Gap: hold the initial reply across deletion and the publish check. The check currently
accepts that reply with one lookup. Releasing it before deletion gives two lookups
and blocks the check.
`web/app/components/plugins/plugin-auth/app-user-auth/__tests__/oauth-selection.browser.spec.tsx`
› "selects the completed OAuth account after refreshing and preserves edits made while its popup is open".
Gap: also select an existing test connection during authorization. The callback
preserves a new description but replaces that selection. Choosing the same
connection after the callback retains it.
`web/features/contacts/im-platform/__tests__/sync-details-dialog.spec.tsx` ›
"does not show another run’s results under the requested run identity".
Gap: switch the latest run between metadata and the first page, keeping the count
unchanged. The report rejects the change. The dialog shows the new rows under the old run.
`web/features/human-input/public/__tests__/use-form-session.spec.tsx` ›
"keeps terminal %s after a late access %s".
Gap: during resend, submit challenge A. Deliver B and an expiry error for A in both
orders. The late error currently discards B. A completed form must stay terminal either way.
`web/app/components/plugins/plugin-page/plugin-tasks/__tests__/index.spec.tsx`
› "lets the last install dialog cancel both requests while its failed task stays open".
Adding a disabled query on the preview key keeps the signal live. With `subscribed: false`
the last owner can still abort it.
`web/app/components/datasets/documents/create-from-pipeline/preview/__tests__/online-document-preview.spec.tsx`
› “reports a rejected preview request”.
Gap: preview A successfully, select B and reject its request. B's title
currently appears above A's content. With both selected, preview B's
chunks, go back and advance again. The picker shows A, but another
preview request still names B.
`web/app/components/datasets/create-from-pipeline/create-options/create-from-dsl-modal/hooks/__tests__/use-dsl-import.spec.tsx`
› "should call importDSL with file content mode".
Gap: replace A with B, finish reading B before A and inspect the created pipeline.
The form displays B but imports A. Cancel during the submit delay and check for zero
requests. The current dialog still sends one.
`web/app/components/rag-pipeline/components/__tests__/update-dsl-modal.spec.tsx`
› "imports the uploaded contents and completes only after dependencies are checked".
Gap: repeat the replacement on overwrite. Give A and B distinct retrieval
limits. Finishing A last and confirming the version mismatch persists A's
limit in the draft even though the uploader showed B. On a fresh opening,
submit before the first read completes, then retry after it completes.
Both clicks currently send zero requests.
`web/features/app-creation/dsl-dialog/__tests__/index.spec.tsx`
› "should lock the complete file import while reading its content".
Gap: call `requestSubmit()` twice before the pending render. The app
form starts two reads and two imports. Waiting for the disabled state first
keeps both counts at one.
`web/app/components/apps/__tests__/index.spec.tsx` › "imports a real marketplace
download, retains attribution, and removes only its URL parameter".
Gap: request A, then show B with another filter before the download finishes.
A currently starts an import, restores A's filter and navigates to the created
app while B is selected. Count the write and check both router operations.
`web/service/marketplace-template-discovery.spec.ts` › "does not keep a pending
fetch at module level for other requests to await", "does not cache a partial collection failure".
Gap: start two server renders with two consumers each. Hold the first render’s older catalog
until the second has populated the cache. One fetch per render suffices, but releasing the
older response currently replaces the shared result for the next render.
`web/app/components/header/account-setting/model-provider-page/model-auth/hooks/__tests__/use-auth-service.spec.tsx`
› "fetches model credentials only after the model is supplied and retains model-specific query fields".
Gap: hold the first credential read open. Request the same model and ID with
`config_from` changed from `custom-model` to `predefined-model`. Assert two reads
and the correct reply at each consumer. Repeating the first source while its
read is pending should share that request.
`web/service/common-queries.spec.ts` › "keeps the session identity and current document
when logout fails", "preserves the OAuth return URL across the document replacement".
`web/__tests__/embedded-user-id-store.test.tsx` › "clears embedded user id when system
variable is absent".
Gap: in `web/app/(webapp)/_components/__tests__/splash.spec.tsx`, keep the same
layout mounted and change the embedded ID from A to B. With an immediate status
reply, the mock receives passport requests for A and B. Holding the first reply
until the new ID is ready leaves only B. Repeat with the ID removed.
`web/service/share.spec.ts` › "shares an in-flight passport request for the same environment".
Gap: keep the real request sharing in the same layout test and delay A’s
passport reply instead of its status. With a fake client returning the requested ID
as a marker, B now publishes A’s marker. Including the effective user in the
in-flight key gives separate calls and only B’s marker is published.
Gap: in `web/context/__tests__/console-bootstrap.spec.tsx`, replace A's workspace and
permissions with B's under the same keys. With only `QueryClient.clear()` and the
same Jotai provider, the cache holds B but the view still shows A and `agent.create`.
Recreating the store renders B without that permission.
Gap: combine `useWorkflowOrganize` with the draft client in
`web/app/components/workflow-app/hooks/__tests__/use-nodes-sync-draft.spec.ts`.
While the engine loads, rename a child and complete its save. Finishing layout currently
restores the old title on the canvas and in history, then posts it with the rename's hash.
`web/app/components/base/chat/chat-with-history/__tests__/hooks.spec.tsx` › "should update
the pinned list when renaming a pinned conversation", "rebases an in-flight manual rename
rollback baseline when a generated title arrives and restores it on failure".
Gap: commit the generated title first but delay its response until a manual rename succeeds.
The sidebar currently reverts to the generated title until the next list read restores the
saved manual name. Test the opposite commit order separately.
`web/service/webapp/__tests__/webapp-query.spec.ts` › "scopes queryOptions and
infiniteOptions from context without breaking prefix invalidation".
`web/app/components/base/chat/chat-with-history/__tests__/chat-wrapper-connections.browser.spec.tsx`
› "rechecks and confirms installed app connections when starting another unsent chat".
`web/app/components/workflow/panel/debug-and-preview/__tests__/checklist.browser.spec.tsx`
› "explains the checklist error and blocks sending and regeneration in an open Preview".
Gap: start regeneration with a valid graph. Introduce an error during the connection
check, then let the check succeed. Expect zero sends, compared with one for an unchanged
graph. Removing the second guard still passes the initially invalid case.
`web/service/console/__tests__/platform-policies.spec.ts` › "%s waits for the reloaded profile
and skips the fallback", "%s keeps the profile when the sign-in is refused", "%s does not
refetch the Console profile after End User sign-in".
`web/app/(auth)/signin/check-code/__tests__/page.spec.tsx` › "should resolve an
inactive profile query before navigating to the console home". The policy tests
keep the key observed, so they still pass if the page drops its explicit read.
`web/app/(console)/app/[appId]/__tests__/layout.spec.tsx` › "uses a fresh server QueryClient per
request so failed requests never leak cached app data".
`web/app/components/tools/edit-custom-collection-modal/__tests__/index.spec.tsx` ›
"should save a valid custom collection".
Gap: parse Swagger then OpenAPI, edit the provider name and resolve in reverse. Save currently
pairs the OpenAPI text with `swagger`. Check that the name survives and the type and parameters
belong to the latest text. Repeat with a late rejection.
`web/app/components/workflow/run/__tests__/index.spec.tsx` › "keeps the latest refresh when
requests for the same record resolve out of order".
`web/features/agent-v2/external-agent/workflow-preview/__tests__/last-run.browser.spec.tsx` ›
"keeps the last run after a task edit and hides the old result after rebinding and reloading".
`api/tests/unit_tests/repositories/external_agents/test_workflow_bindings.py` ›
`test_sync_external_has_no_native_snapshot_and_real_change_alone_rotates_epoch`.
`web/features/agent-v2/agent-editor/preview/__tests__/chat.spec.tsx` › "reports completion
when continuing a loaded conversation with microtask query notifications",
"preserves unsent text when history refreshes (existing messages: %s)".
Gap: append a remote reply while typing and check the visible tail and the next
`parent_message_id`. Before a local send both follow the new reply. After a local
completion both stay on the local reply even when the query receives the new one.
`web/app/components/workflow/nodes/agent-v2/__tests__/external-execution.spec.ts` › "requires
both the agent identity and a start time after the binding second for an untracked run".
`web/service/__tests__/event-stream.spec.ts` › "stops delivering a public WebApp stream after an
account switch".
`web/service/webapp-auth.spec.ts` › "clears account credentials and retains guest history after
a %s logout failure", "keeps another tab’s newer account when the old logout finishes with $0",
"does not send an old logout under an account that signs in while its client loads".
`web/service/share-queries.spec.tsx` › "should always consider data stale to ensure fresh
data on conversation switch (GitHub #30378)".
`web/service/console/__tests__/freshness-policies.spec.ts` › "drops credential forms from
the cache once they close" checks the options.
Gap: in `web/app/components/base/chat/chat/answer/__tests__/operation.spec.tsx`, submit
Like followed by Dislike. Complete them in reverse order, then supply Dislike as the
saved value. Like stays selected. Test each role and keep the other rating unchanged.
`web/app/components/app/log/__tests__/list.spec.tsx` › "adds, edits and removes an annotation from a conversation answer".
Gap: after Add changes to Edit, close the conversation and wait for unmount.
Reopen immediately. Add returns without a new messages request.
After eviction, the next read returns the annotation and the button shows Edit.
Gap: close and synchronously reopen the same provider credential through its dialog handle.
Delay the second read. Save currently accepts the old endpoint before that read completes.
Waiting for eviction before reopening leaves Save disabled until the new endpoint arrives.
Gap: in `web/features/agent-v2/agent-editor/__tests__/workflow-panel.spec.tsx`, finish a
Preview answer, start a Build and confirm discarding it to return to Preview. The answer
currently disappears despite the unchanged Preview conversation ID. Check the same round
trip without a Build as a control.
Gap: in `web/app/account/account-page/__tests__/email-change-modal.spec.tsx`, start checking
A, edit to B and return to A. Resolve the first check as available while the second is
pending or after it reports a conflict. Today either order enables sending a code.
Gap: in `web/app/components/app/configuration/config/automatic/__tests__/generator-reflow.browser.spec.tsx`,
start generation A, dismiss the dialog, reopen it and start B before A
finishes. Resolve both orders and check the visible version and the
value passed to Apply. With A first, the dialog currently applies A
even after B arrives. Repeat with A finished before dismissal.
Gap: in `web/service/refresh-token.spec.ts`, finish refresh A, start B and advance past A's
deadline. B must still hold the lock. Today the timeout left by A clears both shared markers.
`web/service/http-error.spec.ts` › "keeps the session when token refresh fails with transient HTTP %s"
stubs refresh. Gap: overlap two Console profile reads that return 401 with one real
refresh handler. Return 429 or 503 for the refresh. Only the first read reports that
status. The second repeats the read and reports 401. With a successful refresh, both
reads retry and succeed.

### DIFY-WEB-15 — Prefetch only side-effect-free reads the destination can reuse

**Rule.** Before prefetching, check what the server does on read. A read that records a visit
or changes state MUST wait for the user to open the destination. For a safe read, share the
destination's query options, parameters and freshness policy. Apply the destination's edition,
feature and permission checks to each read, even if the link itself is available in every
edition. Check route preloading and data prefetch separately. Hover-triggered data reads MUST
skip brief pointer crossings, disabled targets and the current route. Support keyboard focus
too. Verify reuse across overlapping hover and focus, then on mount. Count network reads
separately from intent callbacks. Debouncing one input cannot deduplicate the other.
Open the destination while the first read is pending as well as after it
settles. A shared helper that saves only completed results cannot coalesce
concurrent misses. Verify which returned states are reusable and for how long.
On opening a view, independent reads MAY overlap once their IDs, permissions and active mode
are known. Initialising an editable draft MUST wait for every input that defines its baseline.
For server rendering, distinguish required session data from optional navigation data.
Check both failure and delay. Catching a rejected prefetch lets rendering recover but
waiting for it still puts that read on the critical path.
When streaming an unfinished read, hydrate a separate client before it
settles. Verify that the destination receives the server result without
starting another read. A `pending` entry alone can describe a disabled
query with no request in flight.

**Why.** Moving the pointer down a list can mark unseen items as read or start one request per
row. A different key or an unconditional refetch on mount makes the user wait for the same data
twice. Serial reads add latency even when only the editor needs both results. Initialising from
the first result alone can hide a draft that arrives second.

**Evidence.**

- `1fbdf6b465b` refactor(web): setup status caching (#30798) fetched setup
  alongside system features. The initializer called the same helper outside
  the query. It reused a saved `finished` result but duplicated a pending read.
  #35394 removed the provider's speculative request.
- `f00d0329d4f` perf(web): prefetch app links on intent (#40133) — enabled route preloading
  on hover or focus. `9888fe5224e` perf(web): add debounced intent prefetching for navigation
  hotspots (#47598) — added a separate delayed read for app details and excluded log details
  because reading them marks them as seen.
- `82dd2cdd946` refactor(web): adopt @langgenius/dify-ui/use-timeout in core hooks and
  components (#47977) — kept separate hover and focus timers so cancelling one preserves
  the other. Both can fire for the same link.
- `d43e498df5e` perf(web): share static route query options and add MainNav intent prefetching
  (#47601) — navigation and destination pages now build identical keys from remembered filters.
- `a82bfa7eee1` perf(web): avoid redundant skills list refetch on mount after intent prefetch
  (#47621) — replaced an unconditional refresh with invalidation when the reference count changes.
- `92629068d2f` fix(web): restrict Access Point deployment queries to Enterprise (#47728) —
  kept shared reads available and gated the environment request on both hover and mount.
- `890e5aa294a` refactor(web): align query client ownership (#40024)
  moved Home's handling of pending queries into the shared factory. Each
  server client starts empty. System features share a client within a request.
- `d4d2a4a9885` fix(web): prefetch skill feature flag for initial navigation (#41731) —
  fetched the flag alongside the profile. Failure omits the flag from hydration.
- `751023c107a` perf(agent-v2): flatten build draft request waterfalls (#41816) — started the
  permitted build draft read alongside the composer, kept it out of preview and waited for both
  before initialising the editor.

**Test case.** `web/app/components/app/log/__tests__/list.spec.tsx` › "does not prefetch chat
conversation detail on hover or focus so unread logs stay unread until opened".
`web/app/components/app-sidebar/__tests__/app-detail-section.browser.spec.tsx` › "prefetches
target tab queries on sustained hover and skips active tabs, fast sweeps, and fresh cache hits".
`web/app/(console)/__tests__/hydration-boundary.spec.tsx` › "hydrates the initial skill flag
as %s without fetching it again".
`web/app/__tests__/get-query-client.spec.ts` › "includes pending queries in dehydrated state".
Gap: drop only the promise from the pending entry before hydration. The
status assertion still passes, but the destination starts a second read.
Return different values from the two readers and check which one appears.
Gap: hold the features response until the other three reads settle. The shell still waits
for that response, even though its rejection leaves the shell usable.
`web/features/skills/__tests__/page.spec.tsx` › "renders a fresh prefetched skills list without
refetching on mount".
`web/features/agent-v2/agent-editor/__tests__/page.spec.tsx` › "checks the build draft while
waiting for the composer", "waits for the active build draft before initializing the editor",
"restores Preview from the URL without querying a build draft".
`web/features/home/continue-work/__tests__/item.browser.spec.tsx` › "prefetches app detail on
sustained hover or focus and skips preview-only recent apps".
`web/app/components/app-sidebar/__tests__/access-point-prefetch.browser.spec.tsx` › "prefetches
the Access Point queries available in %s on hover".
Gap: hold the detail response open in the sidebar prefetch test. Mount
the destination before releasing it. Expect one request across the two
consumers, then invalidate and check that the destination reads again.
Gap: in `web/hooks/use-prefetch-on-intent.spec.tsx`, focus a hovered link after 50ms and
resolve the first read before the second timer fires. Both callbacks currently run. A
60s freshness window gives one read, while `staleTime: 0` gives two. Check against the
destination's actual freshness needs.
`web/app/components/app/access-point/__tests__/environment-tabs.browser.spec.tsx` › "shows
built-in access points without requesting deployment environments on %s".

### DIFY-WEB-16 — Distinguish a failed event stream from a cancelled or completed one

**Rule.** A stream consumer MUST use the shared dispatcher to distinguish transport failure,
invalid frames, explicit error events and normal completion. A terminal failure ends delivery
and reaches one error presenter (DIFY-WEB-07). Later frames or end of input MUST NOT turn that
failure into success. Classify the frame independently of whether it supplies a nonempty
message. A failed run MUST settle outstanding progress on its traces, nodes and edges.
Keep successful steps intact. A later error for that run may fill an absent reason without
replacing a specific one. A deliberate abort stays quiet. An unknown event with a valid name may
be skipped if the protocol allows extensions. Guard **every** event that can settle the UI
with the current request identity (DIFY-WEB-14). Apply the same guard
before accepting a partial result, a replacement or a task ID. A local
deadline can free the input while the first stream still delivers data.
Completing each attempt once cannot prevent the second from reporting
the first attempt's content. A specialised message handler can release
the input before the stream closes. Scope follow-up reads and their error fallbacks to
the answer that requested them. Stopping one run MUST NOT disable follow-ups for the next.
A pause can outlive its connection. Resume through
the original API and environment with the same run ID and the required snapshot options.
Reconcile snapshots by field. A terminal run may precede its saved answer. When output
moderation applies, keep the moderated text or wait for the matching saved message.
A raw run output MUST NOT become the displayed fallback. Retain a pause reason missing
from a partial snapshot until a newer state supersedes it.

**Why.** A stream can start successfully and fail halfway through. Treating every closed
connection as success leaves a truncated answer on screen. Reporting cancellation as a failure
shows an error every time someone presses Stop.

**Evidence.**

- `2d0d3365ed5` fix: buffer not return event show errors (#149) — the parser missed errors
  without an event field. `ea708e7a325` fix(web): add null check for SSE stream bufferObj to
  prevent TypeError (#30131) — a valid JSON null also needed handling before field access.
- `7fdd9643797` fix: frontend handle sometimes server not generate the wrong follow up
  data struct (#7916) — cleared suggestions on rejection. The preview still writes the
  fallback even when another answer has already loaded its suggestions.
- `3f3b788356a` fix(web): correct responding state after annotation reply completed
  (#33173) — a reply from an annotation returns early from `onMessageEnd` and must
  end the wait for that answer.
- `f962c9e47af` fix(web): settle running nodes after workflow failure (#39173) —
  updated the canvas and trace on stream error. `54aced9e205` fix: display workflow run
  errors in the result panel (#39746) — kept the first nonempty failure reason.
- `52857dc0a60` feat: allow users to specify timeout for text generations
  and workflows by environment variable (#8395) warned on late completion
  or error. Individual text chunks and replacements can still update the
  same result after the next request starts.
- `bbc31a34031` fix: text generation web app keeps loading after timeout (#39268) —
  processed a late finish without completing the request twice. Only the timeout path
  checks failed status independently of the error text.
- `239e09473e8` fix(web): preserve public workflow SSE reconnect after pause (#33552) —
  propagated the WebApp source to the event request, which otherwise used the console route.
- `435676afd0a` fix: show external agent answers in Chatflow preview (#47781) — checked
  the saved message's run ID and discarded late replies after restart. `e7c7e6e8b56` fix:
  correct external agent navigation and trace loading (#48048) — preserved an external
  wait across incomplete snapshots and retired it at a human input pause.
- `dbe10799e38` fix: user cancel conversation show error (#558) — silenced user aborts in the
  request and read paths. `9177a7fe0d6` refactor(web): stream completion and workflow generator
  events through contract clients (#47054) — centralised frame dispatch and abort handling in
  `web/service/event-stream.ts`.

**Test case.** `web/service/__tests__/event-stream.spec.ts` › "ends the stream on an error frame
and reports it once", "reports non-object frames as invalid data", "warns about unknown events
and keeps reading", "reports network errors and stays quiet about aborts".
`web/service/__tests__/workflow-events.spec.ts` › "resumes console workflow run events with
the state snapshot", "keeps the WebApp API path and stream query on $page".
`web/app/components/share/text-generation/result/hooks/__tests__/use-result-sender.hitl-v2.spec.ts`
› "keeps %s workflow events on the existing non-public route".
`web/app/components/workflow/panel/debug-and-preview/__tests__/hooks/sse-callbacks.spec.ts` ›
"preserves streamed moderated text when the snapshot only contains the raw answer",
"discards a saved reply that arrives after the preview restarts",
"keeps the external wait through snapshot reads until a human input pause",
"should set suggestedQuestions to empty array when fetch fails".
`web/app/components/workflow/hooks/use-workflow-run-event/__tests__/use-workflow-failed.spec.ts`
› "settles active workflow and canvas state as failed",
"keeps the workflow_finished error when a generic error arrives later".
Gap: leave a step running and deliver a failed `workflow_finished` before the stream
error. The run fails but the step, trace and edge stay running. The error alone settles them.
Gap: in `web/app/components/share/text-generation/result/hooks/__tests__/use-result-sender.spec.ts`,
send an installed app's failed finish with empty error text. Before timeout the sender
reports success. After timeout it records failure. Also start B after A times out.
A's late failed finish can mark B failed while B is still responding.
Gap: repeat with text completion. Send B's last chunk, then A's delayed
chunk or replacement, then finish B. Check B's successful callback
argument as well as its message ID. Today the ID belongs to B and the
answer to A. Deliver A's chunk before B's first chunk too. The answer
then belongs to B but the active task ID can belong to A.
Gap: omit `message` or send it empty on an explicit error frame. The dispatcher still
ends the stream with an error but calls `onData` in place of `onError`.
Gap: let B's suggestions load before A's in the same preview. A's success currently
replaces B's suggestions and A's failure clears them. Restart after A and send B again.
The ordinary send path keeps the stop flag and skips B's suggestion request.
Gap: in `web/app/components/base/chat/chat/__tests__/hooks.spec.tsx`, stop A, start B,
then let A's iterator deliver a buffered `message_end` with `annotation_reply`. In this
sequence the old answer currently replaces B on screen and clears B's responding state.
Check an active annotation reply separately, before any error or stream completion.
Gap: in the same hook, finish a resumed run and hold its suggestion read open.
Complete a second run before releasing the first read. Unlike a fresh send, resume
currently replaces the new suggestions on late success and clears them on late
failure. Both paths call the old settlement callback. Also check a restart while
the read is pending, even when the reader ignores its abort signal.

### DIFY-WEB-17 — Match concurrent and replayed updates by execution identity

**Rule.** An update to an existing operation MUST identify the individual invocation it belongs
to. Use that identity for state updates and for the rendered row. Neither the operation's name,
its definition ID nor the most recent row identifies a particular invocation. Live updates,
reconnect snapshots and restored history MUST agree on identity. Replaying a snapshot updates
the matching entry once and preserves any more recent terminal state. Across overlapping
batches, merge each result into the latest collection. A later sibling update MUST preserve
both successes and failures. Allocate identities that stay unique across batches.

If a command must survive reload, record its scoped identity before dispatch.
A pending request has an unknown outcome on restore. Check the receipt for
that invocation before offering a retry. Another action on the same task
cannot confirm it. Apply DIFY-DATA-12 to any replay.

Keep the provider, job and selected results together. On switching providers
or starting a replacement job, retire the old selection or keep it explicitly
bound to the previous job. A failed retry MUST NOT associate the previous
results with the new job. Check the identity when updating the parent form,
even if the component that started the request has unmounted.
For a picker backed by an external account, include the account in
the request identity. Build the submitted selection from the same
workspace and result set that supplied the visible row. A page ID
alone may be unique only within its workspace.
Scope the continuation cursor to the same account, bucket and folder.
Changing any of them starts a fresh listing. If another request is
in flight, ensure that the new listing still starts and that a late
response cannot populate it.

Removing or replacing an upload MUST retire its callbacks immediately. A
server file ID proves acceptance, but only the current selection may enable
submission. Two files with the same name can have different contents.

When a picker remounts but the form keeps the list, check each result
against the form's current selection. The old picker can still hold a
reference to a list that contains an item removed in the new picker.

Scope each upload to the draft that selected it. Saving and continuing
with a blank draft MUST retire callbacks owned by the previous draft.
Remounting the file picker alone leaves callbacks that can still update
the parent form. Check the next request as well as the visible files.

For a separate upload and apply flow, identify both the staged file and
the submission that consumed it. Selecting a replacement MUST retire the
previous Apply action while the new file is pending. Completing a save may
clear only the selection it submitted. Test both completion orders.

A terminal event MUST retire actions for that invocation as well as
update its label. A later snapshot cannot restore those actions without
an explicit transition. Keep the server's final check on submission.

Check ownership on each stream callback that changes the conversation
or the task targeted by Stop. Aborting the transport can leave decoded
frames awaiting delivery. Guarding only completion leaves those updates
free to change the new conversation.

When continuing a thread or retrying from history, resolve the server reference for the
selected branch or attachment. Never send a local placeholder as the parent or substitute
a message-file row ID for a supplied upload ID. Keep legacy identifier fallbacks specific
to the source representation. Resolve a visible row by message ID before changing the
underlying history. Regenerated branches and opening statements shift the visible index.
Distinguish a parent arriving later in the batch from one outside the loaded page.
If orphaned branches are shown at the root, compute positions, counts and navigation
from the same visible siblings. Keep the original parent IDs for reassembly.
When several branches can resume, define how to select one. Visiting a child
after its parent gives it priority only within that branch.
Resolve a loop row by parallel run ID or its recorded loop index, including zero.
Keep its duration, variables and expansion state together when earlier rows arrive.
For historical records use the model and parameters recorded for that run. A current
catalog can enrich the label, but removing a model must not erase its recorded identity.

**Why.** Two calls may finish in the opposite order to their starts. Appending to the last row
puts one call's output under another. Replaying a start can duplicate a row or reopen a completed
request.

**Evidence.**

- `aae4a0013f9` fix(builder): wire task lifecycle, Fix recovery and file context
  (#45204) on `feat/dify-builder` persisted the session, action, version and
  expected target before sending a Fix decision. The same subscription
  reached main in #47022.
- `14d1b3f9b35` feat: multimodal support (image) (#27793) introduced
  image attachments for segments. Saving a segment resets its uploader.
  A late upload can still write its ID into the next segment.
- `714722bb2d0` fix: 'next' button unresponsive when uploading additional documents before
  previous batch completes (#2991) — looked up the pending file in the current collection
  when a request settled. A captured list had lost later additions.
- `5c5f61b2aae` fix(dataset): CELERY_BROKER uses amqp rabbitmq. When adding
  document segments in batches and uploading large files, the status will
  always remain stuck at "In batch processing" #22709 (#23038) — passed
  the upload ID to the worker and enabled Run once an ID arrived.
- `30286dac394` fix: improve customization settings accessibility (#44492) — tracked
  the upload through its response, even at 100%. A previous logo can still be staged.
- `59a32aaae69` fix: exclude failed answer when sending messages (#9835) — skipped answer
  placeholders when finding the parent of the next question.
- `d84fa4d1549` fix: with file conversation second chat raise error (#15097) — distinguished
  persisted form inputs from the uploader's local file objects on the next turn.
- `aead48726e8` fix: cannot regenerate with image(#15060) (#16611) — carried the upload ID
  from the message record through history restoration to the next request.
- `3b3c25273a8` fix: guard chat tree against out-of-order parents (#38590) —
  indexed the batch and buffered children whose parents arrived later. A missing
  parent promotes the child to a root but the old parent still determines its index.
- `688005d9fc6` fix(web): apply log annotations to the displayed branch (#43238) —
  mapped the visible answer back to the full collection and ignored missing targets.
- `8eae6439114` Fix App logs page modal show different model icon. (#1224) — replaced
  a fixed icon with the logged provider and model. `ff2a4a6fcd5` Fix: model params in
  logs (#11298) — read the preset comparison values from the recorded model too.
- `330dc2fd440` fix: iteration log index error (#14855) — preserved iteration zero.
  `5d4d60bb95d` fix(web): assign in-progress tracing items to latest loop/iteration
  record (#34661) — used the run key for variables and duration after rows were compacted.
- `f8145480fc0` fix: parallel id caused append to wrong branch (#17794) — the log formatter
  located the branch's start node before attaching results.
- `aa0924a4a77` fix(web): merge parallel tool results into their own agent thoughts (#43843) —
  looked up the originating thought by ID on initial and resumed streams.
- `75989efed3c` fix(workflow): track human input forms by execution identity (#42819) — keyed
  submissions by form ID so completing one left its sibling open.
- `7647b9dd047` fix: preserve workflow traces across execution rounds (#47749) — matched replayed
  child traces by execution ID even when a snapshot supplied different branch metadata.
  Loop and iteration containers use the canvas ID to join live and persisted representations.

**Test case.** `web/app/components/base/chat/chat/__tests__/hooks.spec.tsx` › "should merge each
parallel tool result into its thought after a resumed stream".
`web/app/components/base/chat/__tests__/utils.spec.ts` › "getLastAnswer returns the last valid
answer from a list", "getLastAnswer returns null if no valid answer",
"buildChatItemTree keeps out-of-order children under their parent when the parent appears later".
`web/app/components/base/chat/embedded-chatbot/__tests__/chat-wrapper.spec.tsx`
› "resumes the deepest paused workflow once for the loaded conversation".
Gap: deliver two branches after mount, one paused at its root answer and one a turn
deeper. Swap their order. The last branch currently wins in either order. Assert the
chosen conversation, visible question and subscription together on another delivery.
Gap: run `getThreadMessages` on the tree built from `multiRootNodesMessages.slice(4)`.
All three displayed roots have index zero. Answer 4 points to itself as the next sibling.
`web/features/dify-builder/__tests__/flows.spec.tsx` › "recovers lost %s response through
authenticated GET after a real Provider remount". Gap: restore from storage captured
at dispatch, before rejection or unmount. Assert one receipt lookup and no second
write. Removing the pending write still passes the remount test because cleanup
or rejection can persist the identity later.
`web/app/components/base/file-uploader/__tests__/utils.spec.ts` › "restores file identity,
metadata and preview URL from the response".
`web/app/components/base/chat/chat/answer/human-input-content/__tests__/form-state.spec.ts` ›
"accepts submitted replay without a pending form and ignores its later timeout".
`web/app/components/base/chat/chat/answer/human-input-content/__tests__/human-input-form.browser.spec.tsx`
› "updates the visible delivery guidance and expiration state through owner props".
Gap: apply the timeout event to a displayed form and try its action.
The expired label appears but Approve still calls the submit handler.
At the exact deadline the label still describes a future expiry.
`api/tests/unit_tests/services/test_human_input_service.py` ›
`test_ensure_form_active_errors` checks service rejection. Include the
exact deadline and verify no write or resume dispatch in either case.
`web/app/components/workflow/panel/debug-and-preview/__tests__/hooks/sse-callbacks.spec.ts` ›
"replays the same execution without duplicating its trace or losing extras".
`web/app/components/app/configuration/debug/debug-with-single-model/__tests__/index.spec.tsx`
› “restarts through the parent ref and sends the next message without the previous conversation”.
Gap: hold a decoded frame from the first request. Restart, show the second
answer and release the first frame. Check the visible exchange and the task
ID sent by Stop. The late data can replace both, even though a late completion
is ignored. Repeat with the first frame released before restart.
Gap: interrupt replay after the start of an already completed execution. The preview
keeps a single row but marks it running until another finish arrives. Replaying a stale
form request after submission also leaves the same form in both lists. Verify which
transitions the stream permits and check the snapshot handoff (DIFY-DATA-21).
`web/app/components/base/chat/chat/__tests__/utils.spec.ts` › "processes multiFiles using
transfer_method logic".
`web/app/components/app/log/__tests__/list.spec.tsx` › "removes the annotation of the
displayed answer when the conversation has regenerated answers".
`web/app/components/app/log/__tests__/model-info.spec.tsx` › "reveals the recorded
parameters and preserves zero and multiple stop values".
Gap: open a chat log after removing its model from the catalog. The recorded model name
currently disappears when `ModelInfo` cannot find a matching catalog entry.
`web/app/components/workflow/run/loop-log/__tests__/loop-result-panel.spec.tsx` ›
"resolves compacted loop rows using execution metadata $metadata".
Gap: expand loop index 2 in `web/app/components/workflow/run/__tests__/tracing-panel.spec.tsx`
then supply the missing index 0 before it. Expansion currently moves to index 0.
Gap: in `web/app/components/workflow/run/utils/format-log/parallel/__tests__/index.spec.ts`,
start A then B under the same parallel ID and append A's child last. The existing case
targets B, where the old last-started-branch lookup produces the same grouping.
Gap: Pass a stored local file with distinct `upload_file_id` and legacy `related_id` to
`getProcessedInputs`. Verify the explicit upload ID wins. `processInputFileFromServer`
currently maps only `related_id`.
`web/app/components/datasets/documents/detail/__tests__/new-segment.spec.tsx`
› "includes only uploaded attachment IDs in the creation request".
Gap: keep Add another enabled, save A during an upload and finish the
upload while editing B. B shows no image but submits A's file ID.
Check both stored associations, including when the first transfer
reaches 100% before the server returns the ID.
`web/app/components/datasets/documents/detail/batch-modal/__tests__/index.spec.tsx`
› "disables running again after removing the selected CSV".
Gap: remove A while uploading, then let A succeed. Run becomes enabled.
Replace A with a different file of the same name and deliver B before A.
The batch request sends A's ID. Expect no import after removal and only B
after replacement, in either completion order.
`web/app/components/custom/custom-web-app-brand/__tests__/index.spec.tsx`
› "announces uploading and waits for the response at %s percent",
"cancels an upload, accepts the same file again, then applies and restores the logo".
Gap: stage A and select B. At 100% before B's response, Apply still sends A's ID.
If B succeeds before A's save finishes, Apply disappears. In the opposite order
B can still be applied.
`web/app/components/datasets/create/__tests__/index.spec.tsx`
› "keeps uploaded files when returning to the source step, then carries the creation result into indexing".
Gap: start A, switch to Notion and back, remove A and finish B. Deliver A last.
The form currently submits A's ID even when both names match. With no B,
A reappears and can be submitted. Check the persisted source ID as well.
Also remove an accepted file while its preview is open or still loading.
Upload a different file under the same name. The form submits the new ID
but continues to display the old content until the new preview is requested.
The same suite covers "carries the selected crawl provider, job, pages and edited options into document creation".
Gap: start Jina, switch to Firecrawl and finish Firecrawl first. Deliver the
old Jina status last. The request now pairs the Firecrawl job with the Jina
URL. The document can be saved but the job has no page at that URL.
Also fail a second Firecrawl job and check that Next cannot submit the first
job’s URL against the failed job.
`web/app/components/datasets/documents/create-from-pipeline/data-source/website-crawl/__tests__/index.spec.tsx`
› "shows a stream error and clears it after a successful retry: %s".
Gap: reverse the order. Complete a crawl, change the URL and run again.
While the second crawl is pending and again after an error, no page
is visible but Next still submits the previous page.
`web/app/components/datasets/documents/create-from-pipeline/data-source/online-documents/__tests__/index.spec.tsx`
› "requests documents again with the credential selected in the header".
Gap: switch from A to B and deliver A's result last. Selecting the
visible page submits A's workspace and page with B's credential. Check
the saved document, too. Separately, return two workspaces with the
same page ID. Only the first row is visible but the second is submitted.
`web/app/components/datasets/documents/create-from-pipeline/data-source/online-drive/__tests__/index.spec.tsx`
› "uses cached files, selects them independently and clears selection when opening a folder".
Gap: load a second page, then enter a folder or switch accounts. Both
requests currently carry the root cursor from the first account.
Switch accounts while the very first request is pending and let it finish.
The second account receives no listing request. A file from the first
can be saved against the second account.
Gap: In `web/app/components/datasets/create/file-uploader/hooks/use-file-items-upload.ts`,
add A then B before either settles. Fail B, complete A and assert B stays failed. Repeat
with a frozen clock and require distinct row IDs. The current hook can reset B to zero
progress and uses the batch index and timestamp as the ID.

### DIFY-WEB-18 — Apply the base path once and preserve unrelated URL components

**Rule.** Internal navigation MUST pass an application-relative route to a router that supplies
the deployment prefix. For navigation between the Console and Web App, use
the destination's configured prefix even on the same origin. A router may still
prepend the source prefix to `target="_blank"` links.
When the browser resolves a URL directly (a new tab, a redirect or a
worker), its builder MUST include the configured base path once. For responsive media,
check every candidate the browser can select, including the fallback.
Resolve deployment paths where the resource is chosen. Leave external
origins, `blob:` and `data:` URLs intact. A document-wide observer cannot
infer the original reference from the browser's resolved `src`. Writing
the same attribute can trigger the observer again.
For a link the server already
built with that prefix, supply only a missing origin when an absolute URL is required.
An embed runs on the host page. Resolve relative deployment URLs before generating
its script source and configuration so both target the intended Web App. A dialog that
writes browser history MUST read back the prefixed detail path on traversal and restore
the full catalog location on close. Check
both empty and nonempty base paths and preserve the target's query and fragment. Before
redirecting on an error, check whether the current route already handles that error. A changed
return query alone MUST NOT send a recovery page back to itself.
Keep same-deployment redirects relative to the origin. Never build the browser's
destination from the incoming server request's origin, which can name an internal proxy.
Validate return targets separately (DIFY-SEC-15). Server-side reads need an absolute
base reachable by that service. A relative browser prefix alone cannot supply one.

Match routes and extract resource IDs from the pathname alone, for relative and absolute
links alike. Prefer an explicit valid ID over one inferred from a link.
When moving App Router files, verify public paths, parallel slots and layout consumers
separately. Renaming a route group can change the selected layout segments without
changing a URL. Derive test segments independently from the route tree (DIFY-TEST-05).
When adding a download parameter, inspect the
query alone and preserve unrelated signed values, the fragment and any protocol-relative
form. An explicit download action can override a preview preference. A link that supplies
only a default MUST respect an explicit choice. Preserve that choice when renewing a
signature. Check the parameter name and value before carrying it to the new URL.
For a nested URL, decode each query layer once. Parse the inner URL before reading its
search parameters. A second `?` may belong to a value, and a fragment cannot supply inputs.

For a validated link, compare the URL passed to the browser across all opening
actions. Pass URL data directly to a React `href`. HTML entity encoding there
changes query keys (see DIFY-SEC-11).
If navigation needs state stored in the current tab, test the handoff as well
as the URL. A middle click bypasses `onClick`. A modified primary click can
update the originating tab even when navigation targets another. For a flow
that requires same-tab setup, make that action explicit (DIFY-UI-09).
Consume a one-time callback before removing it from the URL. Revalidate
a saved code before resuming. A late retry MUST NOT change the destination
after the user starts over (DIFY-WEB-14).

A launch link and its destination MUST agree on how each value is encoded.
Decode the transport first, then parse the declared field type before applying
defaults (DIFY-WEB-04). A fallback encoding must be readable by the destination.
If no compatible encoding is available, surface that limitation before distributing
the link. Test the copied URL with the actual destination reader.

Resolve repeated query keys by the field's contract. Preserve order for lists.
For a scalar, reject duplicates or apply a defined precedence in URL order.
When decoding in parallel, collect the results by input position and publish
them together. Decoder completion order MUST NOT decide which value wins.

**Why.** A route can work at the origin root and fail under a subdirectory. An omitted prefix
sends the browser outside the deployment. A doubled prefix points to a route that does not exist.

**Evidence.**

- `efad1e4790a` Modifying the preview of the uploaded avatar will freeze,
  fix the bug… (#20202) excluded blob and data previews from an image
  observer that repeatedly set an unchanged URL. It still rewrote remote
  images. #24201 excluded HTTP URLs, including resolved local paths.
  #39545 removed the observer.
- `284ef52bba8` feat: passing the inputs values using `difyChatbotConfig`
  (#6376) returned a map before its asynchronous decoders had filled it.
  `cade0f65e26` fix: reset inputs when reset conversation (#16233) waited for
  every decoder. `35bafb32357` fix: the error occurring when passing inputs
  on iOS devices and some … (#16534) converted the iterator to an array first.
  `15800c61089` feat: Embedded chat window supports userVariables configuration.
  (#20983) used the same concurrent writes for another namespace. Joining the
  decoders prevents an early return but still lets the last one to finish
  overwrite a repeated key.
- `9cca605bac5` chore: improve bool input of start node (#26647) honoured
  configured checkbox defaults in chat. `af754f497a2` chore: add query
  generator before lauch webapp (#35416) wrote checkbox values as strings.
  The workflow reader converts both strings. The chat readers still expect
  a boolean. The iframe writer can also send plain Base64 to a gzip reader.
- `7ba068c3e40` fix: self host embedding missing base url config (#1116) — passed
  the self-hosted URL to the widget as well as the script loader.
- `bbf513a2cd4` Fix appURL construction when basePath is empty (#19234) — removed the extra
  slash in generated links.
- `af12cf1bf66` fix_invitation-link.tsx_url_more_basepath_bug (#19453) — kept the server's
  path intact when displaying and copying an invitation.
- `5985055aef7` Fix: Remove `${basePath}` from the `<Link>` tag's href attribute. (#22636) —
  links and router calls already applied the prefix.
- `3bd990aa56a` refactor(web): standardize Next.js App Router route groups and private
  folders (#47961) — moved published routes to `(webapp)` and changed the segment
  used to select the analytics runtime.
- `fb6f05c2676` fix: infinite jump to login url (#27178) — checked the current pathname
  before redirecting to setup or sign-in, avoiding repeated navigation as the query changed.
- `f46c03460e5` fix(auth): avoid leaking request origin in refresh redirects (#36847) — sent
  a path in `Location` and took the upstream refresh URL from server configuration.
- `1b37635f925` fix: configure server console api url (#36958) — let the web service
  reach the API over the Compose network independently of the browser's address.
- `a9324133144` fix: Incorrect URL Parameter Parsing Causes user_id Retrieval Error (#25261)
  — read system variables from the redirect target. An extra decode turned encoded `+` into
  a space on the next query parse. The current reader skips that decode but still splits on `?`.
- `38e831c1b31` fix: improve note node (#35461) read the clicked link's
  `href` for modified clicks. The existing link toolbar still applied HTML escaping.
- `374bdb7cdd7` feat(device-flow): redirect SSO-complete failures to a dedicated
  device error view (#38185) retained the code in the error view and checked
  it again on request.
- `c8e29d9a7d4` fix(web): preserve link semantics in button-styled navigation
  (#41312) made device sign-in a link but kept its return path in a click handler.
- `449b46b8634` fix(web): download markdown file-preview links as attachments (#38030) —
  added a missing flag once, preserving protocol-relative links and fragments.
- `edcfd7761b6` if as_attachment is in the url, add it to the sign_url (#18930) —
  carried download mode into refreshed message links by searching the entire URL.
- `8c5dd51446e` fix(web): open embedded recommend banner templates in the detail dialog
  (#42063) — added a fallback that looks up a plugin by its link when the card lacks a
  qualified ID. Only the absolute URL branch extracted the pathname.
- `bad3a868160` feat(marketplace): use stable template UUID links in the Dify embed
  (#42172) — made links independent of template names. The native history writer and
  reader both assume `/templates` at the origin root.
- `96f7e3fee55` feat(web): add End User Auth flows (SNP-910) (#47264) used a native
  anchor for Visited apps. Build your own app still goes through the Web App router.
- `3960b571029` fix(web): resolve pdf worker url under the configured base path (#42956) —
  both previews loaded the worker from the origin root until they supplied the prefix.
- `161724fb17e` Fix/workspace logo style (#17164) — the embedded chat logo added
  density-specific sources rooted at `/logo/` alongside a prefixed fallback.

**Test case.** `web/features/skills/detail/files/__tests__/skill-pdf-preview.spec.tsx` › "should
load the pdf worker from the configured base path", "should load the pdf worker from the origin
root when no base path is configured".
`web/app/components/end-user/layout/__tests__/sidebar.browser.spec.tsx` ›
"keeps the path prefix of a relative Console base URL".
Gap: compile with Web App base `/web`. Console base `/console` produces
`/web/console/create-workspace`, and `/web` produces `/web/web/create-workspace`.
An absolute Console URL works. Also check the opposite direction in
`web/app/components/main-nav/__tests__/visited-apps.browser.spec.tsx` ›
"opens Visited apps outside the account menu using the runtime prefix %s".
`web/app/components/base/analytics-consent/__tests__/cloud-analytics-layout-boundary.spec.tsx`
› "switches console scripts and analytics to the published WebApp runtime on navigation".
Gap: use the group from `web/app/(webapp)/workflow/[token]/page.tsx`. Reverting the
consumer and mocked segments together to `(shareLayout)` still passes the suite.
With the actual group, that change selects Console analytics on a shared host.
Gap: in `web/app/components/app/access-point/__tests__/web-app-card.spec.tsx`, compare
Open, iframe, script source and script configuration. With `APP_WEB_URL` already ending
in the deployment path `/web`, all four currently repeat it. A relative `/webapp/`
also reaches the script configuration unchanged when no prefix is set. Both embed
bundles reject a relative base URL.
Gap: under a nonempty prefix, replace a local image with a remote URL,
a blob preview and an inline image in turn. Observe writes as well as the
final URL. After each replacement, expect no further writes to `src`.
Gap: mount `web/app/components/base/logo/logo-embedded-chat-header.tsx` under `/console`
with assets served only there. Check `currentSrc` and `naturalWidth` at pixel ratios 1,
1.5, 2 and 3. Only 1.5 currently reaches the prefixed image.
`web/app/components/end-user/connections/__tests__/linked-apps-dialog.spec.tsx` › "opens the
linked app in a new tab with the deployment base path applied once".
`web/app/(auth)/device/__tests__/page-terminal.browser.spec.tsx` ›
"links external SSO and preserves the code for console login when SSO is available",
"recovers from the dedicated SSO error $error using the consumed code".
Gap: start two retries for A. Let the second report expiry, enter B and
verify the chooser link carries B. A late valid result for A currently
switches the link back to A.
Gap: try the account link with ordinary, middle and Command-click in macOS
Chromium. With navigation intercepted, the source tab records the return
path for the first and third only. Check the destination in a separate tab too.
`web/service/__tests__/base-request.spec.ts` › "leaves a failed session on the sign-in page
to the sign-in forms".
`web/service/console/server.spec.ts` › "should resolve server console API URLs only from
configured or absolute prefixes".
Gap: set `SERVER_CONSOLE_API_URL` to a relative path. The server config accepts it,
then URL construction throws before the layout can skip prefetch. Check invalid
configuration separately from a missing server origin.
`web/app/auth/refresh/__tests__/route.spec.ts` › "should not leak internal request origin
when redirecting to signin", "should add the base path to an unprefixed internal target after
refresh succeeds".
`web/app/components/header/account-setting/members-page/invitation-results-content/__tests__/invitation-link.spec.tsx`
› "should copy relative url with origin", "should copy absolute url as is".
`web/app/components/base/markdown-blocks/__tests__/link.browser.spec.tsx` › "adds attachment
mode once while preserving file-preview URL shape".
`web/app/components/base/file-uploader/file-uploader-in-chat-input/__tests__/file-image-item.spec.tsx`
› "downloads %s without corrupting the path, signature or fragment".
`web/app/components/base/chat/__tests__/utils.spec.ts` › "merges redirect system variables
and gives redirect values precedence".
Gap: in `web/app/components/workflow/note-node/note-editor/plugins/link-editor-plugin/__tests__/focus.browser.spec.tsx`,
compare a Ctrl-click with the toolbar's Open link for `?q=A&next=a%26b`.
The former passes `next` to `window.open`. The toolbar link's query key is
`amp;next`. A single parameter hides the difference.
Gap: use `web/app/components/app/overview/embedded/__tests__/index.spec.tsx`
to copy an iframe URL, then pass its query to the hook in
`web/app/components/base/chat/embedded-chatbot/__tests__/hooks.spec.tsx`.
Toggle a hidden checkbox away from each possible default. Include numeric
zero and non-ASCII text. With gzip, only the checkbox reverts. Without
`CompressionStream` at the sender, all three inputs revert. The ordinary
chat link also loses the checkbox override. Compare with a workflow link.
Gap: in `web/app/components/base/chat/__tests__/utils.spec.ts`, supply two
gzip values A and B for the same key. Keep the URL fixed and release the two
reads in opposite orders. Ordinary, system and user inputs currently switch
between B and A. Require the same outcome in both runs. With distinct keys,
require both values and no result before the second read completes.
Gap: pass a redirect ending in `?sys.param=T#top`, `?x=a?b&sys.param=T` and `#?sys.param=T`,
where `T` is an encoded compressed value. The first two should use the nested value and the
last should retain the outer one. The current reader fails all three cases.
`web/app/components/plugins/marketplace/templates/__tests__/template-detail-route.browser.spec.tsx`
› "returns from the real template dialog to %s".
Gap: start at `/console/templates/marketing?q=look#tile`. Opening loses `/console`.
Closing restores the query but drops `#tile`. A `popstate` on the prefixed UUID path
leaves the dialog closed. The same path without the prefix opens it.
Gap: in `web/app/components/plugins/marketplace/home/__tests__/home-trending.browser.spec.tsx`,
open a card with a short ID and link `/plugins/org/name?ref=home#popular`. Compare the
lookup with the absolute URL case. The relative link currently puts the query and fragment
in the plugin name.
`web/app/components/base/file-uploader/file-uploader-in-chat-input/__tests__/file-image-item.spec.tsx`
› "downloads %s without corrupting the path, signature or fragment".
Gap: try `/file&as_attachment=demo.png?sign=a%2Fb#page` and
`/x?next=a?as_attachment=false&sign=z#page`. The download helper
currently rewrites the path or the value of `next`. Neither resulting
query contains a download flag.
Gap: `web/app/components/base/markdown-blocks/link.tsx` matches the whole URL. Keep
`https://example.org/redirect?path=/files/id/file-preview` unchanged. On a preview link, a fragment
of `#?as_attachment=false` must not suppress a missing query default.
`api/tests/unit_tests/services/test_message_query_adapters.py` ›
`test_answer_signing_preserves_legacy_url_shapes` checks an enabled download flag.
Gap: compare both modes of `_re_sign_file_url` in `api/factories/file_url_factory.py`.
Message links currently turn both `as_attachment=false` and `note=as_attachment` into
`as_attachment=true`. The `preserve_url` branch keeps the original choices.

### DIFY-WEB-19 — Preserve graph references across copy, import and persistence

**Rule.** When copying a subgraph, map each copied node to a fresh ID, including container
entries and children. Every ID, including a collision fallback, MUST fit the grammar
and length limits of the template reader. Rewrite selectors from their original IDs in a
single mapping step. A new ID can equal another source ID. Use each schema
version's discriminator to separate references from constants. Leave external
references and literal arrays intact even when their shape matches an internal selector. Rebuild edges whose endpoints
both moved to the copy. Apply destination capabilities to all insertion paths, including
snippets and nested nodes. Leave the source intact. Derive parent IDs, membership flags
and child lists from the destination. A child pasted at the root MUST lose its old parent.
Restoring a snapshot of the same graph MUST preserve its node IDs and references.

Validate names against the current declarations at submission, on
rename as well as creation. Exclude only the edited ID. Where persistence
keys declarations by name, reject duplicates before building the map.
Treat renaming a declaration and rewriting its references as one edit.
A matching node only identifies where to look. Match each parameter
by kind and full selector before replacing it. Preserve unrelated
bindings in that node, including paths that would compare equal
if joined with dots.
On rejection restore both without discarding independent later changes.

In a shared session, update the collaborative graph before recording history, scheduling
a save or counting an insertion. On import, replace the matching session's baseline and
discard undo entries from the old graph. If replacement fails, reload the committed
draft before autosave resumes. Merging edits must preserve the shape required by the
node's mode. Verify that each surviving list item occurs exactly once on both replicas.
Replicas can agree on a duplicated item.

Discover and rewrite the same saved references, including nested conditions, interpolated
text and disabled settings. Execution uses only active dependencies.
For a comparison, track references in both operands. A template in the
comparison value can determine the branch just as a direct selector can.
After renaming a source, check that the same inputs still select the same
branch in the saved graph.
Before running or publishing, reject paths
that contradict a known output type, such as a field below a number. A dynamic
object with unknown properties needs a runtime check. When debugging a
container, preserve every independent input through the final request key mapping.
In single-step forms, keep aliases of the same bound selector in sync. Compare nonempty
paths segment by segment. Two unbound inputs are independent.
Resolve nested inputs against the complete draft. A missing field in a fully loaded
object needs an input. A preview can omit a stored field. In that case defer the
check to the server, which MUST reject unresolved dependencies before execution.
Apply explicit values by key presence, even when null (DIFY-ARCH-06).
When regenerating a signature, match surviving inputs by parameter name. Retain their
selectors and types and leave new inputs unbound. If switching modes changes output paths,
remap surviving references on every transition, including after confirmation and on re-entry.

Apply imported variables and features with the graph that uses them. Distinguish omitted
fields in a partial update from explicit empty lists. Resolve bindings against the destination.
When a prompt offers to create missing variables, apply the entire confirmed set once.
Verify both the declarations and the text that references them.
Only report an environment or conversation variable as missing once its catalog is ready
and covers that scope. Where both a picker and an editor validate the same reference,
check that they agree after a rename or deletion. Every mounted reference must receive
each broadcast, including subsequent renames.
Preserve the difference between a direct value and a reference awaiting selection. An explicit
but unresolved reference MUST NOT silently activate an old direct value.
An editor may retain inactive values so the author can switch back.
Check resolution, display and submission against the active source.
An absent selection, a missing variable and a variable that resolves
to an empty list are three different inputs.
Omit a cleared selector only when its field is known to be optional and the empty
value means unconfigured. Preserve nonempty unresolved paths, unknown fields and
empty lists that represent actual values.
When reading a graph with a missing endpoint, skip unresolved neighbours and keep valid
siblings visible. Derive connected handles from the same edges that survive filtering.
After migrating a branch, check that every outgoing edge names a handle the
node can select. A valid destination cannot make a retired handle valid (DIFY-ARCH-12).
A read-only preview MUST render the same handle IDs referenced by
saved edges, including dynamic actions and implicit exits such as timeouts.
When replaying a run, identify the traversed edge by ID and verify both
handles. Without an ID, use a route only if it identifies a unique edge.
A predecessor and successor alone cannot distinguish parallel branches.
Keep a branch's identity stable while editing its ID. Commit a unique ID and its edge
changes together. A temporary collision MUST NOT redirect or delete a sibling's edges.
Apply the same rule to output names. Coalesce keystrokes within one output, never
across outputs of a node. Update references, compatible defaults and inspected values
together. Check uniqueness after normalizing names across sources. A rejected
name may remain in the input for correction, but MUST NOT enter the graph
while the derived variable keeps its old name. Only removing the last
declaration may retire a shared reference.
When saving, omit canvas placeholders, preview edges and edges incident
to omitted nodes. Keep draft entities that still need a server binding. If binding
fails, undo just that edit, including any edge the insertion split. Preserve unrelated
graph changes made while the request was pending (DIFY-WEB-06).
Preserve the output
schema that consumers need to resolve their selectors on reload. See DIFY-WEB-11
for save ordering.

**Why.** A pasted graph can look correct while reading the original node's output. A stale
parent can hide a valid node, and an edge left behind by a filtered node can break tracing.

**Evidence.**

- `570a5c72a91` feat: support var auto rename in prompt editor (#3510)
  replaced every direct variable in a matching tool. #25360 added a
  comparison per parameter. It still joins path segments with dots,
  so a single field named `a.b` can match a nested field `a`, `b`.
- `712bb08f3de` feat(app): enable AI prompt improvement during app creation
  ended the three commits of #42643 on `feat/dify-builder`. The first,
  d5ca5ea8ef0 fix(dify-builder): stream native test runs after canvas refresh,
  matched historical edges by node pair. Main (#47022) uses the native
  path when present and retains the pair lookup as a fallback.
- `4486b54680b` Clean up legacy conditions data in if-else nodes to prevent
  misjudgments (#28148) made cases authoritative for references. The
  single-step form also reads templates in comparison values. Dependency
  discovery and rename still read only the selector side.
- `e94089b6e32` fix: prevent canvas crashes after importing legacy DSL (#46761)
  — kept the legacy IF handle when cases are absent. An explicit empty list has only ELSE.
- `b91f4fd11d8` fix(web): update every Human Input variable block on workflow changes
  (#44620) — let Lexical propagate the map update past the first listener.
- `c5bb93173b4` fix(web): eliminate unnecessary inline lint and TS suppressions (#47680)
  — kept Human Input rows mounted through ID edits. Edge updates still identify the
  branch by its editable ID.
- `a5103f37050` fix: preserve Code node outputs when renames collide (#47812) — kept
  invalid names local and left shared references in place when splitting a legacy
  duplicate. `0a428a52e66` fix(web): remove a Code node output variable once the removal
  is confirmed (#42678) — removed the confirmed row and merged the remaining defaults
  by name and type.
- `f9966c2ee4c` fix(workflow): remap snippet references (#39843) — rewrote internal
  selectors and container entries. Sequential substitutions can rewrite one selector twice.
  `6b88a6e0c44` fix(workflow): remap assigner references on snippet insertion (#42229)
  handled both legacy selector fields and current assignments whose value is a variable.
- `f4a4e15a0be` fix(web): clear conversation memory when pasting into Workflow (#43597)
  — stripped chatflow-only memory from copies, including children, while keeping prompts.
- `719c7cda5f8` fix(web): write onboarding start node and snippet inserts through the
  collaborative graph (#47173) — rechecked the graph before seeding it and skipped
  follow-up work on a rejected change.
  `efac2084e14` fix(workflow): sync imported graph with collaboration state (#42817)
  — replaced a connected session's graph before updating the canvas.
- `ecadd45886f` fix(workflow): preserve LLM prompts and model changes in collaboration
  (#42124) — distinguished a completion object from a chat list and avoided writing
  generated prompt IDs during rendering.
- `69e9ca4e01c` fix(workflow): generate template-compatible snippet node IDs (#43838)
  — incremented compact IDs on collision. Appending timestamps to arbitrary source IDs
  could exceed the template limit even for valid inputs.
- `83caffe0001` fix: workflow restore (#3711) regenerated node IDs and
  rewrote only edge endpoints, leaving selectors with their old IDs.
  `a39de8a6868` fix: workflow restore (#3750) — cleared selection while retaining node
  and edge IDs. Copying and restoring have different identity requirements.
- `1eb072fd436` fix: the edges between the nodes inside the copied iteration node are… (#12692)
  — included the iteration start in the ID map before reconnecting its children.
- `c6c27153957` fix(workflow): clear loop/iteration metadata when pasting node outside container
  (#29983) — removed both sets of membership flags and IDs at the root.
  `d095bd413b1` fix: fix LOOP_CHILDREN_Z_INDEX (#30719) — used the selected container's own
  ID and registered the child with that parent.
- `e8397ae7a8e` fix(web): Zustand testing best practices and state read
  optimization (#31163) read conversation variables at save time. Its
  duplicate check covered creation only. The draft model stores these
  variables by name, so a collision can silently drop a different ID.
- `71385d594de` fix(variables): Improve `getNodeUsedVars` implementation details (#21987)
  — found selectors in branches and classifier labels. `8d472135294` fix(workflow/if-else):
  keep conditions in sync on variable rename (#23611) — included nested conditions in
  discovery and replacement and searched the whole graph on rename.
- `22aaf8960b6` fix: Inconsistency Between Actual and Debug Input Variables (#6055)
  — linked debug inputs by source selector. Joining path segments with dots can merge
  different selectors.
- `cd452d47524` fix(workflow): collect single-step inputs for Agent V2 (#48399) —
  checked each field of a loaded object, deferred summaries to the server and gave
  canonical selector keys precedence over older spellings.
- `89a853212b8` fix: var assigner input node can not find caused error (#3274) — checked
  each endpoint before updating handles. `c8ae6e39d2e` fix: NextStep crash when target node
  is missing (#31416) — filtered unresolved targets on normal, named and failure branches.
- `9da4d167fa0` fix(explore): render human input preview handles (#37086) — registered
  the preview renderer and exposed each action ID and the `__timeout` exit.
- `5e09cfe050b` fix(web): keep the value selector of a Code node input when regenerating code
  (#44075) — rebuilt the list in signature order, reusing each surviving parameter's binding.
- `42d7623cc6e` fix: Variable Aggregator cannot click group swich (#34361) — on first enabling
  groups for legacy data, created the missing group and moved references to its output.
- `e7aecb89dd7` fix(workflow): Implement automatic variable addition from opening statement to
  start node (#9450) — the opener collected every missing key but the workflow consumed
  only the first.
- `cff039d1232` fix: workflow import sync env and conversation variables (#21215) — sent
  both variable lists through the same update event as the graph.
- `c0e1015c6e1` fix: filter temporary edges from workflow draft sync (#25442) — excluded
  preview edges before stripping their private flags. `56e3a55023a` fix: fix trigger output
  schema miss (#32116) — a second projection of the draft had dropped the trigger schema.
- `2edd56a4817` fix(web): omit empty optional agent variable inputs (#44748) — checked
  the parameter definition before dropping a cleared selector. An unknown parameter
  and a configured empty list of tools can both contain `[]`.
- `8f7cca3ae28` fix(web): guard LLM node model_selector against persisted null (#41707) —
  a legacy `null` selector kept the static model. An empty selector array means the editor
  has switched to an environment model but the user has yet to select one.
- `3891c0a2553` fix(workflow): correct env variable picker validation (#34666) — waited
  for workflow data before checking membership. `ccfc8c6f15b` chore: align prompt editor
  var checks with use-check-list checks (#34715) exempted special namespaces in the
  prompt editor while checking ordinary output names.

**Test case.** `web/app/components/workflow/hooks/__tests__/use-nodes-interactions.spec.ts` ›
"remaps iteration children and their internal references while the HITL gate is off",
"copies selected nodes with their internal connections and pastes an independent graph",
"pastes human input into a %s with the correct parent relationship",
"preserves $type memory only when pasting into chatflow=$chatflow".
`web/app/components/workflow/panel/chat-variable-panel/__tests__/index.spec.tsx`
› "should rename existing variables and update affected node references".
`web/app/components/workflow/nodes/_base/components/variable/__tests__/utils.spec.ts` ›
"renames saved list filter and extraction references".
Gap: in a Tool node, bind two inputs to different sources, repeat
one reference in mixed text and put its literal spelling in a
constant. Rename one source. Only its direct binding and both text
references should change. Repeat with two selectors ending in
`['a.b']` and `['a', 'b']`. Both direct bindings currently change.
Gap: add a second variable after typing, before saving. Try creating and
renaming to its name. Neither action should submit a collision. Submit both
orders directly to the repository and verify that rejection leaves the
draft intact. Reject an otherwise valid rename and inspect both the
variable list and the Code node's selector. Only the list currently reverts.
`web/app/components/workflow/nodes/trigger-webhook/__tests__/use-config.spec.tsx` ›
"merges sources and rejects a name conflicting with the current headers".
Gap: with header `data-label`, rename query parameter `item` to `data_label`.
The panel reports a conflict but the graph stores the new parameter alongside
the old variable. The node's `checkValid` still accepts this combination.
`web/app/components/workflow/hooks/__tests__/use-checklist.spec.tsx` ›
"allows a connected graph with valid configuration and resolved output variables".
Gap: point End at `code.result.missing` when `result` is a number. Both run and
publish checks reject `code.missing` but accept this deeper path. Graphon 0.9
returns success with a null value for that path. An object with that field resolves.
`web/app/components/workflow/block-selector/snippets/__tests__/use-insert-snippet.spec.tsx`
› "should keep prompt references parseable across insertions at the same timestamp",
"should leave the canvas untouched while the collaborative graph is not ready",
"should preserve external and constant selectors across independent repeated insertions".
Gap: make the first extractor's new ID equal the second extractor's old ID. Both edges
keep distinct sources, but the prompt reads the second extractor twice. Also insert an
LLM snippet into Workflow. It currently retains the memory that paste removes.
`web/app/components/workflow/collaboration/core/__tests__/collaboration-manager.logs-and-events.spec.ts`
› "replaces only the matching workflow with its committed draft and clears undo history".
`web/app/components/workflow-app/components/__tests__/workflow-main.spec.tsx` › "closes
onboarding without replacing a graph that a collaborator already created".
Gap: reject the graph write in `web/app/components/workflow/__tests__/selection-contextmenu.spec.tsx`.
Align Left still records `NodeDragStop` and requests a save without moving either node.
`web/app/components/workflow/collaboration/core/__tests__/collaboration-manager.test.ts`
› "preserves prompt shape when switching between chat and completion models".
`web/app/components/workflow/collaboration/core/__tests__/collaboration-manager.merge-behavior.test.ts`
› "merges a prompt insertion with an edit from another replica".
Gap: one replica deletes a middle message while the other edits its successor. Both
currently retain the original and edited successor with the same ID. Deleting the
last message while editing its predecessor keeps just the edited predecessor.
Gap: start with a 50-character ID. Resolve the remapped prompt with the runtime too.
Graphon 0.9 accepts hyphens in node IDs but leaves a 51-character ID literal.
`web/app/components/workflow/workflow-preview/components/nodes/__tests__/index.spec.tsx` ›
"renders human input output handles from the mapped node component".
`web/features/dify-builder/editor/__tests__/use-run-events.spec.tsx` ›
"paints only the traversed edges during %s continuation and after reopening the Run".
Gap: reopen two branches with the same endpoints and different source handles.
An explicit path marks only its branch. Omitting the path currently marks both.
On unmatched edges the fallback scans every execution per edge. Check the
work as well as the displayed route (DIFY-TEST-04).
`web/app/components/workflow/hooks/__tests__/use-workflow-update.spec.tsx` › "publishes
initialized graph data and applies the supplied viewport".
Gap: restore `a → b` and `b ↔ c` with `useWorkflowUpdate`. Only `a → b` survives cycle
removal. Verify that b's input stays connected and its output disconnects.
`NodeSourceHandle` currently still shows b's output as connected.
`web/app/components/workflow-app/components/__tests__/workflow-main.spec.tsx` › "applies
remote features and variables, retains omitted slices, and normalizes secret masks".
`web/app/components/workflow/hooks/__tests__/use-nodes-interactions.spec.ts` ›
"creates an inline Agent through the service boundary and resolves the pending graph node".
Gap: insert an Agent into `a → b`, add `c → d`, then reject the binding. The graph
loses `a → b`. Replacing a with the Agent instead restores `a → b` but loses `c → d`.
Appending the Agent without splitting an edge preserves both on failure.
`web/app/components/workflow-app/hooks/__tests__/use-nodes-sync-draft.spec.ts` › "strips
temporary entities and private data, uses the latest hash, and stores the result", "keeps
pending inline Agent v2 nodes in draft without incomplete bindings".
Gap: in the same suite, save a plugin trigger through both ordinary and page-close sync.
Check that `output_schema` survives including fields starting with `_`, while transient
flags on the node are removed. Reload and resolve a downstream selector.
`web/app/components/base/prompt-editor/plugins/hitl-input-block/__tests__/variable-block.spec.tsx`
› "refreshes every Human Input variable block from a single workflow map update".
Gap: in `web/app/components/base/prompt-editor/plugins/hitl-input-block/__tests__/input-field.spec.tsx`,
switch a select with one option to a variable. Test an empty selector,
a valid selector whose variable is absent, and one resolving to an empty
list. Carry each saved field through `api/tests/unit_tests/services/test_human_input_service.py`
› `test_resolve_form_inputs_uses_runtime_select_options` and submit the
old option. The v1 form currently offers and accepts it in the first two
cases. The v2 compiler rejects both. A resolved empty list keeps no options.
`web/app/components/workflow/hooks/__tests__/use-checklist.spec.tsx` ›
"validates an imported $name branch".
Gap: compare two equal strings from different nodes. Bind the left
operand directly and the right through `{{#100.old#}}`. Rename just the
right output and reload the condition. The single-step form still asks
for the old name. With only the new name in the variable pool, Graphon
compares against the text `100.old` and takes ELSE. Updating the template
restores the match.
Gap: on an ELSE-only node, change just the outgoing handle from `false` to
`true` or a retired ID. The publish checklist accepts all three. Graphon's
IfElse selects `false` and the separate `check_graph` rejects the other handles.
`web/app/components/workflow/nodes/human-input/shared/__tests__/panel-sections.spec.tsx` ›
"preserves surviving row DOM identity when a remote update clones actions and removes an
earlier row".
Gap: in `web/app/components/workflow/nodes/human-input/__tests__/panel.spec.tsx`, connect
actions `a` and `b` to distinct targets. Pasting `ab` over `b` moves only its edge. Typing
the same text moves both edges to `ab`, yet the node passes validation. Deleting the
second row at the intermediate `a` removes both rows and both edges.
`web/app/components/workflow/nodes/llm/__tests__/utils.spec.ts` › "keeps the static model
when the persisted selector is null", "returns undefined for a missing or non-LLM environment
variable".
`web/app/components/workflow/nodes/llm/__tests__/panel.spec.tsx` › "switches from direct input
to an environment model reference".
`web/app/components/workflow/nodes/_base/components/variable/__tests__/utils.spec.ts` ›
"ignores hidden operands for %s during execution and keeps them for renaming".
`web/app/components/workflow/__tests__/features.spec.tsx` › "adds an unknown opening
variable to the start node after confirmation".
Gap: confirm both `{{name}}` and `{{city}}`, then reverse their order. Both references
reach the feature update, but the start node gains only the first key each time.
`web/app/components/workflow/nodes/agent/__tests__/panel-optional-input.spec.tsx` ›
"omits a saved empty variable selector without changing tool arrays or nested automatic inputs",
"preserves a nonempty selector for a missing upstream node when another field changes".
`web/app/components/workflow/nodes/_base/components/variable/__tests__/var-reference-picker.helpers.spec.ts`
› "should derive variable meta and category from selectors".
Gap: in `web/app/components/base/prompt-editor/plugins/workflow-variable-block/__tests__/component.spec.tsx`,
remove an environment variable from a loaded catalog and broadcast the update. The picker
helper rejects it, while the default editor shows no warning. Repeat for a conversation
variable and compare with a missing node output.
`web/app/components/workflow/nodes/_base/components/workflow-panel/last-run/__tests__/use-last-run.spec.ts`
› "submits list inputs from the real container form using selector keys",
"checks a nested selector against the draft cache with $draft".
`api/tests/unit_tests/core/workflow/test_workflow_entry.py` ›
`test_single_step_agent_reads_draft_values_and_rejects_missing_dependencies`,
`test_single_step_agent_standard_key_overrides_legacy_keys`.
`web/app/components/workflow/nodes/code/__tests__/panel.spec.tsx` › "parses generated code
while retaining bindings for surviving parameters".
`web/app/components/workflow/nodes/_base/components/variable/__tests__/output-var-list.browser.spec.tsx`
› "keeps the existing output when a rename passes through its name".
`web/app/components/workflow/nodes/_base/hooks/__tests__/use-output-var-list.spec.ts`
› "keeps references, fallback and inspected value when an old output name is still in use".
Gap: rename two outputs 499 ms apart. The inspector sends the second name for the first
variable's ID. At 501 ms both writes reach their own IDs. Also confirm removal of one
legacy duplicate. The shared output survives but the consumer's selector is cleared.
`web/app/components/workflow/nodes/variable-assigner/__tests__/use-config.spec.tsx` › "enables
groups for %s settings and restores root bindings when disabled", "requires confirmation to
disable a referenced group".
Gap: with consumers of both groups, confirming disable clears the second binding but leaves
`Group1.output` instead of `output`. With only the first group referenced, disabling and
re-enabling leaves `output` instead of `Group1.output`. Check the consumer after each step.
`web/app/components/workflow/utils/__tests__/workflow.spec.ts` › "should skip when source
node is not found", "should skip when target node is not found".
`web/app/components/workflow/nodes/_base/components/next-step/__tests__/index.spec.tsx`
› "should number question-classifier branches even when no target node is connected".
Gap: pass two names for `sys.user_id` through `useOneStepRun.toVarInputs` and the debug
form. The resolved inputs currently lose their selectors and edit independently. Conversely,
two empty selectors or unresolved paths ending in `['a.b']` and `['a', 'b']` edit together.
Gap: repeat with a question classifier in a loop. Give its query, instruction and class label
different external variables. `getNodeUsedVarPassToServerKey` currently maps all three to
`query`, so `toSubmitData` overwrites the question with the last value.
Gap: In `web/app/components/workflow-app/hooks/use-nodes-sync-draft.ts`, check both endpoints
against saved nodes before sending an edge. The filter handles explicitly skipped nodes.
The stripping test still sends `n1` → `n2` with only `n1` in the graph.
