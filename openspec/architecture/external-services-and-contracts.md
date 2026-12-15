# External services and contracts

Scope: every boundary where this repository talks to something it does not own or that is
consumed by something else — other services (billing, the plugin daemon, enterprise, knowledge
and agent backends, model providers, MCP servers), the HTTP APIs the backend publishes, and the
generated clients and schemas that describe them. The rules also cover the CLI and SDKs that
consume these contracts.

Read with `api/controllers/API_SCHEMA_GUIDE.md`, the "Billing And SaaS Calls" section of
`api/AGENTS.md` and `web/AGENTS.md` › Package Contracts. Security of outbound requests is
DIFY-SEC-08.

## Rules

### DIFY-EXT-01 — Reach another service only through a typed, registered operation

**Rule.** A call to another service MUST go through that service's one client module, as a typed
function per operation that is listed in a reviewed registry (an allow-list of operations with
method, path, permission and size limits, or a client generated from the service's OpenAPI
snapshot). A new upstream endpoint is added by registering the operation and regenerating or
extending the client. Code MUST NOT forward a caller-supplied path, method or body to another
service, hand-write a URL or response type outside the client module, or read the service's URL
and secret settings elsewhere. The client resolves operation paths relative to the configured
API directory, preserving any deployment prefix (DIFY-WEB-18). Use URL rules
for service paths and the storage contract's separators for object keys.
Publish an operation's effect when the HTTP method alone would misclassify
it (DIFY-SEC-01). Clients may use a documented legacy default for an absent
effect. An explicit but unrecognised effect must remain unknown. Bind each
follow-up to the identifier returned for that operation. A workflow run and
a streaming task have distinct stop operations even when both use POST.
Use one key resolver for an optional storage root. A key returned by a
scan must work unchanged in a read or delete. Add the root once on the
way to the store and remove it once on the way back.
Define whether a scan selects a directory or a raw key prefix. Directory
scans must respect the separator and include descendants at the promised
depth. Check both when changing SDK listing methods.
For an exact object lookup, distinguish a file from a directory
containing children. Listing a prefix cannot establish that the exact
key exists. Test both with the same fixture.
For SDK-generated URLs, verify the resolved host and path for the names the
adapter accepts. An SDK may fall back to another addressing style even when
its configuration still reports the requested one.
Credential checks and execution MUST use the same approved provider configuration.
Use the same base URL resolver for both. A validation call sent to an SDK default
cannot establish access to a configured gateway. Compare each final
destination against an explicit non-default configuration. Validation
and execution can agree because both silently use the same default.
Use the operation's required request shape even for a minimal probe. State
what the probe establishes. A reachable endpoint can reject the arguments
or defer authentication. Record a successful retrieval only after validating
the retrieval response (DIFY-EXT-03).
Use a read-only provider operation when it can establish the
required access. An account check MUST NOT send a message to a
recipient. Reading an account does not verify the right to send
from a particular number.
If a probe must confirm streaming output, consume the promised evidence
and close the stream. Constructing a lazy iterator may send no request.
Only require completion if the probe promises a complete result.
Bind the endpoint and credential together for the client's lifetime.
Specify which connection settings each authentication mode owns. Verify
the resolved endpoint for each mode with the same override present. A
profile may supply its own endpoint while sharing region and timeout settings.
If an SDK reads process globals on each send, enforce a single configuration
or isolate the clients. Omitting an override must restore the intended default.
Check every operation that uses the same SDK, including new capabilities.
A single caller that sets a module default changes it for the others.
Keep provider capabilities read-only. Bind the selected model to the
invocation and use that binding for dispatch and result attribution.
Two models can share one capability entry.
When an alias can move, define when it resolves. If a request depends
on a particular schema, use its revision or revalidate the request
against the revision selected for execution. Pinning the plugin package
alone cannot freeze the models hosted by another service (DIFY-DATA-07).
Apply permitted input cleanup before classifying an import link. Rewrite only
the recognised route segment. The same text in a repository name, nested path
or query is data.
Only a local filesystem adapter should depend on the host's path separators.
Derive cache identities from the same logical key used for reads and writes.
Keep mutually exclusive capability groups disjoint. Adding one provider
must preserve the operations advertised for existing providers. Check
the actual adapter behaviour, including methods that are stubs.
Test capability combinations on the path the flags select. A streaming
tool-call claim requires the response decoder to preserve calls even
when the provider emits no text. Sending tools is only half that check.
Reconcile saved strategies with the selected model's current capabilities.
Define the fallback or refusal when support disappears as well as the
selection policy when it appears. Provider identity alone cannot decide.
Start with every value offered by the configuration form. Compare the
capabilities discovered for that value with the protocol the adapter selects.
Passing an internal flag directly can exercise a mode no user can select.
Distinguish features offered by a provider from those enabled for a
deployment and available on the selected resource. For search, verify
that a supported query reaches the backend even when there are no hits.
Load provider declarations through the real discovery path. Reject
duplicate mapping keys before parsing loses them. For declarations we
publish, check keys against the declared version before a tolerant
reader can discard a misspelling and apply a default. For a parameter
name supplied as a value, follow the setting from its template to the
wire key. The schema may allow arbitrary names. Check for duplicate
public IDs across files and verify each discovered ID reaches its
intended handler, independently of file order.
For a translation-only change, compare the ordered rules after removing
only the display fields. Check for duplicate parameter names in the
list before a lookup by name can hide them.
For class discovery, define which concrete classes a module exports.
An imported implementation used as a base must not win by appearing
first. Require an explicit choice or reject ambiguous candidates.
For imported tools,
expose only methods the transport supports. Require stable, unique operation IDs
after normalisation. Reject collisions before lookup can depend on declaration order.
An operation that is declared but not executable fails before any credential is
issued or I/O happens. The client matches HTTP
header names case-insensitively. An allowed override replaces a single-valued default.
Build authentication headers from unchanged credentials on every call.
For optional authentication, define the absent and empty cases for
discovery, token counting and execution. Omit the header for anonymous
requests. A blank value or stringified null is a different request.
When relaying a response, preserve separate occurrences of permitted repeatable headers
in order. Keep framework defaults out of the upstream header set.

Choose response fields per operation. A client may omit an expensive field only when
every consumer on that path can produce the same result without it. Explicitly request
the metadata those consumers need on both the initial call and any retry.
For searches, distinguish the fields that contribute to the match
from those used to filter candidates or identify the returned records.

**Why.** A raw pass-through lets a console user reach upstream endpoints nobody reviewed, with a
credential minted for them; a hand-written call has no permission mapping, no size limit, no
contract check and breaks silently when the upstream changes.

**Evidence.**

- `api/AGENTS.md` › Billing And SaaS Calls — "Call billing and saas only through the generated
  functions" in `api/services/billing_client`; `api/.ruff.toml` bans reading
  `configs.dify_config.BILLING_API_URL` outside that package (TID251).
- `c01cb5d119a` fix(openapi): stop runs by run id and publish each op's effect
  (#44587) kept `stop.task` on `task_id` and used `run_id` for `stop.run`,
  event retrieval and the continuation suggested after human input.
- `7a16c880929` fix: php sdk error code (#179) — made operations relative to the versioned API
  directory. `09c854962dc` fix(php-sdk): preserve custom API base URL paths (#44569) applied the
  same resolution to custom directories supplied with or without a trailing slash.
- `fbb9c1c249b` fixed the Base URL usage issue in Podcast Generator tool verification
  (#10697) supplied the custom versioned base to validation as well as synthesis.
- `ea30174057e` chore: optimize streaming tts of xinference (#6966)
  changed synthesis into a generator. The former validator still checked
  model metadata but returned without running the sample synthesis.
- `16865d43a81` feat: add deepseek models for volcengine provider (#13283)
  enabled `STREAM_TOOL_CALL` for DeepSeek-V3. The historical Ark adapter
  forwarded tools in both modes but returned `tool_calls=[]` on every
  streamed chunk. The blocking decoder kept the call.
- `d7ae86799c9` feat: support basic feature of OpenAI new models (#1476)
  used model support to select a text-based strategy when function calls
  were unavailable. A provider and its chat mode had covered both cases.
- `94626487dbb` fix: resend url optional (#1987) allowed an absent endpoint.
  `api/extensions/ext_mail.py` assigns the SDK's global key on every setup
  but only assigns its global URL when given an override.
- `5b447d61a6a` feat: refactor tongyi models (#3496) passed a key to
  each embedding and speech call. `5c76131d3dc` feat: add gte rerank for tongyi (#9153)
  later set the same SDK's global key from the new reranking adapter.
- `ed9e6922634` feat: bedrock model runtime enhancement (#6299) stored the
  selected model on a shared prefix entry. In the historical adapter,
  starting Sonnet while Opus assembled its request changed the outgoing
  model. Starting it during the SDK call changed only the decoder's model.
- `cefe156811e` feat: replicate supports default version. (#3884) looked
  up the latest model independently at validation, parameter discovery
  and invocation. With a moving alias each saw a different revision.
- `096c0ad564e` feat: Add support for TEI API key authentication (#11006)
  declared an optional key. The former embedding adapter indexed it
  directly during invocation and interpolated it unconditionally during
  token counting. The integration fixtures always supplied the field.
- `95b74c211df` Feat/support tool credentials bool schema (#2875) split
  validation from invocation. Both read the configured Bing URL but
  the shared sender used its own default. #3366 passed the selected
  URL into the sender on both paths.
- `c0b82f8e58a` UPDATE: Twilio tool crdential verification (#2741)
  replaced an empty validator with an account fetch. It required a
  sender field but never checked that sender with the provider.
  The old message example was commented out.
- `da2177c7b2b` fix(api): send valid body in external knowledge validation probe
  (#39410) replaced an empty POST with JSON containing the knowledge ID,
  query and retrieval settings. `d65a57b7c70` fix(api): tighten RAGFlow external
  knowledge endpoint validation (#40065) rejected a 401 while allowing argument
  errors for the probe's empty ID and query.
- `228de1f12ac` fix: miss usage of os.path.join for URL assembly and add tests on yarl
  (#4224) joined URL segments independently of the host. `0731db8c223`
  fix: private.pem keyPath error in windows (#22814) used the host path join for
  object keys. `ac02c12e496` fix: resolve Windows path separator issue in Huawei OBS
  operations (#23475) restored forward slashes on both save and load.
- `c20e0ad90d5` Removes the 'extensions' directory from pyrightconfig.json
  and fixes … (#26512) corrected the Supabase list result type and
  deletion arguments. The existence check still asks for a folder
  listing and tests whether it has children.
- `f55e06d8bf3` fix: resolve runtime error when self.folder is None (#8401)
  shared the Aliyun OSS key resolver across six operations. The current
  `AliyunOssStorage.scan` returns keys relative to that same root.
- `b2e4107c17c` chore: improve opendal storage and ensure closing file after
  reading files in `load_stream` method (#25874) scoped the reader but also
  switched to a shallow listing. After #29247 restored `scan`, `b3e5d45755b`
  chore: compatiable opendal modify (#29794) set `recursive=True` on `list`.
- `7c8c233cf46` Add S3_ADDRESS_STYLE configuration option (#2934) passed
  the addressing preference to the S3 SDK. `d7fbae286a6` add aws s3 iam
  check (#5174) introduced a session that keeps the profile's preference
  and omits `S3_ENDPOINT`. `1a2523fd158` feat: bedrock_endpoint_url
  (#12838) exposed an optional endpoint in the former Bedrock provider
  but forwarded it only with a complete explicit key pair.
- `0e6317678f1` Fix code scanning alert no. 111: Incomplete URL substring
  sanitization (#12305) checked the parsed authority but still used global
  replacement. `ae3798420b3` fix(import): preserve GitHub blob URL path
  components (#44280) identified the route by segment in four import paths.
- `ac96d192a65` fix: parameter type handling in API tool and parser (#2574) stripped
  punctuation when deriving operation IDs. `32c541a9edd` fix: generate deterministic
  operationId for root endpoints without one (#19888) stabilised the root fallback.
  `5f9f0ce5221` fix(api): skip non-method keys in Swagger path items instead of failing
  import (#44992) filtered path metadata but still admitted unsupported methods.
- `27e33fb15c0` chore: fix wrong VectorType match case (#8857) distinguished
  pgvector from pgvecto-rs. Adding Lindorm in #10202 put pgvector in
  both groups. The first match hid full-text and hybrid search until
  `c2664e0283b` chore: fix wrong VectorType match case (#13123).
- `3ee213ddca6` add milvus full text search setting (#12930) listed
  full-text and hybrid search by store type. Actual full-text queries
  depend on the feature flag, server support and the collection schema.
- `b934232411c` change API key field to 'required' (#1953) added
  `required: true` before another value for the same key.
  `87832ede173` delete remnant 'required': false (#1955) made it effective.
- `ea45496a745` update ernie models (#6454) made the preview file
  discoverable as YAML. Both Turbo model IDs still failed dispatch until
  `35169897387` fix: typos in wenxin llm (#7021) corrected the lookup keys.
  Two Character files also declared the same model ID.
- `fe41e8bc18a` feat: add siliconflow custom add model interface (#8745)
  offered `function_call`. The former adapter encoded `functions` for this
  value when supplied with tools, but declared tool support only for
  `tool_call`, a value absent from its form.
- `6075fee5563` Add Together.ai's OpenAI API-compatible inference endpoints
  (#1947) restricted provider discovery to concrete classes defined by
  that module. The imported OpenAI-compatible class also qualified before.
- `6478aa1c9d7` Added new models and Removed the deleted ones for Groq
  #11455 (#11456) spelled one retirement flag `depraceted` and added
  another declaration for the same model ID in a filename containing
  a tab. Reversing discovery changed its output limit from 32768 to 8192.
- `56b43f62d1a` feat: nvidia add llama3.1 model (#6844) used the same
  `frequency_penalty` template for three sizes. Only the 405B declaration
  sent the value as `frequency_penalt` through the former adapter.
- `c66cecaa555` add Qwen model translate (#8674) also changed the
  parameter lists of five vision models. `fbc4ca980c6` fix: Remove duplicate
  'response_format' parameter from model YAML files (#11531) removed
  the second occurrence from each.
- `7bfbb2bbe83` fix: fix auth prefix duplicate (#38616) — formatting the header in
  the runtime credential itself added another prefix on the next call.
- `0442c753fdf` fix(nodejs-client): override default headers case-insensitively (#44090) —
  replaced the default even when the spelling changed case. `5cf741895f9` fix(plugin): preserve
  multi-value HTTP response headers (#35726) cleared implicit defaults and appended each
  `Set-Cookie` field separately.
- `0d6b2fc40c2` fix: avoid returning unused vectors in TiDB on Qdrant search (#39744) —
  scored hits needed only the payload and score. `802bf63988c` fix(vdb): restore TiDB on
  Qdrant full-text query filtering (#44339) applied the missing text predicate and retained
  vectors for unscored keyword hits so the reranker could compute similarity.
- `c09184fd948` update bm25 search properties (#1758) restricted matching
  to text while retaining IDs and hashes in the result.
- `b800daffd08` fix(weaviate): propagate BM25 scores in full-text search (#45642) —
  requested scores separately from stored properties, including after a schema refresh.
- `43d725a1ce1` feat(dataset): proxy KnowledgeFS Console requests (#39158) allowed
  only list and create but forwarded raw payloads. `6a08c082a7d` chore: remove
  KnowledgeFS and New Knowledge from main (#44163) removed the proxy.
  `fd2db631842` feat: KnowledgeFS and New Knowledge (#44165) introduced a typed manifest.
  `api/services/knowledge_fs/product_operations.py` checks both capability registration
  and transport readiness.

**Test case.** `uv run --project api --dev python api/dev/generate_billing_client.py --check`
(CI "Check Billing Client Is Generated From Snapshot"); ruff TID251 in `make lint`;
`api/tests/unit_tests/services/knowledge_fs/test_product_operations.py` ›
`test_unregistered_product_operations_fail_closed`;
`api/tests/unit_tests/controllers/openapi/test__catalog.py` ›
`test_catalog_rows_carry_the_op_effect`.
`cli/src/plugins/ops/command.test.ts` › "a POST op declaring effect %s shows %s".
`api/tests/unit_tests/services/test_app_task_service.py` ›
`test_stop_workflow_run_refuses_a_run_it_cannot_stop`.
`api/tests/unit_tests/core/plugin/impl/test_model.py` › `test_get_model_schema`,
`test_invoke_llm`. Gap: round-trip each tool mode through the configuration
form and discovery, then inspect the plugin's outbound request. Passing the
same value to the daemon on both calls checks only the host.
Repeat a non-default parameter across related models and check its exact wire key.
`api/tests/unit_tests/core/extension/test_extensible.py` ›
`test_scan_extensions_success` and
`api/tests/unit_tests/core/helper/test_module_import_helper.py` ›
`test_loading_subclass_from_source`. Gap: place an imported implementation
before and after a local one. In a temporary package `scan_extensions`
selects the first in both orders. `load_single_subclass_from_source`
rejects both arrangements. Repeat with two local implementations.
`api/tests/unit_tests/services/model_provider/test_service.py` ›
`test_get_models_by_model_type_should_group_active_non_deprecated_models`
starts with typed flags. Gap: start from the source declarations. In a
replay through `ProviderModel` and the listing service, the misspelled
flag left the model visible. Correcting just the key hid it.
`test_get_model_parameter_rules_should_handle_missing_credentials_and_schema`.
Gap: replay a list with two entries named `response_format`. Given the
old Qwen VL Max rules with required fields filled in, the current service
returns both entries. Check uniqueness where declarations are published.
`api/providers/vdb/vdb-pgvector/tests/unit_tests/src/dify_vdb_pgvector/test_pgvector.py` ›
`test_search_by_full_text_branches_for_bigm_and_standard`,
`api/providers/vdb/vdb-pgvecto-rs/tests/unit_tests/src/dify_vdb_pgvecto_rs/test_pgvecto_rs.py` ›
`test_text_exists_search_and_full_text`.
Gap: compare `retrieval_methods` for both stores whenever a provider is added.
Only pgvector advertises full-text and hybrid search. The pgvecto-rs
full-text method always returns an empty list.
`api/tests/unit_tests/extensions/storage/test_aws_s3_storage.py` ›
`test_s3_client_socket_config_preserves_existing_options`.
Gap: check `client.meta.endpoint_url` as well as constructor arguments.
With an isolated profile and the same custom endpoint, only the explicit
key path uses that endpoint. Managed IAM resolves the regional S3 host.
Gap: sign a URL locally with explicit credentials, a custom HTTPS endpoint
and `virtual` addressing. With the same object key, `demo-bucket` goes in
the hostname while `demo.bucket` goes in the path. Check the gateway's
requirements before accepting either form.
`api/tests/unit_tests/services/knowledge/datasets/test_application.py` ›
`test_settings_are_injected_and_url_is_normalized` and
`api/providers/vdb/vdb-milvus/tests/unit_tests/src/dify_vdb_milvus/test_milvus_vector.py` ›
`test_process_search_results_and_search_methods`.
Gap: compare the Milvus catalog with client call counts. With the flag
off, a 2.4.9 server or no sparse field, full-text search returns the
same empty list as a completed search with no hits, without calling
the client. Test each condition separately.
`api/tests/unit_tests/services/test_app_import_source.py` ›
`test_download_preserves_binary_and_closes_resources`,
`api/tests/unit_tests/services/test_dsl_source.py` ›
`test_fetch_reads_a_github_yaml_page_from_its_raw_file`. Gap: compare the
download targets for a GitHub YAML page with trailing spaces. The package
importer trims before parsing. The YAML importer currently checks the suffix first.
`api/tests/unit_tests/dev/test_generate_knowledge_fs_contract.py` ›
`test_raw_console_proxy_registry_is_removed`. `php sdks/php-client/tests/base_url_test.php`
checks the resolved request URLs with a mock transport.
`api/tests/unit_tests/services/knowledge/external/test_service.py` ›
`test_check_endpoint_sends_json_body`, `test_check_endpoint_5xx_codes_except_502_pass`.
`api/tests/unit_tests/services/knowledge/external/test_adapters.py` ›
`test_gateway_normalizes_ragflow_probe_url_and_accepts_argument_errors`,
`test_gateway_rejects_ragflow_wrong_base_that_returns_unauthorized`.
Gap: give the probe and retrieval the same 503. The probe permits saving
the configuration. A caller must not present that outcome as verified access.
`api/tests/unit_tests/core/plugin/impl/test_model.py` ›
`test_invoke_tts` and `test_invoke_tts_wraps_plugin_daemon_inner_error`.
Gap: count dispatches before iteration and on the first pull. Then yield
one valid chunk followed by an error. Only a first-chunk check may succeed.
`test_invoke_text_embedding` and `test_invoke_rerank`.
Gap: alternate embedding, reranking and embedding with distinct test
settings. The host sends each setting in its own payload. Capture the
individual SDK calls and verify the module defaults remain unchanged.
Include `test_get_text_embedding_num_tokens` and `test_validate_model_credentials`.
Compare absent, empty and populated keys at the provider transport.
`test_model_schema_cache_is_scoped_to_prepared_package`.
Gap: keep the package fixed and change the upstream alias to a model
with different parameters after schema discovery. Compare a pinned model.
`api/tests/unit_tests/core/agent/test_fc_agent_runner.py` ›
`test_run_replays_tool_calls_without_visible_text`.
Gap: repeat with a provider fixture before decoding. Enable streaming
through the model's declared features, then check that the next turn
receives the same call ID and arguments as in blocking mode. The runner
test injects already decoded calls.
`api/tests/unit_tests/core/app/apps/agent_chat/test_app_runner.py` ›
`test_run_function_calling_strategy_selected_by_features`.
Gap: load both saved strategies and inspect the outgoing tools with and
without advertised tool support. In the agent chat runner a support flag
switches a text strategy to function calling. Removing it leaves a saved
`function_call` strategy sending tools when one is configured.
`api/tests/unit_tests/core/plugin/impl/test_model_runtime.py` ›
`test_invoke_llm_resolves_plugin_fields`.
Gap: run a second model from the same family during prompt conversion
and again during dispatch. Assert the outgoing and decoded model IDs
for each call in both modes. The current host keeps them separate with
an echoing plugin double. Repeat inside the provider adapter.
`api/tests/e2e_tests/contracts/libs/test_yarl.py` › `test_yarl_urls`.
`api/tests/unit_tests/core/plugin/impl/test_tool.py` ›
`test_validate_credentials_paths`, `test_invoke_merges_chunks`.
Gap: set the provider URL to a test gateway with a distinct path prefix.
Record validation and invocation at the transport and check the gateway
and prefix on each. Repeat with the override absent.
Gap: at the provider adapter, record account reads and message
writes separately during validation. Give the account a sender
that it cannot use. A successful account read proves only account
access, and validation must produce zero outbound messages.
Gap: compare the provider and custom base at both daemon calls. At the adapter,
capture both SDK destinations with a prefixed gateway. Dispatch tests alone
cannot establish where the plugin sends a credential.
`api/tests/unit_tests/core/tools/builtin_tool/test_provider.py` ›
`test_builtin_tool_provider_init_load_tools_and_basic_accessors`.
Gap: replace pre-parsed fixtures with temporary YAML files. In a synthetic
provider the last `required` value wins. For two files declaring the same
tool name, reversing directory order changes which tool `get_tool` returns.
Gap: initialise two `Mail` instances in one process, first with a custom
endpoint and then without. Capture sends from both after the second setup.
Resend currently pairs the first endpoint with the second key for both.
Gap: provision and load a synthetic tenant key through `RSAKeyProvider` on
different hosts. Assert the same object key and cache lookup with both path
conventions, including reads from an existing store.
`api/tests/unit_tests/extensions/storage/test_supabase_storage.py` ›
`test_exists_returns_true_when_file_found`.
Gap: put only `dir/file` and `dir/sub/child` in a local service
fixture. Compare the SDK request with an exact object lookup for
`dir/file`, `dir/sub` and a missing key. Returning a nonempty list
for the requested file assumes the answer the test needs to check.
Gap: exercise `api/tests/unit_tests/extensions/storage/test_aliyun_oss_storage.py`
with an absent root, an empty root and `dir` with and without a trailing
slash. Save `dir/file`, list it and pass the returned key to read and
delete. Assert the key at the SDK boundary for every operation.
Gap: extend `api/tests/unit_tests/extensions/storage/test_opendal_storage.py`
with `dir/a`, `dir/sub/b` and `dira/c`. On OpenDAL 0.46.0 with local storage,
scanning `dir/` returns the first two files. Scanning `dir` includes the
third. Exercise the exact prefixes sent by migration and cleanup commands.
`api/tests/unit_tests/core/tools/custom_tool/test_tool.py` › `test_assembling_request_auth_header_assembly`.
`api/tests/unit_tests/core/tools/utils/test_parser.py` ›
`test_parse_openapi_to_tool_bundle_operation_id`, `test_parse_swagger_to_openapi_skips_path_level_parameters`.
Gap: import `POST /a/b` and `POST /ab` without IDs in both orders. Both currently
become `ab_post` and `get_tool` returns the first. An imported `OPTIONS` operation
also produces an `ApiToolBundle` even though `ApiTool.do_http_request` rejects it.
`sdks/nodejs-client/tests/http.integration.test.ts` ›
"overrides authorization without combining differently cased defaults".
`api/tests/unit_tests/core/plugin/utils/test_http_parser.py` ›
`test_deserialize_response_preserves_duplicate_set_cookie_headers`,
`test_deserialize_response_does_not_inject_default_content_type`.
`api/tests/unit_tests/core/rag/rerank/test_rerank_model.py` ›
`test_cosine_skips_embedding_when_scores_are_available`,
`test_cosine_resolves_query_vector_once_for_mixed_documents`.
`api/providers/vdb/vdb-weaviate/tests/unit_tests/src/dify_vdb_weaviate/test_weaviate_vector.py` ›
`test_search_by_full_text_requests_score_on_retry`. Gap: on both attempts
check `query_properties` separately from `return_properties` and the
document filter. An ID in the result must not become searchable text.

### DIFY-EXT-02 — Work on another service's data is one operation there, not a composition here

**Rule.** An action that changes state owned by another service MUST be a single operation that
the owning service executes. The caller MUST NOT implement it as "read from upstream, transform
locally, write back". If the operation does not exist, it is added to the owning service first,
then registered (DIFY-EXT-01) and pinned (DIFY-EXT-05).
Use the owner's result for the state it assigns. In particular, store the granted
subscription expiry separately from credential expiry. A draft's placeholder can
disable renewal if copied over the provider's deadline.

**Why.** A composition on the calling side has no transaction with the owner, sees only what the
public API exposes, and silently works for a subset of cases.

**Evidence.**

- `2127e0f308a` feat(tidy): resolve a conflict by adopting one side and rewriting the other
  document — implemented in the API as read source, substitute text, upload a new revision; it
  only worked for Markdown and plain-text sources.
- `6e049b1ad51` feat(tidy): adopt one side of a conflict by patching the other document's indexed
  passage — one day later the module, its endpoint and their tests were deleted and the action
  became one upstream operation that works for every source type.
- `1942925eb1a` fix(api): persist plugin trigger subscription expires_at from provider
  (#41773) — the builder carried `-1`, which the renewal service treats as no expiry.

**Test case.** `api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_route_behaves_as_recorded` compares the forwarded calls with the recorded action. Gap:
no structural check catches a handler that composes a read and a write to perform one mutation
on another service's data.
`api/tests/e2e_tests/containers/services/test_trigger_subscription_builder.py` ›
`test_successful_build_persists_owned_subscription_then_removes_builder` checks manual
and provider-created subscriptions.
`api/tests/e2e_tests/containers/services/test_trigger_subscription_renewal.py` ›
`test_subscription_refresh_reads_new_oauth_credentials_and_preserves_endpoint_and_parameters`
checks distinct deadlines after both renewals.

### DIFY-EXT-03 — Relay an upstream refusal as a validated failure with a stable code

**Rule.** When another service refuses or fails, the API passes on only what a public failure
model validates from the response (code, category, action, parameters, reference) with message
text from its own safe-copy table; it MUST NOT build a user-facing message from `str(exc)`, an
upstream diagnostic or a bare status code, and MUST NOT drop the failure object on the way to the
handler. For failures crossing service boundaries, keep the local request ID
and any public upstream reference in distinct fields. A missing or malformed
upstream reference must leave the local ID and error classification intact.
A refusal the user can act on carries its reason as a stable machine-readable code, and
the endpoint declares that outcome. Web callers MUST map known codes to translated text
(`describeRequestError` and the `requestErrors` catalogue) and provide a safe, generic
fallback for an unknown code. Keep the failed operation separate from the last
resumable checkpoint. Recommend a recovery action only when the reported failure
supports it. Before starting a streaming response, resolve request
preconditions whose failure requires an HTTP error. Deferring those checks to the
first iteration can leave a caller waiting on a stream that never starts.
Check path failures through the mounted router. When malformed and unknown
IDs must return the same application error, keep both within that operation's
error handling. Validate the entire identifier before lookup and retain the
documented format and admission checks.
A stream can also fail after a successful handshake. Check for that failure
before skipping an empty payload or appending content. An event
iterator exposes the failure and a collector MUST fail even after receiving partial output.
When changing fallback text, test an empty diagnostic and a distinct nonempty
one before and after the stream opens. The failure code must survive both.
An exception seeded with the expected fallback cannot verify its selection.
Where both HTTP and the provider report status, require agreement on success.
An operation that returns text MUST NOT encode failure as ordinary output.
A caller that checks for exceptions may accept the diagnostic as proof of a
successful probe. Verify the same refusal through validation and actual use.
Check the status of the request that supplies the bytes before extracting
content. A successful metadata probe establishes only the result of that
probe. Keep this check when delegating the download to another reader.
Validate the type of each error field before using it, even in a valid JSON object.
For a complete import, validate the status and required response fields of every
page, including recursively fetched children. Follow a valid continuation on an empty
page. A failed or malformed page MUST NOT turn a partial import into a success.
Map only recognised authentication failures to a 401. A service outage or an error
building a successful response says nothing about the validity of the session.
An adapter MUST report a missing dependency or configuration through the
operation's error contract. Only the process owner may decide to exit.
When a storage method signals failure by raising, returning normally
promises the requested write or download took place. Missing destination
configuration MUST NOT silently skip it. Reject a response of the wrong
type separately from a valid zero-byte object.
Keep provider authentication separate from model access. A quota refusal for
one model cannot invalidate a credential for the entire provider. A successful
provider check alone cannot establish access to any specific model either.
When saving credentials requires provider confirmation, an empty response
or an unconfirmed result MUST leave all fields in the same edit unchanged.
Distinguish that outcome from an explicit rejection and a typed rate limit.
A metadata-only edit that preserves credentials needs no new confirmation.
When upgrading a provider API, compare the version and operation used
to validate a connection with those used for actual work. If a shared
probe intentionally targets another version, limit the claim it makes.
A missing versioned route alone cannot establish that a key is invalid.
When an upgrade removes an option, update the controls that promise it.
Compare two distinct supported values at the last outbound request. If
the provider cannot honour a restriction, explain that before starting
the operation and disable the unsupported choice.
If a write or cleanup depends on a resource being absent, require a conclusive
negative result for that resource. A missing gateway route and a missing object
can share an HTTP status. A refused or unavailable lookup leaves its state
unknown. Preserve the retry information until the operation is confirmed (DIFY-DATA-17).
A positive existence check establishes only what the SDK promises. A directory
may exist and support listing even though it cannot be read as a file.
When one status has several meanings, carry the provider's distinguishing
signal through nested lookups. Stop a scan on a shared quota refusal.
When a provider adds a reason to an existing decision, preserve the decision
for supported older replies without the reason. Exercise the generated
reader before tightening response validation. A compatibility branch in
the service only helps if the reader returns a result.

**Why.** Without the object the UI can only say "request rejected" for a reason the user could
have fixed; with raw upstream text, internal detail reaches the browser and English prose appears
in a localised UI. Free text can be neither translated nor tested.

**Evidence.**

- `a16ef7e73c4` refactor: Update Firecrawl to use v2 API (#24734)
  moved crawl requests to v2 and removed the depth parameter. The
  connection check kept using v1 and the form still offers Max depth.
- `a6ace29e1a7` fix(api): handle suspended email domains (#41004) distinguished
  domain suspension while preserving a generic freeze for boolean-only replies.
  The generated reply now requires `freezeType`.
- `262b0b1a89d` fix(cli): report GitHub API rate limits in difyctl install scripts
  (#38375) used the remaining quota to distinguish two kinds of 403 and
  preserved the rate limit through a release search in a subshell.
- `03fe4879a43` fix(knowledge-fs): preserve model settings failure details (#44971) — the failure
  was not part of the documented error shape; the fix declares a details model and writes it.
- `16a54e6c1f4` refactor(api): rename Message Credits to AI Credits (#47376)
  changed the Agent gateway's preflight fallback. Its test supplied the new
  text in the exception. The stream has a separate fallback.
- `0f9fe1572b6` fix(api): return JSON errors for malformed pipeline IDs (#48191)
  moved UUID validation inside admission for two DSL reads. The route converter
  previously rejected malformed IDs before the JSON error handler ran.
- `7c55c390859` feat: add tencent asr (#6091) raised for one provider
  error but returned others as transcripts. Its credential check ignored
  the transcript and completed normally for those failures. The built-in
  adapter was removed in #13836.
- `7c7ee633c14` fix: spark credentials validate (#1906) tried a second model after
  the first rejected validation. `a84e15b8cce` fix: ignore spark provider credential
  validate (#2344) removed that probe because each model had its own quota.
- `3441b0db7be` fix: show concise datasource credential validation errors
  (#47764) required a positive result on create and update. A plugin error
  mentioning 429 alone does not establish a rate limit.
- `656e76e019d` fix: improve website crawl errors and loading layout (SNP-1383) (#47835)
  checked Jina's body code and bounded its diagnostic. `309eb672e3c` fix(api): handle
  non-object JSON auth error bodies (#44470) guarded field access in three adapters.
- `3f72db6c4be` fix(knowledge): show precise document failure reasons and stages (#45128)
  reported a failure in semantic chunking while retaining parsing as the last completed stage.
- `f37c8c8a8c1` refactor(web): resolve knowledge request errors by code (#47335);
  `3b6a76b580b` refactor(web): resolve app, workflow and agent request errors by code (#47334);
  `d91182a2748` refactor(web): resolve account, member and contact request errors by code (#47336).
- `4ff08722f5c` test(api): bring the web reader tool tests under strict
  pyrefly (#47429) injected a fetcher that returned extracted text for a
  document. The default implementation issues a second request inside
  the extractor. The HTML path checks its status separately.
- `7cfaaa7da79` fix(rag): surface Notion database HTTP errors (#44893) checked HTTP
  status on each database page. `cd5c89a8af4` fix(notion-extractor): guard against empty
  table row results (#37836) also validated the row list and cursor on every table page.
- `fc01d112a06` refactor(api): Stop masking refresh-token service errors as 401 (#38463)
  narrowed the exception handler and moved cookie creation outside it.
- `eee88a80128` chore: improve error logging for requests to plugin daemon
  (#20328) checked HTTP status before transforming the payload. A body
  reporting success had allowed HTTP 403 and 503 to return `True`.
- `a3c18c561e8` chore: improve lambda plugin runtime error display (#39437)
  separated `lambda_request_id` from the API's `request_id` on a 502.
- `51b66669c2e` fix(dify-agent): treat a confirmed-missing Home Snapshot as a
  success on Enterprise delete (#44085) checked the gateway reason on a 404
  and propagated a missing route.
- `c20e0ad90d5` Removes the 'extensions' directory from pyrightconfig.json
  and fixes … (#26512) made Azure writes and downloads return normally
  without a container. Aliyun OSS reads began returning empty bytes
  when the SDK result was not bytes.
- `56ebccf14da` fix: narrow bare except in storage exists() to ClientError (#40420)
  stopped swallowing unrelated errors. The S3 adapter still returns `False` for
  both missing objects and failed lookups, including a 503.
- `c960b364c92` chore: update opendal version (#14343) replaced a file-only
  predicate that suppressed every exception with the SDK's existence check.
- `e686f123177` fix: better handle error (#11265) changed the OceanBase
  adapter to raise `ValueError` when a required server setting was missing.
  An explicit process exit had bypassed ordinary exception handlers.
- `f4be2b8bcdd` fix: raise error in minimax stream generate (#1336) — checked the provider's
  status before skipping a chunk with no choices. `dae390d119d` fix(nodejs-client): reject
  streamed API errors in toText (#44199) kept the error event visible and stopped the text
  collector from returning the prefix as a completed answer.
- `31a50a3b20a` fix: eagerly validate conversation before generator to prevent hanging
  (#37224) — Web chat checked the supplied conversation before starting generation.
- `web/docs/toasts.md` › Errors ("Add a `requestErrors` entry when the backend documents a new
  code").

**Test case.** `api/tests/unit_tests/services/knowledge_fs/test_product_remote_http.py` ›
`test_json_remote_replaces_registered_failure_messages_with_safe_bff_copy`;
`api/tests/unit_tests/services/knowledge_fs/test_product_dto.py` ›
`test_settings_failures_keep_specific_safe_messages`,
`test_document_task_preserves_grounding_failure_stage_separately_from_resume_checkpoint`.
`dify-agent/tests/local/dify_agent/runtime_backend/test_enterprise_backend.py` ›
`test_enterprise_snapshot_delete_treats_absent_snapshot_as_success`,
`test_enterprise_snapshot_delete_propagates_gateway_failures`.
`cli/scripts/install-cli.test.ts` ›
`DIFYCTL_VERSION: rate limit surfaces from the nested subshell, not "not found"`.
Gap: pin `DIFY_VERSION` and stub curl. A 429 or 403 with zero remaining
reports throttling. A 403 with quota left, a 503 and a network error still
reach the same “not found” message as a 404.
`api/providers/vdb/vdb-oceanbase/tests/unit_tests/src/dify_vdb_oceanbase/test_oceanbase_vector.py` ›
`test_create_collection_error_paths` exercises the missing setting and
a subsequent operation on the same adapter.
`api/tests/unit_tests/core/plugin/impl/test_base.py` ›
`test_request_with_plugin_daemon_response_applies_transformer`.
Gap: pair `{"code": 0, "data": true}` with HTTP 403 and 503. Require
`PluginDaemonClientSideError` and `PluginDaemonInternalServerError`
respectively, with zero calls to the transformer in both cases.
`api/tests/unit_tests/core/plugin/impl/test_base.py` ›
`test_handle_plugin_daemon_error_maps_runtime_error_to_typed_exception` and
`api/tests/unit_tests/libs/test_external_api.py` › `test_external_api_plugin_runtime_error`.
Gap: pass runtime errors through both layers with a string, absent and numeric
upstream ID. Expect `plugin_runtime_error`, HTTP 502 and the local ID each
time. Only the string should add a second reference. The handler still
relays the runtime description directly.
`api/tests/unit_tests/controllers/inner_api/agent/test_llm.py` ›
`test_post_preserves_preflight_quota_failure` and `test_post_preserves_stream_quota_failure`.
Gap: with an empty diagnostic the inner gateway returns HTTP 429 with
`agent_llm_quota_exceeded` and the credits message, or HTTP 200 with a
`-429` event and the hosted quota message. Both paths forward a nonempty
diagnostic. Keep that text out of public responses (DIFY-SEC-10).
`api/tests/unit_tests/core/plugin/impl/test_model.py` ›
`test_validate_provider_credentials_empty_returns_false`,
`test_invoke_speech_to_text_empty_raises`.
Gap: these check an empty stream. At the provider boundary also return
a well-formed refusal other than invalid credentials. Check that neither
a transcript nor successful validation reaches the caller.
`api/tests/unit_tests/core/tools/utils/test_web_reader_tool.py` ›
`test_get_url_supported_binary_type_uses_extract_processor`.
Gap: keep the default fetcher and extractor. Return 200 on HEAD,
then a 404 body with a unique marker on GET. HTML reports the status.
Plain text and JSON currently return the marker as document content.
`api/tests/unit_tests/services/data_source/website_crawl/gateways/test_jina_reader.py` ›
`test_reports_a_single_page_rejection`. Gap: `start_crawl` still accepts a 502 with
body code 200 and a valid page. Reject both directions of disagreement.
`api/tests/unit_tests/services/data_source/auth/jina/test_jina.py` ›
`test_should_handle_json_error_body_that_is_not_an_object`. Gap: Jina and
Watercrawl's `_error_field` can return a list or object despite its `str | None` contract.
`api/tests/unit_tests/controllers/web/test_completion.py` ›
`test_invalid_conversation_is_rejected_before_generation`.
`api/tests/unit_tests/controllers/service_api/app/test_completion.py` ›
`test_invalid_conversation_id_fails_fast_as_not_found` checks a valid UUID with no
matching conversation and verifies that generation never starts.
`api/tests/unit_tests/controllers/console/datasets/rag_pipeline/test_rag_pipeline_import.py` ›
`test_invalid_pipeline_id_returns_json_not_found` checks both routes, media
type and body, including an existing ID without hyphens.

`api/tests/unit_tests/services/data_source/auth/firecrawl/test_firecrawl.py` ›
`test_should_use_custom_base_url_in_validation` and
`api/tests/unit_tests/services/data_source/website_crawl/gateways/test_firecrawl.py` ›
`test_uses_the_configured_endpoint_with_exactly_one_slash`.
Gap: use the same configured endpoint and key for both calls. Accept
only v1, then only v2. The first case passes validation but cannot start
a job. The second can start a job but fails validation.
Gap: enable subpages in
`web/app/components/datasets/create/website/firecrawl/__tests__/options.spec.tsx`.
Set Max depth to 2 and then 5. Both values reach the API, but the final
Firecrawl requests are identical. The same options in the WaterCrawl
adapter produce different depths.

`api/tests/unit_tests/core/rag/extractor/test_notion_extractor.py` ›
`test_table_rows_empty_page_advances_to_the_next_cursor`,
`test_table_rows_reject_malformed_success_responses`,
`test_page_import_does_not_return_a_partial_document_when_table_loading_fails`.
Gap: a second database page returning 200 without `results` or a non-table child
request returning 429 with a JSON error can still leave a partial document set or page.
`api/tests/unit_tests/controllers/console/auth/test_login.py` ›
`test_refresh_maps_invalid_session_to_unauthorized`. Gap: inject a storage failure
during refresh and verify that it does not become a 401.
`api/tests/unit_tests/services/test_billing_service.py` ›
`test_get_email_freeze_type` constructs replies without validation.
Gap: pass `{"data":true}`, then the same response with an empty or an
unknown `freezeType` through the generated transport. All three currently
mean a generic freeze. Only the empty string passes model validation
directly. The other two rely on the transport's compatibility reader.
`api/tests/unit_tests/core/plugin/impl/test_model_runtime_factory.py` ›
`test_model_provider_factory_validates_provider_credentials` and
`test_model_provider_factory_validates_model_credentials`. Gap: check a single
credential with a provider that admits model B and refuses model A. Keep the
refusal scoped to A without silently invoking B.
`api/tests/unit_tests/core/plugin/impl/test_datasource.py` ›
`test_validate_provider_credentials_returns_false_when_stream_empty`.
`api/tests/unit_tests/services/data_source/auth/test_provider_service.py` ›
`test_validation_failure_never_inserts_or_replaces_credentials`.
`api/tests/unit_tests/controllers/console/datasets/rag_pipeline/test_datasource_auth.py` ›
`test_credential_validation_error_http_contract`.
`api/tests/unit_tests/extensions/storage/test_aws_s3_storage.py` ›
`test_exists_returns_false_for_s3_client_errors` documents that ambiguity.
`api/tests/unit_tests/extensions/storage/test_azure_blob_storage.py` ›
`test_delete_propagates_non_missing_sdk_failures`.
Gap: run byte and file uploads and a download through
`api/extensions/ext_storage.py`. With the container unset or empty,
all three currently return normally without an SDK call. With it
set, verify the uploaded bytes and read the downloaded file.
Gap: in `api/tests/unit_tests/extensions/storage/test_aliyun_oss_storage.py`,
return `None`, text and empty bytes from the reader. Only the last
should yield an empty file.
`api/tests/unit_tests/extensions/storage/test_opendal_storage.py` › `test_save_and_exists`.
Gap: on local OpenDAL, check a file, its directory and a missing key.
Both existing paths return true, but only the file returns bytes. Substitute
a timed-out lookup and require the timeout to reach the caller.
Gap: in `api/tests/unit_tests/tasks/test_delete_conversation_task.py` ›
`test_cleanup_storage_failure_retains_marker_and_file_key`, keep the delete failure
and use `AwsS3Storage` with a simulated SDK 503 on lookup. Cleanup currently removes
both the conversation marker and the file key from SQLite. Require both to survive.
`web/features/new-rag/settings/__tests__/save-error.spec.ts` ›
"preserves HTTP %s %s failure guidance through the generated contract".
`web/app/components/rag-pipeline/hooks/__tests__/use-pipeline-init.spec.tsx` ›
"shows the server message when the draft fails to load" expects server text
when no code is supplied. Gap: test a future code with and without a caller
fallback. Without one, `resolveRequestErrorMessage` can return server text
even for an unknown code. For a recognised code with missing optional
details, test the translated message as described in DIFY-UI-08.
`sdks/nodejs-client/src/http/sse.test.ts` › "toText rejects a streamed API error after %j",
"keeps streamed API errors available to event consumers". Gap: no test fails
when a backend error code documented in the generated contract has no `requestErrors` entry.

### DIFY-EXT-04 — The schema a client sees is derived from the model that validates

**Rule.** Every schema shown to a client — OpenAPI for an endpoint, the input schema of a tool —
MUST be generated from the Pydantic model that validates that input or serialises that output;
hand-written schema dictionaries, new Flask-RESTX `fields.*` models and `@marshal_with` are not
allowed. Generate responses in serialization mode. A computed field may be
required and nullable on reads while absent from the writable schema.
Keep omitted fields absent until the layer that owns the default.
Where one write schema serves several app modes, replay a minimal
publish body through each mode and read back the saved configuration.
Acceptance by the shared schema cannot establish mode-specific behaviour.
Where similar mutations take different version tokens, exercise each
with the other's boundary values. Compare the parsed value as well as
acceptance, including the headers that control retries. A length check
does not express restrictions on whitespace or the character set.
For a mutation returning updated state, check the final response body
with a value changed by the write. A handler can return the old snapshot,
or the serializer can silently drop a field the handler supplied.
For a documented failure, compare the status and error code from the
mounted route with the exported response model and description. Check
that a different status does not still claim the same failure.
Check which validation failures a generated client can distinguish
by status and which match only the default error (DIFY-ARCH-02).
When a response intentionally exposes a third-party payload as an opaque
object, document that boundary and retain the typed validation on the
producer. Test the published shape and runtime variants separately. An
opaque response schema cannot validate input or tell a decoder which
event variants exist.
Join a model message's text parts in order, then validate the complete JSON
value. If the contract requires an object, reject a valid array even when it
contains just one object. Apply any permitted repair only to malformed input.
If a consumer needs references expanded, preserve the constraints of the
original schema dialect. Distinguish keyword positions, user-chosen names and
literal data. Reject an unsupported expansion before dispatch. Compare the
exposed and runtime validators on the same accepted and rejected values.
An `allOf` property must satisfy every branch and its own constraints.
For enum choices take the intersection. An empty intersection forbids
that property, even if omitting it would still be valid.
When embedding a schema inside a tool's arguments, preserve the resolution
base for local references and carry over the referenced definitions.
Apply the same check to schema examples in model prompts. Use instances
derived from the task description, including a wrong type and a missing
required field. A valid schema can describe the wrong object.
Within one schema namespace, a component name must remain unique after client
name normalisation, including nested types. Reuse a registration only for the
same name, source type and emitted schema. Check generated fallback names for
collisions too, before caching the reference. Split different read and write shapes.
Include fields consumed by decorators in each applicable payload branch.
When one field changes the requirements on another, test the published
schema and the handler with the controlling field omitted and with each
explicit mode. A model-level check can be invisible to the generator.
Two operations using one model may require different schemas if a decorator
makes a field mandatory on only one of them.
Declare GET query fields at the handler. Converting a body to a query only
during export can publish another operation's fields. Compare the exact
names, locations and required flags in the live and exported documents.
If an operation supports a subset of a domain enum, derive the published choices,
client validation and result filter from that subset. Check every domain value
through both validators and check unfiltered pagination separately (DIFY-DATA-08).
When changing an enum or removing `.value`, test each encoder that consumes it.
Equality with a string, formatting a query and encoding a JSON response can
give different results for the same member (DIFY-ARCH-04).
Replay the published strings through dispatch. A test passing enum members
directly can miss an operation that silently stops running.
When a field is shared by JSON and streaming responses, compare the decoded
values from both delivery paths. Normalize or reject unsupported values
before emitting each record. A framework JSON provider may handle neither path.
When replacing a serializer, capture the same field on list, create and
update responses separately. Replay a zero count through the consumer's
decision. Unifying the types can change a previously working branch.
When stacking decorators, wrap the preceding layer and carry its public schema
metadata through each guard. Keep layer-specific checks on their declaring
wrapper. Inspect the rendered operation after registration.
Compare live and offline documents from independent renders. Sort only
order-insensitive metadata in its OpenAPI context. Compare literal examples
and defaults with their input values. A shared generator can change both
outputs the same way.
Shared compatibility code MUST isolate render options across concurrent requests.
Restoring an application setting in `finally` alone assumes nested exits.
The set of advertised operations and the set of handlers are the same set. Each handler
carries a one-line docstring that states its effect and precondition (it becomes the operation
description), binary and multipart bodies are documented as such, and a test enumerates the
routes of a controller so a new route cannot ship undescribed or uncovered. When moving
routes between blueprints or namespaces, exercise the published method and full path
through the mounted application. A generated schema can repeat the same prefix error
as the router.
Compare method and path pairs even when separate resources share one URL.
Register the methods together or verify that document generation merges
them in either registration order.
Check the generated response decoder against each successful media type, including
binary, streaming and no-result variants of a 200 response. JSON `null` is a
body in its own right. A waiver for the JSON response
linter still needs a matching transport contract. Check error media types
separately. A binary download can return a JSON error.
Advertise byte ranges only where the serving layer implements them.
For seekable media, request a slice through that layer and check the
status, content range, length and actual bytes against the full response.
If a runtime object carries request history for the caller, exclude that
history before serialising response deltas. Preserve it on the runtime
object even when the stream ends in an error.
For a bodyless status, omit the response model and payload. Assert the status
and empty bytes through the HTTP client. The client must skip JSON decoding.
Select the body codec by parsed, case-insensitive media type. Preserve valid
parameters such as the charset when sending the header.
Request media types are alternatives. Choose a supported representation
consistently for parameter discovery, validation and transmission. Never
combine the required fields of different representations.
Apply object defaults only after decoding a valid object or accepting an
explicitly optional missing body. Reject a failed decode or unsupported
media type before filling defaults, even if every field is optional.
If the contract accepts a field in several locations, define precedence and handle
missing, empty and invalid values explicitly. Resolve the value once. Validate a
structured header in full before extracting any field from it.
Specify whether precedence selects an entire payload or individual fields.
Test a partial higher-priority source against a complete fallback. A reader
that merges the two may execute a request the caller never submitted.
When moving validation between layers, exercise each entry point before
removing its old check. For a format field, distinguish an unknown value
from a supported value that disagrees with the content. Specify whether
the field selects a parser or the parser determines the stored format.
Validation errors MUST identify the original field. Preserve the path as segments,
including empty keys. Split a JSON Pointer before unescaping each segment once.
For a URI fragment, percent-decode the pointer before splitting. A slash in
a name is escaped inside its segment.
Append field names supplied separately by the validator unchanged.
Settings reads MUST describe the policy in effect. When no record exists, match
what the executor does in its absence. A default used to create a new record may
activate behaviour that is currently disabled.
When changing a shared operation, check every public adapter. A nullable
argument can still be required by the service. Verify that each adapter
parses and forwards the supplied value and handles omission.
When omission means inheritance, resolve the value into the command
before dependent validation or upload. Checking only that the owning
record has a value can leave the command incomplete.
Where `null` clears state, compare SDK types, encoded omission and
explicit `null` against both an existing record and a missing one.
Check the resulting state even when the server accepts the request.
For nested responses, check omission, explicit `null` and an object with
nullable fields separately. Replay each supported writer's output through
each supported decoder. Optional object keys can still reject `null`.
Compare the keys after decoding with the keys the endpoint promises.
A generated default can restore a field that the server deliberately omitted.
Validate each published default against the field's own schema. An internal
placeholder for an omitted property MUST NOT become a default that a client
could copy into an invalid request. A schema check alone misses this.
Compare the field paths in every localized reference with the serialized
response. Populate sibling arrays with distinct items. Moving one list
under another can leave every field name intact. Where two routes share
a parser, check both sets of examples against the same accepted inputs.
Check the request a reader actually copies from each published example.
Use a service URL that already includes a path and version. Compare the
method, final path, required headers and decoded fields with the operation.
Check the values the handler receives. An obsolete key can be silently
ignored while the request still validates.
Label fields accepted solely for compatibility and name what actually
controls the result. Vary the field and that control independently.
For imported operations, compare each advertised default with the request
sent when the caller omits that field. If the remote service owns the
default, verify omission on the wire. Repeat with an explicit empty value.
Check the converted request against the selected operation's schema
before dispatch. Parsing a string as JSON proves neither the required
container type nor the presence of required nested fields.
For deployment-specific limits, check a value on each side of the
generation-time default. A shipped validator can freeze that default.
Test the transport separately to see whether it invokes the validator.
The wire encoding MUST preserve field shape and multiplicity. Decide per field whether
an empty value is sent or omitted. Equivalent scalar declarations, including a single
`anyOf` branch, MUST encode the same value. Parse accepted boolean literals explicitly.
When consolidating validators, exercise the inherited implementation
through each former caller. Compare accepted types, converted values
and rejections. A shared method can accept a field without converting it.
When filtering a form, use the validated mapping for both remote checks and
persistence. Retain fields by schema membership and presence after conversion.
A required switch can pass validation and then disappear if the collector tests
its converted value for truthiness (DIFY-ARCH-06).
Where a schema allows provider extensions, verify that parsing preserves
their values. A generated type accepting extra fields says nothing about
whether its runtime decoder keeps them.
For tools with runtime declarations, compare the schema presented to the
model with the actual invocation payload. Use the effective declaration
for conversion or reject incompatible overrides. A list of fields to
convert is not necessarily the list of fields allowed through.
Check every model call in a multi-step operation. Keep invocation controls
such as stop sequences in their declared fields and apply zero-value
semantics per parameter before forwarding provider options.
Reserve each invocation control for one owner. Filter old saved options
before expanding a settings map into SDK arguments. A second `stream`
can break dispatch even when both values agree. Select the response
decoder from the same effective mode as the request.
When several settings contribute to one list, assemble it once. Check
the combinations as well as each setting in isolation.
For independent controls of the same type, give each a different value
and vary or omit one at a time. Check the final request for unintended
changes to its neighbours.
Distinguish what the adapter can provide from what the provider supports
natively. Advertise a fallback only on paths that implement it. Select the
outgoing format from the original provider metadata. Replace conflicting
format parameters and validate both paths against the same output schema.
Use the wire format's type distinctions for every element. JSON booleans
MUST NOT satisfy a numeric schema even when the runtime treats them as
integers. Form text may have separate conversion rules.
Convert numeric text only where the field contract allows it. A shared
JSON decoder cannot infer the output type from a string's spelling.
Check its result against the receiving schema, including nested fields.
On input, distinguish a missing required array from an empty one before
applying defaults. Validate a bad record after a good one and verify
that the caller observes a failure for the whole required result.
For a required array, verify the serialised response with no records and
with all records filtered out. A zero-length collection can encode as
`null` or disappear when constructed differently.
In a JSON template, a variable that supplies a whole value MUST retain its
type. Its prompt text may intentionally hide empty collections. Keep that
rendering decision out of the JSON encoder.
For exact integers, avoid a floating-point round trip. Specify the supported range
and accepted notations. Reject non-finite numbers and conversions that would silently
round a value the contract promises to preserve.
Run the same inputs through preview and execution after importing the schema.
Compare actual requests and rejected inputs. The shared encoder alone cannot
detect a conversion applied by only one caller.
When moving a conversion into a shared adapter, remove matching conversions
from its callers. Verify each field's shape at the last handoff on every path.
When a mode selects default rules, compare the actual preview with processing
after saving. Each stage must see the same effective options, including
defaults materialized only when writing the record.
For a union of distinct types, retain the full schema and preserve the supplied
value's valid type. Reordering the branches MUST NOT turn an array into a string.
Resolve nullability separately. For an object or null, a leading `null` branch
MUST NOT select a string fallback before the object branch is considered.
For incoming query parameters, read each field with its declared cardinality.
Keep a singleton list as a list and preserve the order of repeated values.
Converting the whole query to lists also changes scalar fields such as `page`.
An exception to a shared validation limit applies
only to its declared operation, parameter location and field. When a list uses repeated
parts, send one per value in order. Reject conflicting shapes for a field in either arrival
order. The multipart encoder owns both the boundary and its declaration in the header.
For client shorthand such as a folder path, verify that local validation
admits the advertised form and that its expansion fits the operation's
specific file shape. A list of attachments and a map of paths can both
have a `file` binding.

**Why.** Two descriptions of the same arguments drift: the advertised schema promises names and
ranges that validation does not enforce, clients send calls that fail, and a second accepted
spelling goes unnoticed (DIFY-SEC-02). An undocumented operation is used by guessing.

**Evidence.**

- `api/controllers/API_SCHEMA_GUIDE.md` › Principles ("Keep runtime validation and Swagger
  documentation wired to the same Pydantic model").
- `c4caa7c4016` doc: props.appDetail.api_base_url (#2597) replaced
  a fixed host while keeping a second `/v1` in the examples. #2601
  removed the duplicate. `dfa9a919061` (doc) fix: update cURL examples
  to include Authorization header (#11750) fixed the text used for both
  display and copying. The fallback example already had the header.
- `4e5789df895` docs: Optimize Response data array object indentation for
  the /messages interface (#19922) nested message fields under `data`.
  The Chinese list still placed `agent_thoughts` inside `message_files`.
  `a174ee419e5` chore: fix some api desc (#24715) changed the ordinary
  workflow example in English and Japanese but the version-specific one
  in Chinese. Both handlers used the same parser. #40929 removed these templates.
- `de9c7f2ea44` Update template.zh.mdx-fix document update metadata body
  param (#20659) corrected `type` to `value`. With the former key,
  the current metadata model accepts the item with its value unset.
- `973b3854b46` add dataset info in response (#21406) returned `dataset`
  from document creation but left it out of the response field list.
  `d60287621a0` add dataset info in response (#21413) updated the
  serializer and fetched the dataset after saving.
- `aeb882288dd` — eleven hand-written tool schema blocks removed; "Tool input schemas are
  generated from the argument models."
- `134eb1a2155` fix(api): document multipart upload bodies and binary download responses (#47067).
- `5ec387b6448` refactor: replace inline api.model with Pydantic BaseModel in model_config
  (#34930) registered an optional string for `model`. The handler passed raw JSON
  to a validator requiring an object. `c42ee2fbac9` refactor(api): align app model
  config write contract (#42979) parsed with the registered model and passed
  only supplied fields to the app's validators.
- `b3e5f29421d` fix(app): derive get-app --mode whitelist from listable app types
  (#37761) excluded three runtime or roster modes from the query and generated
  CLI choices. The CLI now consumes the server catalog (#42608).
- `7fec29b7384` test(api): bring the console activation tests under strict
  pyrefly (#46184) exercised activation through the registered route.
  Repeating a successful submission exposes a disagreement between the
  documented description and the typed error.
- `6c537c4a62e` fix(api): keep Swagger docs through RBAC and web edition guards
  (#44000) propagated `__apidoc__` without copying all wrapper attributes.
  Three generated DELETE responses changed from generic objects to HTTP 204.
- `b4e3a9095b6` fix(agent): support agent-id chat and inline draft bindings
  (#37483) added GET and POST on the same chat URL in separate resources.
  The generated contract listed only GET there.
- `85698ca4f7c` chore: cleanup tools, remove useless code (#4833)
  removed the built-in provider's format validator. The inherited method
  checked select options but lost the boolean conversion added by #2875.
  #8449 repaired the text type check and #8785 handled optional nulls.
- `1779cea6e3a` fix: model provider credentials null value validate failed (#2009)
  passed the filtered form to provider and model validation and returned that
  form for encryption. Both stages now depend on which fields the filter keeps.
- `c2a3f459c73` fix(api): return proper HTTP 204 status code in DELETE endpoints
  (#32012) — Flask-RESTX sent a bare `204` as JSON with status 200.
  `ea5e487d3cd` fix(api): stop returning 204 with response body and add CI check
  (#36489) removed success objects that the server discarded on the wire.
- `dbceb3067e5` refactor(api): migrate console tag responses from marshal_with
  to BaseModel (#35208) kept `binding_count` as text on reads but changed
  write responses from `0` to `"0"`. The editor tested truthiness until
  #38231 switched to a numeric comparison.
- `079af312c6e` fix(contracts): include account avatar url in profile schema (#36924) —
  the generated response had lost the computed `avatar_url`.
- `0ba66ab1552` refactor(api): deduplicate shared controller request schemas
  into controller_schemas.py (#34700) retained the manual rename check.
  The model schema still accepted an absent or blank name in manual mode.
  #37592 published separate manual and automatic branches.
- `9121f24181f` refactor(api): deduplicate TextToAudioPayload and MessageListQuery
  into controller_schemas.py (#34757) shared a description that promised
  control over streaming. The controllers never passed the switch to
  synthesis. #37595 identified it as a compatibility field.
- `baf775134eb` fix: improve Service API OpenAPI contracts (#37592)
  copied `user` into the JSON body and its variants, taking the location
  and required flag from the Service API token decorator.
- `19838972dc2` fix: add service api openapi descriptions (#37595)
  preserved explicit tags. The live and export tests expected opposite
  orders for the same chat operation. `92016aa1396` fix(api): align Service API
  OpenAPI contract (#41248) moved sorting into the shared finalizer and
  kept JSON errors separate from successful file responses.
- `e0c6ca99305` fix: GET query parameter OpenAPI contracts (#37378)
  removed two export-time conversions. Two `Parser` models shared a name.
  The generated webhook query had the data source preview fields until
  the handler declared its own `node_id` query.
- `4fd4615c567` fix: avoid trial workflow schema model collision (#36061) gave
  trial accounts a distinct component. Today's `TrialSimpleAccount` permits
  missing names and emails. Conversation `SimpleAccount` requires both.
  `7aba539e820` feat: app deployment v2 (#39829) promoted inline enums
  into shared components. An occupied name can also be the fallback.
- `1bd621f8199` remove .value (#26633) returned plain `Enum` members from
  retrieval settings. JSON encoding failed and the string `hybrid_search`
  selected neither search. `24cd7bbc622` fix RetrievalMethod StrEnum (#26768)
  restored both behaviours before the later explicit projection to strings.
- `4bd31206907` feat(api): expose logical document deletion through Service
  API (#44970) permits a logical document's initial row version of zero.
  An asset revision starts at one. Both requests carry an idempotency key.
- `1efd365b62d` fix(swagger): Apply the inline-nested-dicts patch to HTTP
  Swagger endpoints (#35952) shared registration of anonymous models with
  offline export. The renderer temporarily changes an application setting.
- `6b49889041f` fix: messagefeedbackapi support content (#11716) added a required
  nullable argument for feedback. `39df994ff9c` fix: create_feedback args are wrong
  (#11962) forwarded `content` from Web and Explore before either parser read it.
- `9234a2293d3` improve type hints using typing.Literal and add type annotations
  (#25641) narrowed the former Python SDK's feedback rating to two strings
  even though the service accepted `null` and the client could still send it.
- `458aa4892d8` refactor(api): migrate web chat endpoints to BaseModel (#37962) and
  `904fadde208` refactor(api): remove member field compatibility (#37966) left audio
  bytes and streamed trial responses with generated object validators.
- `d70fa2847bb` add Accept-Ranges header for audio/video files (#19119)
  selected the header by media type without changing which bytes were sent.
- `bc38ce59f74` fix: load Agent text-to-speech voices from the dedicated endpoint
  (#42575) documented audio formats for synthesis. An unavailable message can
  instead return JSON `null` under the same status.
- `a154a4d6740` refactor(api): inject TextToSpeechVoiceQuery into agent TTS
  voices via the decorator (#43006) tested rejection of an omitted language.
  The published query marks it required but only the default error covers 422.
- `639e12a306c` fix: request /api/datasets raise exception (#36591) accepted
  missing weight settings but emitted nulls rejected by the generated validators.
  `9ddd98a2650` fix(api): preserve dataset nested null shapes (#36611) emitted
  objects with nullable members and aligned their decoders.
- `8c6e6553807` feat: API docs for /files (#24423) moved the prefix to a blueprint.
  `424fdf4b521` fix: flask_restx namespace path wrong (#24456) mounted the Files, MCP and
  Service API namespaces at their blueprint roots to avoid an extra path segment.
- `841e53dbbe5` feat(trace): support external trace id propagation (#22623) resolved
  the caller's ID from a header, query or body in that order. `bc7e82dc72c` fix(api):
  ignore traceparent headers the spec rejects (#44884) stopped accepting a plausible
  trace ID inside a malformed parent header.
- `119e6af2a9e` fix(api): honor DELETE JSON body in model_validate (#41288) —
  a nonempty query selects the whole query. The body is a fallback only
  when there are no query parameters.
- `f8dd276e2c9` refactor(controllers/console): dep-inject workflow payloads
  with @model_validate (#41244) moved the publication model behind a silent
  JSON read. Decode failure and an empty object now produce the same defaults.
- `ad8e79c440e` assign dataset indexing_technique to args if not explicitly
  provided (#20597) passed the resolved technique to file creation.
- `e340fccafb8` feat: integrate flask-orjson for improved JSON serialization
  performance (#23935) registered a Flask provider. `3d5a4df9d0d` chore: use
  orjson in streaming event JSON serialisation for performance improvement
  (#24763) changed the event encoder independently.
- `82033af097d` clean un-allowed special charters when doing indexing estimate
  (#10153) reused the cleaner but passed the inner options. `5f21d13572a`
  fix: handle KeyError when accessing rules in CleanProcessor.clean (#10258)
  restored the enclosing `rules` key.
- `054d3f0da52` refactor: split changes for api/tests/test_containers_integration_tes…
  (#29897) tested the schema enum in isolation. `fb5edd0bf65` refactor: split changes
  for api/services/tools/api_tools_manage_servi… (#29899) removed the service checks
  and saved the detected format on update. Until #29289, both create and update
  could reach the document parser despite an unknown format field.
- `25957d917a7` Add default values for optional parameters in API tool and
  parser (#2491) used the parameter schema at import and request time.
  `26ff59172eb` fix: fix OpenAPI Schema Import Pydantic Validation Errors for
  Complex Default Values (#27159) cleared complex defaults on import. The
  request builder still consults the original schema.
- `157758f0d99` test(api): bring structured output, code node and hit service
  tests under strict pyrefly (#46461) validated provider records but treated
  a missing list as empty and converted a boolean score to a number.
  The gateway in #44483 rejects both before projecting hit-test results.
- `453fbb52b8c` fix(trigger): reject JSON booleans for webhook number parameters (#45626)
  checked both scalar values and every item of a numeric array.
- `2266001d19d` Fix some prompt typos (#18645) moved `songs` out of a
  second `properties` layer that left its type unchecked. `0d8c02ca62d`
  docs: fix typos in api comments and prompt example (#39838) corrected
  both the property and its required name from `aritst` to `artist`.
- `a769edbc89d` Fix/custom tool any of (#2625) — custom tool bodies gained a separate
  `anyOf` converter. It parsed boolean text while the direct branch used truthiness.
- `3542d55e672` improve: generalize tool parameter converter (#4786)
  rebuilt arguments from static declarations, dropping all inputs when
  those declarations were empty. `52ec152dd34` fix: incorrect parameters
  transforming while validating (#4928) kept the inputs and converted
  matching fields. Static types still determine that conversion.
- `fe2b8bd3466` fix(tools): preserve exponent-form custom API body numbers (#45548) —
  both request encoders learned exponent notation. Invocation still converts
  declared numeric inputs before reaching either encoder.
- `083ef2e6fce` improve: exract Code Node provider for each supported scripting
  language (#4164) shared a string output declaration across Python and
  JavaScript defaults. `b9f56852dc7` fix: resolve JSON.parse precision issue
  causing 'list index out of ra… (#21253) recursively converted strings
  with signed exponents before the node could check their declared types.
- `2a99ac015e8` fix(trigger): keep webhook form/query integers exact and reject
  non-finite numbers (#44706) parsed integer text directly after checking finiteness.
- `d7c0bc8c239` feat: Add response format support for openai compat models (#12240)
  wrapped `response_format` in the common adapter. `6ea77ab4cdc` fix: DeepSeek API
  Error with response format active (text and json_object) (#12747) removed three
  earlier wrappers that now produced `{"type":{"type":"json_object"}}`.
- `0bd201254da` fix(workflow): restore structured output fallback and boolean
  types (#44962) exposed prompt support to ordinary nodes while polling still
  required native support. Both the prompt and native schema retained booleans.
- `7522ae14b25` fix(agent): preserve plugin-declared model parameters through
  Agent Soul (#40163) retained plugin settings and passed them to the runtime
  through `extra_body`. The generated TypeScript type admits extra keys.
- `8340d775bd0` Improve: support custom model parameters in auto-generator
  (#22924) passed the entire settings map to rule and code generation.
  `28a4859218b` fix(api): respect configured model params in prompt generator
  (#41165) separated `stop` and dropped non-positive token limits on prompt edits.
- `fa34b9aed67` Modify model parameters in Spark LLMs and zhipuai LLMs
  (#8078) exposed `stream` as a GLM parameter. Streaming passed it twice.
  Blocking could request a stream and select the blocking decoder.
  `da25b919804` fix: remove the stream option of zhipu and gemini (#9319)
  removed the rule, so the former GLM parameter filter discarded the saved key.
- `966e65bb662` fix: zhipu ai web_search not work (#9058) moved an
  explicit search setting into `tools`. Supplying a function then
  replaced that list, losing either value of the switch.
- `fdfbbde10d8` [seanguo] modify bedrock Claude3 invoke method to converse API
  (#5768) populated `topP` from `temperature` whenever `top_p` was present.
  Equal inputs masked the substitution. Sending only `top_p` raised `KeyError`.
- `1f4b6c84e0d` fix: fix mcp tool parameter extract (#33258) inferred object
  parameters from composed schemas but tested nullable objects only with `null` last.
  `3941e2d925a` fix: don't stringify list values for union-typed MCP tool parameters
  (#44182) — a single type picked for display had also driven the runtime cast.
- `bc14ad6a8f6` fix: map checkbox and json_object types in MCP schema publishing
  (#34226) forwarded object properties, required keys and additional-property
  policy. Local definitions and other object constraints were left out.
- `b2bcb6d21a8` Fix: Remove core/tools from pyrightconfig.json and fix type errors
  (#26413) moved body parameter discovery inside the media-type loop.
  Invocation still stops after the first representation.
- `8b89447549d` Fix Custom Tool File Upload: Resolve Multiple Files Recognition and Multipart
  Boundary Issues (#14014) — emitted each file and let the HTTP library supply the boundary.
  `96c2a718fe4` fix: encode OpenAPI form arrays as repeated fields (#45685) preserved multiple
  values under one name in URL-encoded forms.
- `e482588ef83` fix: ConsoleDatasetListQuery request.args.to_dict() (#31598)
  restored scalar pagination but flattened `tag_ids`. The Console and Service API
  dataset lists now read each declared list with `getlist` before validation.
- `a06bc83cf02` fix(api): send custom tool JSON bodies as JSON when the content type has
  parameters (#44908) — a charset no longer caused the JSON request to use form encoding.
- `38ca3b29b51` add support for swagger object type (#3426) decoded a
  string with `json.loads` and kept the original string on parse failure.
- `2c3cbd50455` fix(api): reject conflicting multipart file shapes (#44903) — a direct file
  and a nested file targeting the same field now fail in either order.
- `9253852eed1` feat(cli): send a folder as one part per file (#44356)
  keyed each part by relative path. Its workflow attachment test called
  the builder directly, skipping local schema validation.
- `6f79102c0c2` fix(nodejs-client): allow empty keyword filters in list APIs (#44097) kept
  an explicit empty filter on the wire. `5d03316964f` fix(nodejs-client): accept empty
  pagination cursors (#44265) omitted an empty first-page cursor.
- `949e5c284ea` fix(nodejs-client): allow long knowledge document text (#44679) — lifted the
  generic string limit only for the document body field on creation and update.
- `e349abd5043` fix(deps): patch API and agent backend CVEs (#45041)
  kept the SDK event union in the runtime model and exposed the nested
  response as an object so new SDK variants could not break OpenAPI generation.
- `8bff29dd429` fix(agent-runtime): return an empty array when no shellctl
  jobs match (#48410) initialised a non-nil Go slice. The Python client
  requires an array even when there are no jobs.
- `efe37c59ae5` fix(agent): omit prompt history from LLM gateway streams
  (#45137) kept provider-specific prompt fields available for invocation
  without serialising them again on every output chunk.
- `6fad719e420` chore(fix): Invalid quotes for using Array[String] in HTTP request node as
  JSON body (#12761) used JSON for string arrays. `7230497bf4a` fix: empty arrays should
  convert to empty string in LLM prompts (#23590) then changed the shared text projection.
- `baabe8e1310` fix(apps): allow unset model selections in list and detail responses (#46593) —
  a response model stricter than the data it serialises.
- `f91cb450416` fix(agent): resolve refs under schema-keyword property names
  (#45093) distinguished a property called `default` from a literal default.
  `a6c9ae88b0f` fix(agent): decode JSON Pointer refs in structured output
  (#46264) used the same name decoder for checking and expanding a reference.
- `bd5b9385719` feat: Support allOf in OpenAPI properties inside schema #22946
  (#22975) expanded a referenced request body but concatenated enum lists
  before removing `allOf`.
- `7ba2cfb30b1` fix(api): align service api schemas with runtime behavior
  (#41943) removed null defaults from optional non-null document fields
  while keeping them for nullable fields.
- `f5d664887b3` chore: backend feature api exclude_vector_space (#36642)
  skipped the usage lookup for lightweight reads. The Console response
  omitted the field but the generated validator still required it. A later
  validator supplied zero usage and a limit of five on omission.
  `8acdb1538ba` refactor(api): trim workspace features response contract
  (#41948) excluded the field from the response model and regenerated the client.
- `cf069c10184` feat(api): make knowledge base description limit configurable
  (#45075) applied the deployment limit to Console and Service API request
  models. The generated Console validators still specify 400.
- `a53c834eb3c` fix(cli): decode JSON Pointer validation locations (#47390) — filtering
  empty segments pointed errors at the parent. Decoding `~1` before `~0` preserves a
  literal `~1` key.
- `c033030d8c6` fix: 'list' object has no attribute 'find' (#29384) extracted
  text from message parts but sliced from the first `{` to the last `}` before validation.
- `aef1c677211` fix: return disabled auto-upgrade settings when strategy is missing
  (#39494) — the scheduler selects persisted strategies. A missing model strategy
  must not appear to track the latest release before initialisation.
- `56b627899eb` — a generated operation description changed from a generic sentence to what the
  operation does, because the handler gained a docstring.

**Test case.** `uv run --project api --dev python api/dev/lint_response_contracts.py
--fail-on-mismatch` (CI "Run Response Contract Linter");
`api/tests/unit_tests/services/knowledge_agent/test_mcp_tool_contract.py` ›
`test_the_advertised_schema_is_the_one_derived_from_the_arguments_model`,
`test_every_advertised_tool_has_a_handler_and_no_handler_is_unadvertised`.
`packages/contracts/app-model-config.test.ts` ›
"preserves dynamic JSON parameters without synthesizing omitted configuration".
`api/tests/unit_tests/controllers/console/app/test_model_config.py` ›
`test_post_keeps_optional_values_for_domain_defaults`,
`test_post_persists_readable_configuration_variants`.
Gap: the generated validator accepts omitted and null `more_like_this`.
Completion accepts omission but rejects null. Including unset fields in
the dump alone turns the minimal publish from 200 to 400. Chat and
agent chat accept both and read back a disabled feature (DIFY-ARCH-07).
`api/tests/unit_tests/controllers/console/test_feature.py` ›
`test_get_tenant_features_success` and
`api/tests/unit_tests/services/test_feature_service_gateway.py` ›
`test_workspace_features_exclude_independently_queried_vector_space`.
Gap: decode the workspace response with the generated Web validator.
Assert that `vector_space` stays absent even when a separate usage read succeeds.
`api/tests/unit_tests/services/knowledge/datasets/test_application.py` ›
`test_tidb_retrieval_setting` checks membership. Gap: render both retrieval
settings endpoints and decode the bytes. For Qdrant assert the three string
values `semantic_search`, `full_text_search` and `hybrid_search`.
`api/tests/unit_tests/core/rag/datasource/test_retrieval_service.py` ›
`test_retrieve_internal_hybrid_weighted_attachment_flow` uses an enum.
Replay the decoded hybrid value with text and check that both searches run.
`api/tests/unit_tests/controllers/console/auth/test_activate.py` ›
`test_activates_a_token_only_invitation_without_reading_the_session`.
Gap: repeat the accepted request and look up the same operation in
the Console document. The handler and the error model agree on 403
for `already_activate`. The description under 400 still assigns an
already activated or invalid token to that status.
`api/tests/unit_tests/controllers/console/test_wraps.py` ›
`test_keeps_swagger_docs_but_not_rbac_checks_of_the_wrapped_view`.
`api/tests/unit_tests/controllers/web/test_flask_admission.py` ›
`test_edition_gate_wraps_the_admitted_view_so_guard_metadata_survives`.
`api/tests/unit_tests/controllers/console/agent/test_roster.py` ›
`test_agent_v2_console_routes_are_agent_id_first` checks path presence.
`api/tests/unit_tests/controllers/console/agent/test_api_access.py` ›
`test_agent_preview_chat_creates_and_reuses_conversation` exercises POST.
Gap: compare the mounted Console routes for `/agent/{agent_id}/chat-messages`
with `/console/api/openapi.json`. Flask registers both methods. The document
still lists only GET. In a two-resource fixture, reversing registration
order switches which method survives.
`api/tests/unit_tests/controllers/service_api/test___init__.py` ›
`test_openapi_json_endpoints_render` and
`api/tests/unit_tests/dev/test_generate_swagger_specs.py` ›
`test_generate_specs_writes_get_operations_without_request_bodies`.
Gap: also require exactly `node_id` as a required query parameter on
`/apps/{app_id}/workflows/triggers/webhook` through generated client validation.
`api/tests/unit_tests/controllers/service_api/test___init__.py` ›
`test_service_openapi_documents_decorator_user_contracts`,
`test_service_openapi_documents_conditional_payload_schemas`.
Compare the manual branch with
`api/tests/unit_tests/controllers/web/test_conversation.py` ›
`test_auto_generate_false_blank_name_rejected`. Repeat with the switch omitted.
`api/tests/unit_tests/controllers/console/explore/test_audio.py` ›
`test_tts_keeps_payload_values_and_authenticated_account` and
`test_tts_stream_preserves_split_signature_and_all_chunks`.
Gap: request the same utterance with `streaming` absent, false and true.
For each request, return fixed bytes and then an iterator. Verify identical
audio and check that only fixed bytes produce a content length.
Gap: in a fresh namespace, decorate the same rename model with optional and
required `user` in both orders. The first `WithUser` registration currently
sets both operations' required flags in this fixture.
`api/tests/unit_tests/controllers/openapi/test__app_response.py` ›
`test_supported_app_type_is_the_listable_subset_of_app_mode`.
Gap: feed the live `get.console_app` catalog entry to `cli/src/call/validate.ts`
and compare all modes with `AppListQuery`. They agree, but
`api/tests/unit_tests/services/app/test_query_service.py` ›
`test_unlistable_rows_count_in_the_total_and_drop_from_the_page_as_in_one_workspace`
pins a total that includes rows discarded after paging.
Gap: compare `AccountResponse` and `AccountResponseWritable` in
`packages/contracts/generated/api/console/account/types.gen.ts` against the
serialization and validation schemas of `api/fields/member_fields.py`.
Only the response requires `avatar_url`, including when the value is null.
`api/tests/unit_tests/controllers/files/test_upload_file_delivery.py` ›
`test_audio_preview_supports_ranges` checks only the header.
Gap: serve ten bytes and request `bytes=2-4`. The Flask route with a
delivery double returned 200 and all ten bytes for MP3 and MP4. For
partial delivery, expect 206, `Content-Range: bytes 2-4/10` and three bytes.
`api/tests/unit_tests/core/llm_generator/test_llm_generator.py` ›
`test_instruction_modify_rejects_invalid_model_output`.
Gap: send `[{"result":"ok"}]` both as one string and as two text parts.
Both currently yield the inner object. Keep `{"result":[]}` valid.
`api/tests/unit_tests/controllers/common/test_schema.py` ›
`test_register_schema_model_rejects_names_that_collide_after_normalization`,
`test_register_schema_model_rejects_model_registered_in_both_modes_with_different_shapes`.
`api/tests/unit_tests/controllers/console/datasets/test_datasets_document.py` ›
`test_endpoints_pass_request_context_and_map_application_errors`.
Gap: exercise a successful first upload that sets the indexing technique.
Compare `dataset.indexing_technique` in the response with a fresh read,
and check that undeclared fields stay out of the nested object.
`api/tests/unit_tests/controllers/service_api/dataset/test_document.py` ›
`test_create_by_text_parses_input_and_delegates`, `test_create_by_file_parses_multipart_input`.
Gap: omit the technique for a configured dataset. With the real application
service and recording ports, file creation inherited either technique.
Text creation called the upload port and then failed `KnowledgeConfig`
validation. Explicit values succeeded through both handlers.
`api/tests/unit_tests/services/knowledge/indexing/test_estimate.py` ›
`test_estimate_uses_automatic_rule_when_document_has_no_saved_rule`.
Gap: send identical paragraph text through automatic estimation and the
processor with the automatic rules persisted on document creation.
The estimate with empty options keeps three spaces. The processor with
stored defaults collapses them to one. Both remove NUL.
`api/tests/unit_tests/controllers/console/datasets/test_datasets.py` ›
`test_dataset_description_respects_configured_limit`.
Gap: start separate processes with limits 200 and 450. For 201 and 401
characters respectively, the server models and `zPostDatasetsBody` disagree
in opposite directions. The generated `OpenAPILink` call sends both inputs.
`api/tests/unit_tests/core/app/apps/test_base_app_generator.py` ›
`test_convert_to_event_stream` checks framing.
Gap: feed the same synthetic fields through `compact_generate_response`
in both modes. Unicode round-trips despite different escaping. A decimal
becomes a string in the blocking response but fails during event iteration.
Infinity produces a nonstandard JSON token in one mode and null in the other.
`api/tests/unit_tests/dev/test_generate_swagger_specs.py` ›
`test_generate_specs_match_live_openapi_payloads` checks export with a stale live cache.
`api/tests/unit_tests/controllers/service_api/dataset/test_metadata.py`
› `test_batch_document_metadata_parses_payload`.
Gap: parse a published update example and inspect the metadata item
forwarded to the service. Include zero, explicit null and omission.
Substitute the obsolete key in a negative control. Validation alone
does not distinguish it from omission.
`api/tests/unit_tests/fields/test_message_fields.py` › `test_base_message_list_item_has_no_metadata`.
Gap: serialize a message with one attachment and one agent thought.
Compare `data[].message_files[]` and `data[].agent_thoughts[]` with the
reference for each language. Check `has_more` at the page level.
`api/tests/unit_tests/controllers/service_api/test___init__.py` ›
`test_service_openapi_merges_public_api_reference_descriptions`.
Gap: compare the file guidance for both workflow run routes. With
different audio and video limits, check which one applies to `.mpga`
and `.webm` at upload. Test model support separately.
Gap: overlap cold Service API and Web schema requests on one Flask app.
When the first entrant finishes first, both return 200 but
`RESTX_INCLUDE_ALL_MODELS` changes from true to false. Reverse the exits
and it remains true.
`api/tests/unit_tests/controllers/service_api/test___init__.py` ›
`test_service_openapi_merges_public_api_reference_descriptions`.
Gap: give a model example ordered arrays named `tags`, `parameters` and
`labels`. The shared pass reordered the first two in a fixture while
preserving the third. All three are instance data.
`api/tests/unit_tests/controllers/console/explore/test_trial.py` ›
`test_trial_workflow_uses_trial_scoped_simple_account_model`.
Gap: with `packages/contracts/openapi-ts.enterprise-app-deploy.config.ts`,
generate `Order.status` and `Ticket.status` from the same inline enum
(`ORDER_STATUS_OPEN`, `ORDER_STATUS_DONE`). Reserve `OrderStatus` for an
unrelated object. Declaring Order first makes both generated validators
accept that object and reject the strings. Declaring Ticket first works.
`api/tests/e2e_tests/contracts/controllers/service_api/app/test_message_feedback.py` ›
`test_feedback_create_update_and_revoke`,
`api/tests/e2e_tests/contracts/controllers/web/test_message_feedback.py` ›
`test_create_update_and_revoke_user_feedback`,
`api/tests/e2e_tests/contracts/controllers/console/test_message_feedback.py` ›
`test_explore_feedback_create_update_revoke_with_cross_workspace_app`.
`sdks/nodejs-client/src/client/base.test.ts` › "messageFeedback builds payload from request object".
Gap: both Node overloads currently omit a null rating. Replay that body and
a content-only submission through the Service API. Both resolve to a
revocation today, deleting existing feedback or failing if none exists.
`api/tests/unit_tests/core/tools/__base/test_tool.py` ›
`test_invoke_supports_single_message_and_parameter_casting`,
`test_get_llm_parameters_json_schema_uses_effective_runtime_parameters`.
`api/tests/unit_tests/core/tools/plugin_tool/test_tool.py` ›
`test_plugin_tool_invoke_and_fork_runtime`.
Gap: return a runtime boolean from the mock daemon and invoke without
mocking conversion. With no static field or a static boolean, `false`
reaches the daemon as a boolean. With a static string the schema still
advertises a boolean, but the request contains `"False"`.
`api/tests/unit_tests/core/tools/mcp_tool/test_tool.py` ›
`test_mcp_tool_invoke_preserves_values_of_mixed_type_union_parameters`.
`api/tests/unit_tests/services/tools/test_tools_transform_service.py` ›
`test_convert_mcp_schema_to_parameter_preserves_anyof_object_type`,
`test_convert_mcp_schema_to_parameter_preserves_oneof_object_type`.
Gap: reverse the branches and compare both the model schema and the argument
at the remote call. Putting `null` first changes both to strings in these
two forms. The equivalent `type` array keeps the object in either order.
`api/tests/unit_tests/controllers/mcp/test_protocol.py` ›
`test_convert_input_form_to_parameters_jsonschema_validation_ok`.
Gap: compare the schema returned by `handle_list_tools` with the Start
node's input check. With `minProperties: 2`, a one-key object passes
the advertised schema but fails the node check. A property referencing
`#/definitions/item` can pass the node check yet fail to resolve on
the client. Both published schemas pass a meta-schema check.
`api/tests/unit_tests/dev/test_generate_swagger_specs.py` ›
`test_generate_specs_writes_openapi_with_resolvable_references_and_null_defaults`
checks document defaults. Gap: apply the same check to the Console and Web
`AccountProfilePatchPayload` exports. All five properties declare a null
default, yet supplying those defaults fails validation. See
`api/tests/unit_tests/controllers/console/workspace/test_account.py` ›
`test_rejects_null_or_unknown_changes`.
`api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_every_tidy_endpoint_says_what_it_does`.
`dify-agent/tests/local/dify_agent/protocol/test_protocol_schemas.py` ›
`test_pydantic_ai_event_data_uses_agent_stream_event_model`.
Gap: generate the public document, check the envelope and opaque payload,
then verify the runtime rejects a missing or unknown event discriminator.
`api/tests/unit_tests/controllers/inner_api/agent/test_llm.py` ›
`test_post_preserves_raw_prompts_without_serializing_them` checks each
delta, tool call and final usage, plus the prefix before a provider error.
`api/tests/unit_tests/clients/agent_backend/test_request_builder.py` ›
`test_request_builder_forwards_plugin_specific_model_settings_via_extra_body`.
Gap: send `enable_thinking: false` and `thinking_budget: 0` with temperature
through the Composer client and explicitly parse the same body with
`zPutAgentByAgentIdComposerBody`. The OpenAPI link sends all three, but
the generated Zod parser keeps only temperature.
`api/tests/unit_tests/core/plugin/impl/test_model.py` › `test_invoke_llm`
checks temperature alone.
Gap: hold `top_p` at 0.9 and change `temperature` from 0.3 to 0.5,
then omit it. The host keeps them independent at plugin dispatch.
Repeat at the provider's SDK boundary in both modes.
Gap: pass old settings with `stream` absent, true and false in each mode.
A synthetic call through `PluginModelRuntime` sends both values to the
daemon when supplied. Check the provider emits one effective choice
and uses the matching decoder.
Gap: in the same call, combine a function with `web_search` omitted,
true or false. The host preserves both fields. Inspect the translated
list at the SDK boundary, including the explicit opt-out.
`api/tests/unit_tests/core/llm_generator/test_llm_generator.py` ›
`test_generate_rule_config_with_variable_success` checks three stages.
Gap: compare all three invocations with code generation and prompt edits.
With the same settings, only edits currently pass `stop` separately and
omit `max_tokens: 0`. All preserve `temperature: 0`.
`dify-agent-runtime/internal/server/api_test.go` › `TestListJobsReturnsArray`.
`api/tests/unit_tests/controllers/console/tag/test_tags.py` ›
`test_get_uses_application_service`, `test_post_preserves_dataset_editor_permission`,
`test_patch_authorizes_snippet_before_update`.
`web/features/tag-management/__tests__/tag-item-editor.browser.spec.tsx` ›
"removes an unbound tag from the real list without a success notification".
`api/tests/unit_tests/core/helper/code_executor/test_template_transformer.py` ›
`test_transform_response_parses_json_result_and_converts_scientific_notation`.
Gap: run both default Code node scripts with strings `"1e"` and `"+2"`.
Both return `"1e+2"`. The shared decoder converts it to `100.0`, which
the node rejects for a string output. With `"2"` the text survives.
`api/tests/e2e_tests/contracts/core/workflow/nodes/http_request/test_http_request_executor.py` ›
`test_executor_with_json_body_preserves_numbers_and_strings`. Gap: record the HTTP
body for an unquoted `ArrayStringSegment` variable. A nonempty array retains its
elements, but an empty one currently sends `""` where a literal `[]` stays an array.
`dify-agent/tests/local/dify_agent/layers/output/test_configs.py` ›
`test_output_layer_resolves_json_pointer_escaped_defs_names`,
`test_output_layer_runs_agent_with_keyword_named_ref_property`.
`api/tests/unit_tests/controllers/service_api/knowledge_fs/test_resources.py` ›
`test_logical_delete_uses_row_version_and_public_deletion_status`,
`packages/contracts/knowledge-fs-logical-document-delete-contract.smoke.test.ts`.
Gap: compare the request models with the generated validators. The logical
delete model converts JSON `false` to revision zero. Zod rejects it but
accepts an eight-character key ending in a space that the header model rejects.
Gap: reference a string with `minLength: 3` and give the reference a sibling
`minLength: 1`. The exposed schema accepts a single character while the runtime
rejects it. Reverse the limits and check both again.
`cli/src/call/validate.test.ts` › "reports original property names from JSON Pointer paths".
`api/tests/unit_tests/controllers/console/test_wraps.py` ›
`test_should_prefer_delete_query_params_over_json_body`.
Gap: exercise `validate_request(ParserDeleteModels)` with a complete JSON
body and a query containing only `model` or only an unrelated key. Both
currently return 422. Calling the unwrapped handler with a constructed
model skips this selection.
`api/tests/unit_tests/controllers/console/app/test_workflow.py` ›
`test_publish_workflow_returns_success` varies the advisory result.
Gap: vary the request body too. At the parser boundary, truncated JSON
and a valid JSON object sent as `text/plain` originally raised 400 and 415. Both now reach a test handler with no publication fields set.
`api/tests/unit_tests/services/knowledge/external/test_adapters.py` ›
`test_gateway_rejects_malformed_provider_records` and
`test_gateway_preserves_missing_and_null_optional_provider_fields`.
Compare a missing `records` field with an empty list. Then send two
records, giving only the second a score of `true`, `"0.5"` or `0.5`.
Only the numeric score should yield both records.
`api/tests/unit_tests/controllers/trigger/test_webhook_request.py` ›
`test_json_number_rejects_booleans`, `test_validate_json_value_array_number`.
Gap: validate the album example from `api/core/llm_generator/prompts.py`
against a complete song with `artist`, then an empty song and a string
in place of the array. The schema passed a meta-schema check before and
after both fixes. Only the last version classifies all three correctly.
`api/tests/unit_tests/controllers/console/workspace/test_plugin.py` ›
`test_returns_disabled_settings_when_strategy_is_missing` and
`api/tests/unit_tests/services/plugin/test_plugin_auto_upgrade_service.py` ›
`test_creates_default_missing_categories_without_fetching_daemon` cover reads and backfill.
`api/tests/unit_tests/controllers/files/test_plugin_file_upload.py` ›
`test_multipart_upload_returns_strict_201_and_consumer_fields` sends `POST /files/upload/for-plugin`.
`api/tests/unit_tests/dev/test_lint_response_contracts.py` ›
`test_no_body_status_with_body_is_mismatch_while_empty_body_is_valid`.
`api/tests/unit_tests/controllers/console/test_apikey.py` ›
`test_key_routes_forward_stable_context_and_serialize`.
`sdks/nodejs-client/src/http/client.test.ts` › "returns null for empty no-content responses".
`api/tests/unit_tests/controllers/web/test_audio.py` › TestTextApi's `test_happy_path_and_session_forwarding`
and `api/tests/unit_tests/controllers/console/explore/test_trial.py` ›
`test_stream_records_usage_after_runtime_returns_before_consumption` check MIME types and bytes.
Gap: match those responses to the generated client. `zPostTextToAudioResponse` and
`zPostTrialAppsByAppIdChatMessagesResponse` both require records.
`api/tests/unit_tests/controllers/console/app/test_audio.py` ›
`test_agent_tts_keeps_same_account_messages_within_their_app` and
`test_audio_uses_existing_runtime_state_without_writes` with
`api/tests/unit_tests/controllers/service_api/test___init__.py` ›
`test_agent_tts_routes_document_voice_queries_and_binary_audio`.
Gap: compare the audio and JSON `null` responses. The transport decodes
both, while `zPostAgentByAgentIdTextToAudioResponse` accepts only binary values.
On the voices route, omitting `language` returns 422 before provider
resolution. An empty value reaches the provider double. The operation
describes HTTP 400 as an invalid language parameter.
`api/tests/unit_tests/fields/test_dataset_fields.py` ›
`test_dataset_detail_expands_missing_weighted_score_nested_fields` and
`test_dataset_detail_expands_legacy_null_retrieval_nested_fields`.
Gap: replay these weights through both generated clients. Check the supported
upgrade order. The #36591 decoder rejects null members in the #36611 output,
and the newer decoder rejects the earlier null objects.
`api/tests/unit_tests/core/helper/test_trace_id_helper.py` ›
`test_get_external_trace_id_priority`, `test_get_trace_session_id_ignores_invalid_lower_priority_value`,
`test_is_valid_trace_id_boundaries`, `test_returns_none_for_traceparent_the_spec_rejects`.
`api/tests/unit_tests/controllers/console/datasets/test_datasets.py` ›
`test_list_parses_repeated_filters_and_serializes_page`,
`api/tests/unit_tests/controllers/service_api/dataset/test_dataset.py` ›
`test_list_delegates_normalized_repeated_tag_ids`.
`api/tests/unit_tests/core/tools/custom_tool/test_tool.py` ›
`test_imported_form_array_sends_each_value`, `test_number_body_preserves_value`,
`test_do_http_request_serializes_json_body_when_content_type_has_parameters`.
Gap: import a required object with a required `city` field. The real
tool with a simulated HTTP transport sent an array, `null`, an empty
object and malformed JSON as a literal string. Assert zero requests for
each and one for a valid object.
`api/tests/unit_tests/core/tools/utils/test_parser.py` ›
`test_auto_parse_swagger_2_uses_host_base_path_and_schemes`,
`test_parse_openapi_to_tool_bundle_default_value_type_casting`,
`test_parse_openapi_to_tool_bundle_properties_all_of`.
Gap: compare the source and imported request schemas on a required enum
`[A, B]` constrained by `[B, C]` or `[C]`. Only `B` and then no value
should pass. The imported schemas currently allow all three in both cases.
Gap: `api/tests/e2e_tests/containers/services/tools/test_api_tools_manage_service.py` ›
`test_create_api_tool_provider_invalid_schema_type` checks only the enum.
For both writes, reject unknown values at the controller. Swap the OpenAPI
and Swagger hints on valid documents and read back the provider. The format
and tool URLs currently follow the document in both directions.
Gap: omit an optional array with a default of `["a", "b"]`. The imported
default is `None`, yet a query sends `item=a&item=b`. Check JSON body
defaults too. Compare an absent value with explicit false, zero and empty text.
Gap: import a JSON body requiring `left` and a form requiring `right`,
then reverse their declaration order. The tool advertises both fields
as required in both orders but sends only the first body's field.
`api/tests/unit_tests/core/tools/__base/test_tool_provider.py` ›
`test_validate_credentials_format_covers_required_default_and_type_rules`.
Gap: use a boolean field with a default. Compare omission, explicit
false, the string `"false"` and an invalid string at the provider callback.
The base formatter currently forwards both strings unchanged.
Gap: compare `ApiTool.validate_credentials` with `invoke` for imported JSON bodies.
For a direct boolean declaration, `"false"` and `"0"` currently send `true` on the
first path and `false` on the second. For a direct number, `"1e3"` sends `1000.0`
on the first path and fails before dispatch on the second. Single-branch `anyOf`
declarations give matching results on both paths for these inputs.
`api/tests/unit_tests/core/plugin/impl/test_model_runtime_factory.py` ›
`test_model_provider_factory_validates_provider_credentials` checks that extra
fields disappear. Gap: include a required switch and compare the plugin arguments
with a fresh read of the credential. With Graphon 0.9.0, a synthetic `"true"`
survives both as `True` while `"false"` disappears from both.
`api/tests/unit_tests/controllers/trigger/test_webhook_request.py` ›
`test_form_number_preserves_exact_integers`, `test_form_number_rejects_non_finite_values`.
Gap: compare raw query, form and JSON values at the parser boundary. All three
preserve `9007199254740993` but round `9007199254740993e0` down by one.
For `18446744073709551617` only the JSON decoder loses precision.
`api/tests/unit_tests/core/llm_generator/output_parser/test_structured_output.py` ›
`test_set_response_format`, `test_handle_native_json_schema` cover format selection.
Gap: pass both results through `PluginModelClient.invoke_llm`. Check that the
daemon receives a scalar `response_format` and any `json_schema` separately.
Check provider-specific wrapping at the plugin's outbound boundary.
`api/tests/unit_tests/core/workflow/test_structured_output_compatibility.py` ›
`test_structured_output_reaches_provider_and_preserves_nested_booleans`,
`test_polling_adapter_preserves_provider_capabilities`.
Gap: seed the model parameters with a previous `json_schema`. At the provider
stub the native path replaces it. Prompt fallback sends the stale schema
alongside `json_object` and the new schema in the prompt.
`api/tests/unit_tests/core/helper/test_creators.py` ›
`test_upload_sends_binary_package_as_multipart`.
`api/tests/unit_tests/controllers/openapi/test__multipart.py` ›
`test_multipart_rejects_conflicting_file_shapes`.
`cli/src/call/request.test.ts` › “sends a real folder through the local file deps”.
Gap: run `executeCall` with the catalog built by the API. A folder for
`import.skill.files` passes the CLI fixture but fails local validation
with the published schema. An explicit path map passes both. For workflow
`attachments`, even forcing expansion yields a map where the API requires
a list. Test with a list of paths as the control.
`api/tests/unit_tests/controllers/web/test_human_input_file_upload.py` ›
`test_remote_upload_delegates_to_human_input_upload_service` checks a URL in JSON and form data.
Gap: test combinations as well as individual fields. `zPostHumanInputFormsFilesBody` accepts
`{}` and `{url: "invalid"}`. The handler rejects both and gives a valid URL precedence over
a submitted file.
`sdks/nodejs-client/tests/http.integration.test.ts` ›
"allows an empty keyword when listing $name".
`sdks/nodejs-client/src/client/chat.test.ts` › "accepts an empty first-page cursor for %s".
`sdks/nodejs-client/src/http/client.test.ts` ›
"keeps string limits for queries, other body fields, and requests without an exemption".

### DIFY-EXT-05 — Generated and pinned artefacts change in the same commit as their source, by their generator

**Rule.** A change to a source of generation MUST include the regenerated output in the same
commit, produced by the generator and never edited by hand: request/response models →
`api/openapi/markdown/*.md` and `packages/contracts/generated/**`; an upstream service's contract
→ its pinned snapshot, provenance and lock (exported from a clean, committed upstream checkout,
with the pinned commit named in the message); the billing OpenAPI snapshot → `api/services/billing_client`;
locale files → `web/i18n/resources.generated.d.ts`; `pyproject.toml` → `uv.lock`. Preserve
upstream wire names with a serialization alias or an explicit naming-lint exception for
public fields. In Pydantic, select or exclude fields by model attribute, even when the
output uses aliases.
If a generator selects overrides by schema name, recheck each renamed or
derived model. Include nested alternatives the original schema rejects
as well as valid examples (DIFY-EXT-04).
For cached generation, distinguish the files a module owns from the
dependencies that can change its output. Check local declarations against
the former. Include the latter in the cache key even across public entry
points. Resolve dependencies with the language's module rules. A comment
can look like an import and a type expression can contain a real one.
Verify removals with a full generation into an empty, isolated output tree.
An incremental run can leave obsolete paths behind. Clean only the outputs
the generation owns, once before all writers sharing that tree run.
Scope generated-file attributes to the generator's outputs. Keep
handwritten neighbours reviewable. If exact bytes are required, compare
bytes. Text reads can normalise line endings before comparison. Include
the formatter configuration when reproducing a drift check.
When generation combines remote sources, validate the shape of every required
input before replacing any output. Distinguish an explicitly empty collection
from a missing field in a successful HTTP response (DIFY-EXT-03).
If the generator can skip an input, check required keys and layout-sensitive
dimensions against the consuming components. An inventory derived from the
output itself will also omit the missing key.

For a local package, regenerate and check each consumer's lock as well
as the package's own lock. A consumer may record optional requirements
even when it does not install that extra. Compare the declared constraints
and markers as well as resolved versions.
For each supported extra, check that the selected distribution satisfies
its active version range. A freshness check and a frozen export can both
succeed when the recorded range matches the manifest but excludes the
version being exported.
When a transitive dependency must stay above a minimum version, enforce
that minimum through the dependency constraints or a check on every
resolution. A lockfile records a selection. Regeneration for an unrelated
release can undo it. When groups share one lock, compare frozen exports
with the changed group both enabled and omitted. Check for downgrades
and changes of provider in both sets.
For a shared SDK, identify the services and adapters that use it, including
ones outside the feature being upgraded. Check what each client actually
sends with its own configuration. A new default can change body framing
without a change in the application call.
Verify the advertised runtime minimum separately for a locked example
and for a fresh consumer resolving the library's declared requirements.
The two installations can select different transitive dependencies.

Compare the artefacts available to each supported interpreter and platform,
including packages whose version did not change. Evaluate dependency markers
for that target and follow enabled transitive dependencies. A platform-independent
SDK can require a platform-specific library. Separate lost files or changed hashes from
metadata churn. A lock consistency check on one host cannot prove that
the target still has a compatible binary.

For workspace dependencies, follow each affected importer through the
lockfile, including optional peer dependencies. A catalog update alone
does not prove an older version is gone. Distinguish a remaining lock
entry from a module actually included in a deployed bundle.
Trace build and development tools separately from application dependencies.
Resolve a nested import from its actual caller. The workspace root may
be unable to load a module its framework uses successfully.
After an upgrade, import the dependency with the consumer's module
loader. Check that each export used by the application is callable where
required. Resolving a CommonJS entry can hide a missing ES module export.
For plugins sharing editor state or command objects, trace both the
sender and the listener to the module that owns the shared value.
Upgrade the affected packages together when they require the same
instance. Check a real state change across the plugin boundary. Even
a single copy of the core can leave two copies of a command.

**Why.** Consumers type-check against the generated output: stale output compiles against an API
that no longer exists and fails at runtime, and the drift check fails the pull request after
review is done. CI does not clone the other service, so the pin is the only description of the
boundary it can verify.

**Evidence.**

- `ce2495a4454` chore(dify-ui-docs,web): fix manifest placement, API cache graph,
  and Tailwind canonical lint (#48338) followed sibling entry points for cache
  invalidation while keeping attribute checks local. Its text scan still
  misses inline type imports and follows commented imports.
- `cec42af64f3` fix(knowledge-fs): repair Tidy CI contract checks — a feature commit left the
  contract comparison out of date and CI failed.
- `aeb882288dd`, `e7e8dde32fb`, `1e3f770acea` chore(knowledge-fs): pin the KnowledgeFS contract to
  e4a4b36 — three re-pins in one day of review fixes; the last commit exists only to bring the pin
  back in step.
- `1227f19c6a8` fix(web): patch React Server Components DoS (#39539)
  changed React, its renderer, the server component transport and the
  build plugin together. Four workspace importers changed.
- `8f3ad37264e` fix(deps): upgrade Next.js to 16.4.1 for October security
  fixes (LTS #44128) also pinned `@next/env`. Previous framework upgrades
  on that branch left Storybook resolving a separate 16.0.0 copy.
- `f0e739be430` fix: immer version and ref in code base (#27130) switched
  consumers from the default import to the named `produce` export.
- `02dc8357215` [chore] upgrade bedrock (#14387) pinned Boto3 1.37.1.
  `29684821999` downgrade boto3 to use s3 compatible storage. Fixes #15225
  (#15261) moved the same dependency to 1.35.99 for a storage consumer.
- `08026f73993` fix(deps): security updates for pdfminer.six, authlib, werkzeug,
  aiohttp and others (#30976) changed nine versions. At the unchanged
  jiter version the lock also lost eight GraalPy wheels. `55e6bca11ce`
  fix(http-request): prevent UUID truncation in JSON body (#31444)
  restored them. This difference alone does not establish a deployment failure.
- `f62926f0caa` fix: bump pyarrow to 17.0.0, werkzeug to 3.1.4, urllib3 to
  2.5.0 (#29089) restored urllib3 2.5.0 in the API lock. The 1.10.0 release
  had changed only the project version in `api/pyproject.toml` but moved
  the lock from urllib3 2.5.0 back to 2.3.0.
- `df570df2388` chore(deps-dev): bump the vdb group across 1 directory with
  15 updates (#33502) also downgraded SendGrid and changed its dependency
  from cryptography to ecdsa. The base API export still included an older
  cryptography through other dependencies.
- `aed56b1a8fa` fix: Revert "feat: initial support for Milvus 2.4.x (#3795)" downgrading
  to 2.3.x for Linux arm64 installation failure (#5414) removed the dependency on
  `milvus-lite` 2.4.7. `b414ea41d6f` dep: initial support for Milvus 2.4.x (#6084)
  restored it at 2.4.8 with a Linux arm64 wheel and a marker excluding Windows.
- `3a909827c3b` chore(deps): bump pillow from 12.3.0 to 13.0.0 in
  /dify-agent (#44463) changed the lock to 13 while the server extra
  still required a version below 13. Regeneration in #44836 restored
  12.3.0 before #44871 changed the requirement.
- `43c7f7b55e1` fix(deps): bump dify-agent Pillow to 13.0.0 for CVE fixes
  (#44871) updated the Agent manifest and lock. The API already resolved
  Pillow 13 but recorded the Agent server requirement as `<13`.
  `736b3a96a26` fix(deps): sync API lockfile with dify-agent Pillow constraint
  (#44917) corrected only the recorded requirement.
- `1c1c4d0d158` fix(api): sync the lockfile with dify-agent server dependencies (#47535).
- `ab3b0be88d8` chore: mark billing client generated files and add code
  owners (#45174) set LF and generated attributes on two snapshots and
  two modules. The transport and initializer are handwritten. The
  generator's `--check` reads text and accepts CRLF-only changes.
- `9a65350cf74` fix: rollback aliyun_trace icon (#25921) changed only the generated
  icons. `6157c67cfec` fix: sync aliyun icon SVG files (#26719) brought both
  sources into agreement with the new widths of 65 and 96.
- `9547c33067f` feat: add end-user authentication and connections (SNP-911) (#47362)
  split parameter responses. It added `InstalledAppParametersResponse` to
  `strictZodSchemaNames` but left out `WebAppParametersResponse`.
- `ad90cb91113` fix: preserve generated API contracts during local development (#41834)
  disabled per-job cleanup. `packages/contracts/package.json` clears `generated/api`
  before a complete generation when `CI` is nonempty.
- `cb0857d1e69` fix(web): sync doc paths and gate releases on published docs (#46938)
  stopped the docs generator on HTTP failure. A JSON response without `paths`
  still contributes an empty set of API links.
- `5e09ac696c0` fix: add composer configuration and delete DifyClient->file_client (#18574)
  advertised PHP 7.2. The example locked `symfony/deprecation-contracts`
  3.5.1 through Guzzle, requiring PHP 8.1. The current lock selects 3.7.1
  with the same minimum.
- `8c6d87f08a6` chore: Update vulnerable eslint dependencies (#23192)
  constrained older `@eslint/plugin-kit` resolutions. Markdown and Unicorn
  already used 0.3.4, but ESLint still resolved 0.3.3. Check all three
  dependency paths when verifying the minimum.
- `f87db2652b3` chore(deps): bump @lexical/selection from 0.36.2 to 0.37.0 in /web (#27108)
  redirected the direct selection import to a second core already in the lock.
  In a 0.36.2 editor, the helper could no longer see the active selection state.
- `f94972f6627` chore(deps): bump @lexical/list from 0.36.2 to 0.38.2 in /web (#28961)
  kept a single 0.37.0 core. The toolbar dispatched a 0.38.2 command
  while the React plugin registered the 0.36.2 one.
  `6942666d03d` chore(deps): update @lexical packages to version 0.38.2 in package.json and pnpm-lock.yaml (#29260)
  aligned those imports and removed the overrides.
- `api/README.md` › API contracts ("Update the backend schema owner and regenerate contracts
  instead of converting types manually or editing generated files"); `api/AGENTS.md` ("Never edit
  the generated modules or snapshots by hand"); `4471b285c35` ci: enable Ruff N815 (#44118).

**Test case.** `uv lock --project api --check` (CI "Check UV lockfile");
`uv lock --project dify-agent --check`;
`dify-agent/tests/local/test_packaging.py` ›
`test_project_dependencies_split_client_and_server_requirements`.
`packages/dify-ui-docs/src/pipeline/api/__tests__/extract.spec.ts` ›
"tracks cross-subpath dependencies and cache invalidation while scoping attribute coverage to the module".
Gap: change a sibling's exported type from string to number. Compare the
resolved type and cache key for a named import, `import('./beta').Beta`
and a commented import. Only the first two should invalidate the cache.
Gap: export the Agent server extra from #44463 in isolation. With
uv 0.11.31 the lock check succeeds and the frozen export includes
Pillow 13.0.0. Compare the exported version to the server requirement
independently. Repeat with #44871, which permits that version.
`api/tests/unit_tests/extensions/storage/test_aws_s3_storage.py` ›
`test_s3_client_socket_config_preserves_existing_options`.
Gap: capture the same five-byte PUT just before transport in `AwsS3Storage`
and `OracleOCIStorage` with explicit credentials and the same HTTPS endpoint.
With Botocore 1.43.108 and `when_supported` in the environment, only the
second emits an `aws-chunked` body with a checksum trailer. With
`when_required` both send five bytes directly. Check provider compatibility
separately.
Gap: export the API on either side of #33502 with `uv export --frozen --no-dev`
and repeat with `--no-default-groups`. Both move SendGrid from 6.12.5 to
6.12.4 and cryptography from 46.0.5 to 44.0.3. Check both again after #34210.
Only cryptography has moved back up at that point.
`web/app/components/workflow/note-node/note-editor/toolbar/__tests__/hooks.spec.tsx` ›
"toggles a selected paragraph into and out of a bullet list",
"preserves the selected range when opening the font chooser and applies its font size".
Keep the list plugin installed in these tests. A dispatch spy would pass
even when the paragraph stayed a paragraph.
Gap: compare filenames and hashes in `api/uv.lock` across regeneration.
Remove a wheel needed by one target while retaining the version and source
archive. The target comparison should flag the loss even if the current host
still passes the lock check. Repeat with a transitive wheel and a second
target on which the dependency is disabled.
Gap: replay the 1.10.0 lock change against a test minimum of urllib3 2.5.0.
The check should reject that resolution even though none of the direct
requirements changed. Accept the corrected lock and a later compatible release.
Gap: test `composer install` in `sdks/php-client` and the copy-in example in
`sdks/php-client/README.md` independently at the documented PHP minimum.
The checked-in lock alone cannot establish the second result.
Gap: compare the paths from Next.js and the Storybook Vite plugin to
`@next/env` before and after the LTS override. Resolve `sharp` from Next.js
and resize a small image. Importing it directly from `web` fails on a
workspace install even when the framework can resize the image.
Gap: for a React update, follow the UI, application and shared package
peer resolutions. Check the server transport separately from React.
`web/app/components/workflow-app/hooks/__tests__/use-nodes-sync-draft.spec.ts` ›
`strips temporary entities and private data, uses the latest hash, and stores the result`.
Gap: load `immer` as an ES module from `web`. The named `produce` is a function
and there is no default export. Importing the path returned by `require.resolve`
instead yields an object as the default.
Change only a server extra in a temporary checkout. Check both locks even
when the API's selected package version stays the same.
`api/dev/generate_billing_client.py --check`; `api/dev/generate_knowledge_fs_contract.py --check`
(`.github/workflows/knowledge-fs-ci.yml`); `pnpm -C web i18n:check` (CI "Check generated i18n
types"); `.github/workflows/autofix.yml` regenerates the OpenAPI markdown and contracts. Gap: no
blocking job fails when committed `packages/contracts/generated/**` differs from a fresh
generation; autofix pushes the difference instead.
`api/tests/unit_tests/dev/test_generate_billing_client.py` ›
`test_committed_client_matches_snapshots`. Gap: check out with
`core.autocrlf=true`, verify LF on all four outputs and inspect
`git check-attr` on the transport. Compare a newline conversion
with an added line. Only the latter currently fails regeneration.
`packages/contracts/service-api-contract.test.ts` ›
“rejects malformed user input form items”.
Gap: send `number` and `text-input` separately and together in one
`user_input_form` item. All four APIs describe mutually exclusive keys.
Only Web's generated Zod validator accepts both and keeps `text-input` in
either order. Test transport and selection separately. The Web client returns
both keys and its selector also keeps only `text-input`.
Gap: rename a generated operation in an isolated checkout. Compare the entire
output against a clean run. Check that the old path disappears and sibling
contracts from other generators remain intact.
Gap: in a copy of `packages/iconify-collections`, replace
`assets/public/tracing/aliyun-icon.svg` with an empty SVG. Both `generate` and
`check:dimensions` succeed. The latter checks navigation icons. The key
`tracing-aliyun-icon` used by `web/app/components/app/tracing/providers.ts`
disappears. With the older source the key survives but its width becomes 106.
`web/scripts/__tests__/gen-doc-paths.spec.ts` ›
“aborts without writing when a docs source is missing”.
Gap: return HTTP 200 with only a `message` from each source in turn.
The generator currently writes a partial union for a missing OpenAPI document
and an invalid type declaration for missing root navigation.

**Gap.** Extend `api/tests/unit_tests/services/knowledge_fs/test_background_engine.py` to
publish both locator types with `runAfter` and `priority` set. Assert that delivery keeps
`payload.attemptId` or both `payload.compilationAttemptId` and `payload.publicationFingerprint`
and omits both routing fields. In `api/services/knowledge_fs/background_contract.py`,
`exclude={"runAfter"}` silently retains `runAfter`. The publisher uses `exclude={"run_after"}`.

### DIFY-EXT-06 — An optional dependency's outage degrades only its own feature

**Rule.** A dependency's failure MUST NOT fail unrelated work. Defer optional imports,
client setup and transitive lookups until an operation needs them. A cache hit can skip
setup only with the full key (DIFY-DATA-15) and required access checks (DIFY-SEC-03).
Record readiness only after the capability is usable. On retry, an existing
parent resource proves nothing about later setup steps. Resume those checks
for the requested destination before publishing a success marker.
Each independent writer must be able to initialize its own storage. Reads and
cleanup must not create missing storage after an interrupted first write.
Distinguish confirmed absence from a failed lookup (DIFY-EXT-03). Absence may
complete a delete while making search unavailable.
If a local binding was created manually, check whether its removal has
any remote obligation before loading the provider. Keep required local
cleanup outside the branch that performs optional remote cleanup.
Report unavailability to the affected caller with a typed error or UI error state and a
retry. Never record an outage as a negative answer or use it to grant access.
When delivery is best effort, report what was confirmed. A zero delivery
count alone cannot prove there were no listeners if the transport can fail.
When a search can skip individual sources, preserve successful hits and
track which sources answered. Define the outcome when none answer. The list
of sources queried cannot establish that the search found no matches.
An error in a required merge or rerank MUST still reach the caller.
When discovery fails, a settings page may still show the saved selection
within its original scope. Its presence does not establish runtime capability.
When an identifier is missing, keep “unconfigured” distinct from “not needed”.
Compare availability for the same resource across lists, details and tools
that turn that field into a recommendation.
Filter fallback candidates for eligibility before taking the first match.
If none qualify, keep any template placeholder distinct from a usable selection.
When a fallback changes the response variant, replace its type and related
fields together. Check both a missing reference and one that no longer resolves.
Once an operation has confirmed success, keep that outcome if a
follow-up lookup of optional metadata fails. Report the lookup failure
separately. Repeating the operation to recover metadata can repeat
an external effect (DIFY-EXT-09).
Catch only failures the optional step can recover from. Cancellation, loss of ownership
and access denial MUST reach the operation's stop path, even during a side effect such
as publishing an attachment. Close the upstream stream before requesting another chunk.

If a successful snapshot may be incomplete, use a bounded fallback for missing keys and
retain valid hits when that fallback fails. Callers MUST NOT turn one service outage into
a retry against the same service for every key. Carry each batch's outcome
through the adapter. A flat map of hits cannot distinguish missing keys in
a successful batch from keys in a failed batch.
When refreshing a summary from paginated details, replace related counts
together only after the last page. An optional refresh may retain the prior
summary for that item. A verified empty result must replace a stale count.
Exercise an offline fallback from the installed package with a cold cache.
Check its required files and distinguish a local result from a coarser estimate.
When an integration is disabled, guard indirect requests too. Keep usable
local entries, skip optional enrichment and reject an explicit operation
that requires the disabled service before contacting it.
Keep discovery and detail reads consistent across fallbacks. A catalog that
lists entries from a bundled locale must also resolve those IDs in that mode,
without crossing from a public to a workspace catalog or vice versa.

**Why.** One slow or failing side service takes down features that do not need it: a user's own
credentials stop working because a metering service is down, or a settings page cannot be opened
because one usage number failed to load.

**Evidence.**

- `b360feb4c19` refactor: introduce storage factory and speed up api startup by importing storage
  client on demand (#9086) — the factory deferred importing each provider until selected.
- `1b3e8e9943f` chore(agent-v2): sync daily changes (#38298)
  kept the confirmed job status when the shell could not retrieve
  the output path after an interrupt. Failure of the interrupt itself
  still produces an error observation.
- `0c443b76666` fix(api): handle invalid app icon references (#41977) changed
  the bootstrap response to an emoji, its background and a null URL when
  the tenant's image lookup failed with `FileNotExistsError`.
- `0a49d3dd527` fix: tiktoken cannot be loaded without internet (#12478) loaded
  local GPT-2 files on failure. The fallback depended on both the tokenizer
  implementation and its vocabulary files.
- `f0f01c69aa1` fix: add missing pipeline_templates (#31528) restored the
  bundled catalog's list entries and keyed details. `dc69f65b4b8` fix: add
  responding error information when obtain pipeline template detail failed (#33628)
  made non-200 detail reads enter the database fallback.
- `2d5186fb28f` fix(offline): guard marketplace I/O paths for ENG-421
  (#36335) kept cached versions, skipped pipeline auto-installation and
  rejected a requested non-empty batch install with the marketplace disabled.
- `949f9306988` fix: keep cleanup tasks resilient to billing API failures (#35600) — deferred
  embedding model resolution so deletion no longer depended on a billing lookup.
  `74af4f23081` perf(api): reduce knowledge retrieval latency (#42673) reused the query cache
  lookup before constructing the model when the dataset supplied its provider and name.
- `3193f958dde` fix(api): keep custom model providers usable during billing outages (#47226) —
  "never persist an outage as a negative entitlement".
- `f495581a050` fix: preserve default model display after plugin removal (#42498)
  read the saved provider and model for the same workspace and model type on
  resolution failure, without advertising any supported model types.
- `3f44b690c26` check high-quality dataset with empty embedding model provider
  (#16181) skipped provider ID parsing on two list routes. Missing providers
  then took the same branch as datasets that need no embedding.
- `cfa215cb620` fix(api): restrict classic app model fallbacks to active models
  (#45951) excluded unconfigured providers and disabled models before selection.
- `afa72280761` fix: a failed index to be marked as created (#25290) stopped
  caching success when full-text index creation failed. `6b1606f4f45` fix: keep
  idempotent when init AnalyticdbVectorBySql (#24239) continued extension setup
  when the database already existed.
- `fd2db631842` feat: KnowledgeFS and New Knowledge (#44165) let the first text
  write initialize TiDB without a preceding vector write. Reads and deletes
  checked for the table before selecting a database that might not exist yet.
- `ea6c15b68ef` fix: fall back to the batch API when the global plugin manifest is empty
  (#41107) — an empty snapshot allowed targeted lookups. A failed fetch stopped dispatch
  before the scheduler could multiply the outage across tenants.
- `a1af0857365` refactor(workspace): optimize /workspaces plan resolution for SaaS and enterprise with resilient fallback
  (#33788) — Cloud fetched plans in bulk, then looked up every missing workspace individually.
- `9ac71329a42` fix(plugin): align plugin list endpoint counts with live endpoint state
  (#37179) staged setup and active counts per plugin before replacing the daemon
  values. A display fallback for an unknown count does not prove absence.
- `4c7b8700623` fix: _multiple_retrieve_thread not fail fast (#40466) isolated
  dataset failures inside a multi-source query and recorded each skipped dataset.
- `290e81258dc` fix: keep Billing usable when storage usage fails (#47187).
- `116cc220190` fix: clarify webhook debug endpoint behavior (#33597)
  stopped returning success for a debug event dispatched to zero listeners.
- `fdaeec7f7d4` fix: trigger subscription delete not working for non-auto-created
  credentials (#30122) restricted remote unsubscribe to automatically created
  subscriptions and made local deletion reachable for manual ones.
- `e11a20ace4a` fix: handle missing optional tracing dependencies (#42724) — a missing optional
  package becomes a typed "provider unavailable" error instead of an import failure.
- `7d45335a32c` fix(chat): close streaming LLM generator when stop response is triggered
  (#36227) — the outer loop closes the generator when a stop signal reaches it.

**Test case.** `api/tests/unit_tests/core/test_provider_manager.py` ›
`test_billing_outage_preserves_custom_credentials_and_disables_hosting`,
`test_get_first_provider_first_model_skips_disabled_model` and
`test_get_first_provider_first_model_returns_none_when_no_active_models`.
Gap: follow an empty selection through `AppService.prepare_creation`. When the
default lookup also yields no instance, the chat template retains `openai/gpt-4o`.
Verify that execution still checks availability.
`api/tests/unit_tests/services/trigger/test_debug_service.py` ›
`test_webhook_dispatch_returns_zero_when_redis_is_unavailable`.
Gap: compare a refused Redis connection and an empty listener pool at
the HTTP boundary. The debug endpoint currently turns either zero into
409 with `No active debug listener`.
`api/tests/unit_tests/services/model_provider/test_service.py` ›
`test_get_default_model_of_model_type_should_preserve_saved_configuration_on_provider_failure`,
`test_get_default_model_of_model_type_should_not_fall_back_to_another_tenant_or_model_type`;
`api/tests/unit_tests/services/test_credit_pool_service.py` ›
`test_billing_outage_does_not_permit_an_unreserved_hosted_call`;
`web/app/components/header/account-setting/__tests__/billing-storage-error.browser.spec.tsx` ›
"keeps the billing deep link usable when storage usage fails and retries".
`api/tests/unit_tests/core/rag/datasource/vdb/test_vector_factory.py` ›
`test_lazy_embeddings_defer_real_load_until_first_embed_call`,
`test_lazy_embeddings_query_cache_hit_skips_model_resolution`.
`api/tests/unit_tests/services/knowledge/datasets/test_application.py` ›
`test_list_applies_visibility_and_reports_model_availability`.
Gap: persist a high-quality dataset with a model and no provider. With an
empty model catalogue both lists return `embedding_available=true` and
`knowledge_base_row` returns `usable=true`, while detail returns false.
Compare a configured but missing model and an economy dataset separately.
Gap: force tiktoken initialization to fail. In the Graphon 0.9.0 installation
from `api/uv.lock`, the tokenizer's `gpt2` directory was absent. Direct token
counting raised `OSError`, while Slim's prompt estimator fell back to text length.
`api/providers/vdb/vdb-matrixone/tests/unit_tests/src/dify_vdb_matrixone/test_matrixone_vector.py` ›
`test_get_client_handles_full_text_index_creation_error`.
`api/providers/vdb/vdb-analyticdb/tests/unit_tests/src/dify_vdb_analyticdb/test_analyticdb_vector_sql.py` ›
`test_initialize_vector_database_handles_existing_database_and_search_config`.
`api/tests/unit_tests/services/knowledge_fs/test_text_store_tidb.py` ›
`test_first_text_write_initializes_database_without_a_vector_write`,
`test_non_creating_operations_check_index_before_selecting_database`,
`test_non_creating_operations_preserve_database_errors`.
`api/tests/unit_tests/controllers/inner_api/knowledge_fs/test_texts.py` ›
`test_http_cleanup_after_interrupted_first_write_does_not_initialize_database`.
Gap: reuse one host with a different namespace or port. The AnalyticDB
initialization key contains only the host. A warm hit skipped setup for both changes.
`api/tests/unit_tests/schedule/test_check_upgradable_plugin_task.py` ›
`test_manifest_failure_skips_dispatch_without_leaking_reservations`,
`test_empty_manifest_snapshot_still_dispatches_fallback_checks`.
`api/tests/unit_tests/services/test_billing_service.py` ›
`test_get_plan_bulk_chunks_requests_and_skips_failed_batches`,
`api/tests/unit_tests/services/workspace/test_gateways.py` ›
`test_plan_gateway_bulk_and_fallback`.
Gap: run both layers over 401 workspaces. With a simulated billing service,
one omission in the middle batch triggered one detail request. An empty
success and a 503 each triggered 200. A 503 on the first detail aborted
the lookup despite 201 valid plans in the other batches.
`api/tests/unit_tests/core/plugin/test_plugin_service.py` ›
`test_list_with_total_falls_back_to_sanitized_daemon_counts_when_reconciliation_fails`.
Gap: after 100 records, fail page two and keep both original counts. Return
an empty second page instead and require the first page's exact totals.
In both cases refresh the next plugin independently.
`api/tests/unit_tests/services/test_web_app_runtime_query_service.py` ›
`test_get_bootstrap_falls_back_when_site_icon_is_unavailable`.
Gap: compare that deleted image with an empty image ID. The latter skips
lookup and leaves `icon_type` set to `image` with no URL.
`api/tests/unit_tests/controllers/web/test_human_input_form.py` ›
`test_get_form_includes_site` uses an emoji. Gap: compare the same site
on bootstrap, the form and the Service API before and after deleting the
upload row. With a stub signer only bootstrap currently drops the URL.
`api/tests/unit_tests/core/workflow/nodes/knowledge_retrieval/test_retrieval.py` ›
`test_retriever_thread_exception_emits_skip_event_when_requested`,
`test_retriever_thread_exception_sets_error_span_and_is_collected`.
Gap: run two sources through `CandidateSearch.search_multiple`. One failure
preserves the other hit and a reranker failure propagates. Two failures and
two successful empty searches return the same candidates and queried IDs.
`api/tests/unit_tests/controllers/console/datasets/rag_pipeline/test_rag_pipeline.py` ›
`test_public_templates_fall_back_to_bundled_english_without_falling_back_for_workspace_templates`,
`test_public_catalog_mode_only_affects_public_templates`.
Gap: follow every listed ID through the same client. With an empty SQLite
catalog, a `ja-JP` request lists seven bundled items. All seven details
return 200 in bundled mode and 404 in database or offline remote mode.
`api/tests/unit_tests/tasks/test_process_tenant_plugin_autoupgrade_check_task.py` ›
`test_marketplace_failure_keeps_cached_results`.
`api/tests/unit_tests/core/plugin/test_plugin_service.py` ›
`test_skips_marketplace_fetch_when_disabled`,
`api/tests/unit_tests/services/plugin/test_plugin_migration.py` ›
`test_raises_when_disabled_and_map_nonempty`.
Gap: mix cached and missing IDs, then convert a pipeline with both installed
and missing plugins. Assert zero marketplace requests across both operations.
`api/tests/e2e_tests/containers/services/test_trigger_subscription_management.py` ›
`test_delete_removes_all_owned_workflow_links_even_when_provider_fails` covers
an API key. Gap: delete a manual subscription with the provider unavailable.
`TriggerSubscriptionService.delete` still loads schemas before deciding
whether to unsubscribe. A failed lookup left the local row intact in SQLite.
`api/tests/unit_tests/core/app/apps/test_base_app_runner.py` ›
`test_handle_invoke_result_stream_closes_generator_when_stopped` covers a text chunk.
`dify-agent/tests/local/dify_agent/layers/shell/test_layer.py` ›
`test_shell_interrupt_succeeds_when_tail_lookup_fails`,
`test_shell_interrupt_logs_unexpected_tail_failure_but_still_succeeds`,
`test_shell_interrupt_returns_provider_request_error_observation_with_job_id_and_no_unexpected_logging`.

**Gap.** Stop during `QueueMessageFileEvent` publication. The image handler in
`api/core/app/apps/base_app_runner.py` can swallow `GenerateTaskStoppedError` and pull
another chunk. Assert immediate close, propagation and no further reads or publications.

### DIFY-EXT-07 — Outbound calls have a deadline, reuse a pooled client and close what they open

**Rule.** Every outbound request MUST have an explicit timeout. Calls and wait loops for one
request share one deadline. For a long-lived subscription, bound connection setup
and provide a shutdown path. When silence is valid, a request's idle read timeout
can cause repeated reconnects. Check the effective options after parsing the URL.
A local cap MUST preserve tighter limits on connection, pool wait, writes and
reads, including an enclosing cap. Restore the previous settings on every exit.
Inspect the timeout on the built request. A partial override can replace
the entire policy. For each phase it omits, preserve the intended bound
or document how the enclosing deadline limits that phase.
Check each timeout against the phase that actually reads it. Stall setup
and readiness independently, with different limits for each phase.
Convert units once at the SDK boundary. Trace a non-round duration
from the documented setting to the transport, including hosted variants.
Convert a caller's absolute deadline once to a capped monotonic budget.
Where supported, bound remote execution as well as local waits. Recompute
both limits before each query. Never round a positive limit to a value
that disables the timeout. A closed socket cannot confirm remote cancellation.
For a blocking operation, budget for the server's wait and delivery of its reply
within the caller's deadline. Derive the read timeout from the effective wait,
including an omitted value that defaults on the server.
Include any output replay in the budget, even if execution has finished.
For a stream with a total deadline, include the wait for the first byte
and silent intervals between chunks. Checks on heartbeat or data arrival
alone cannot interrupt a blocked read.
Before requesting each page, check the time left and bound the read itself.
Distinguish expiry of that budget from a provider timeout and caller
cancellation. A terminal job can still have incomplete output.
When cancellation ends a wait, check before every poll, including after
backoff, and again before accepting the reply. A successful reply can
arrive after the caller has cancelled.
When a job can finish without a run row, each poll that still finds no
run MUST refresh the job's own result and recheck ownership and expiry.
An idempotent start waits on the same job, within the new caller's wait budget.
Reuse one HTTP client per process and request class (DIFY-DATA-14).
The owner of a shared client controls shutdown. A borrower MUST NOT close it
when the borrower is discarded. Close a new client if setup fails before
handoff. Retire a replaced client once its active users have finished.
If a factory returns a context manager, cover failures on entry as well as
construction. Closing its response may leave a client created by the factory open.
Limit the number and lifetime of idle connections in each worker's pool. On each pooled
hop, keep the client's idle reuse window shorter than the known server and proxy idle
timeouts. Verify idle expiry on a connection to the worker that actually serves
that hop. Include disabled reuse when supported. A peer can still close early.
Discard the socket and retry only if replay is safe.
Separate clients whose transport policies differ. Apply TLS verification and connection
limits to each transport that owns a pool, including explicit proxy mounts. Check the
selected transport on each route with values that differ from the library defaults.
Exercise each supported runtime. A transport option accepted in tests can be
silently ignored by the runtime that ships the command.
Treat the sender, body encoder and connection dispatcher as one
compatibility boundary. Verify uploads at the receiving end with
both the default and a configured dispatcher.

Close every response body, stream and fallback connection on success, error, cancellation
and before switching transports. Take responsibility for an open response as soon as
it is returned. Status checks, media type checks and error decoding can all fail before
the first read. An error decoder that requires buffered content needs an explicit,
bounded read or a fallback based on the status.
If preflight reads ahead, closing the returned stream MUST close the
source even before the caller starts iterating or finishes the buffered prefix.
The receiving operation owns that close as soon as preflight succeeds.
It may still reject the negotiated format or observe cancellation before
passing the stream to a consumer.
When iteration ends at a terminal event, release the
response before yielding that event. The caller may never request another item.
Once the outcome is known, a cleanup failure MUST NOT start a new request or
replace the original result or error. Report cleanup failures separately. If closing
is itself required to commit the operation, wait for that step before declaring success.
When callers explicitly request trailing records, keep the stream open for those records.

Count queueing, quota waits and response reads against the shared deadline. If any
parallel check can veto the operation, one unavailable check MUST NOT mask a timely
veto from another. Stop scheduling new checks on failure and discard late verdicts.

**Why.** A client built per call pays the TLS setup each time on admission paths; an unclosed
body or a half-open stream leaks a connection until the pool is empty; a loop without a deadline
keeps a worker busy forever.

**Evidence.**

- `5a792945f5b` fix(agent): bound streams and cancel zombie workflow runs
  (#39186) checked the total budget before connecting, on incoming data
  and around reconnect delays. HTTP requests still receive the separately
  configured stream timeout.
- `61f39edfd35` fix(agent): bound transient command output replay by deadline
  (#46785) timed each remaining page and interrupted only unfinished jobs
  when the budget expired.
- `4d0bc32dd36` fix(dify-agent): align agent and shell execution limits (#40043)
  separated the job's wait limit from the extra time for its HTTP response.
- `eee576355b0` Fix: Support for Elasticsearch Cloud Connector (#23017)
  described the timeout in milliseconds but passed it unchanged to
  the SDK for both cloud and self-managed clients.
- `64fab8ec0d6` fix(agent-sdk): close async SSE responses promptly (#46566) and
  `12152e0e76f` fix(agent-sdk): close synchronous SSE responses promptly (#46838) —
  both clients leave the response context before exposing the final event by default.
  Explicitly closing a live iterator releases the connection without reconnecting.
- `4124e804a0f` fix(transport): add missing verify parameter to httpx.HTTPTransport
  (#17612) passed verification to both proxy mounts. `e937c8c72e5` improve: pooling
  httpx clients for requests to code sandbox and ssrf (#26052) split the clients by
  verification policy but lost the setting on the mounts. `30deef45d92` fix(api):
  pass SSL verify flag to SSRF proxy mounts (#36455) restored it.
- `ae1e180b546` fix(cli): --insecure also skips TLS certificate verification
  (#38531) — Node read the dispatcher's TLS policy. Bun needed its native
  fetch option. Both must verify by default.
- `e9d1e8b88fe` chore(cli): migrate HTTP transport to undici 8 (#46070)
  moved `fetch`, `Headers` and `FormData` together with the dispatcher.
- `2eba98a4654` feat: optimize anthropic connection pool (#1066) — set separate limits on
  total and idle connections for the synchronous provider client.
- `ce1f9d935db` feat: The SSRF request timeout configuration item is added
  (#10292) supplied defaults only when the caller omitted the timeout.
  `27c8deb4ec4` feat: add custom tool timeout config to docker-compose.yaml
  and .env (#6419) exposed a pair that now leaves HTTPX write and pool waits
  unbounded. `2abacd2a2de` export configuration 'CODE_EXECUTION_TIMEOUT' to
  .env (#10688) exposed three phases. The executor sets pool wait to None.
- `96babd3680e` fix(knowledge): bound text-search deadlines and retain backend
  diagnostics (#44497) on `deploy/konwledge` refreshed PyMySQL timeouts and
  sent a positive TiDB execution hint for each search query. These changes
  reached main in #44165.
- `832f42a996a` fix(socketio): omit socket_timeout from RedisManager pub/sub options
  (#39587) retained the connect timeout for a listener that may legitimately stay idle.
- `2eb468f885` fix: add timeout to SMTPClient to prevent worker blocking (#4352) — bounded
  the connection wait and closed the mail session in the exit path. `e5b5a1cc4cc`
  fix(mail): preserve send results when SMTP cleanup fails (#42903) kept a failed
  QUIT from turning mail already accepted by the relay into a retryable failure.
- `688107c3e5a` fix(api): bound suggested question generation latency (#41705)
  scoped a shorter plugin timeout to the model call. The override replaces
  every timeout value, including previously shorter ones.
- `57f358a96b6` perf: use global httpx client instead of per request create new one (#34311) —
  pooled the plugin daemon's regular requests and streams.
- `a87b9280791` feat: remove weaviate client `__del__` method (#33593) moved
  shared client cleanup from individual wrapper destructors to process shutdown.
- `566f12c72bf` fix(api,agent): prevent inner-API keep-alive pool exhaustion and disable SSE
  proxy buffering (#47420) — reduced idle connection counts and lifetimes for worker clients.
- `cd7ed2c1607` fix(api): raise gunicorn keep-alive above client idle reuse window (#44839) —
  exposed the server idle timeout through `GUNICORN_KEEP_ALIVE` in `api/docker/entrypoint.sh`.
- `0ac99ea9f2c` perf(api): reuse one HTTP client per enterprise request class (#46246);
  `9ee668c94b5` perf(api): build the Celery Redis result backend once per worker process (#46274).
- `d79bb35e385` perf(api): parallelize hosted moderation within a shared deadline (#47591) —
  the caller collected outstanding verdicts within the remaining budget and owned cache writes.
  `81357116e2d` fix(agent-sdk): stop polling when the wait deadline expires (#46515).
- `847a8a20747` fix(cli): respect cancellation during device authorization retries (#44315)
  checked both sides of each attempt, including the first poll of a resumed wait.
- `885cea06274` fix(api): refresh pending run jobs during waits (#47661)
  made both a wait and a repeated start observe a saved chatflow reply without a run.
- `56e0907548b` fix: do not block upsert for baidu vdb (#33280)
  moved index building off the upsert path. Initial setup still waits for both
  the table and the index.
- `c523a7d5218` fix: maintenance update (#43898) — WaterCrawl kept lazy status reads
  through the shared client and tested closing an active iterator.
  `29e1831e287` refactor(api): rebuild website crawl as a domain slice (#47798) closes
  the stream after the first result, but checks status and type before entering the
  cleanup block in `api/services/data_source/website_crawl/gateways/watercrawl.py`.
- `7b852e2ac51` fix(api): surface agent app stream startup errors (#38399)
  on `feat/agent-v2` pre-read the first non-ping event and closed on an
  error. The console preflight and prefix replay reached main in #38298.
- `3f7e6cdcb41` fix(tts): propagate and validate actual audio MIME (#41043)
  checked the container across chunks. The publisher can reject valid WAV
  output after inspection when the operation requires incremental MP3.
- `658157e9a1f` chore: improved type annotations in MCP-related codes (#23984)
  documented `ssrf_proxy_sse_connect` as returning a context manager.
  Its exception handler protects construction, before the connection opens.
- `a2d46e0f12f` fix(storage): close archive download response bodies (#42908);
  `5df8a4c89cc` fix(api): close failed SSE connection before MCP fallback (#42761);
  `04241bee90b` fix(agent): close LLM gateway streams on context exit (#43967);
  `db530adfa9d` fix(rag): close downloaded temp file before reopening it in WordExtractor (#39894).

**Test case.** `api/tests/unit_tests/core/helper/test_ssrf_proxy.py` ›
`test_successful_request`,
`test_build_ssrf_client_passes_ssl_verify_to_proxy_mount_transports`.
`cli/src/net/transport.test.ts` ›
`rejects an untrusted TLS certificate unless insecure is enabled`,
`requires --insecure to log in to a self-signed HTTPS server`.
`cli/src/call/request.test.ts` › “switches to multipart when a file field is present”.
Gap: send its form to a local HTTP receiver and check file bytes and order.
With Undici 8.14 both routes work. Substituting Node 24.24's built-in
`fetch` sends `text/plain` with the default dispatcher and fails with
the package's dispatcher. The receiver can still return 200 for lost parts.
`api/tests/unit_tests/core/tools/custom_tool/test_tool.py` ›
`test_do_http_request_builds_arguments_and_handles_invalid_method`,
`api/tests/unit_tests/core/helper/code_executor/test_code_executor.py` ›
`test_execute_code_returns_stdout_on_success`.
Gap: read all four timeout fields at a local transport. Compare the default
request, the tool's pair, a scalar override and the code executor.
`api/tests/unit_tests/core/plugin/impl/test_plugin.py` ›
`test_request_timeout_can_be_scoped_to_current_context`.
Gap: observe the HTTP transport in ordinary and streaming calls. Nest a
30-second cap inside a 3-second cap with a 1-second connection limit.
`api/core/plugin/impl/base.py` restores prior settings after an exception
but sends 30 seconds for every phase inside the nested scope.
`dify-agent/tests/local/shellctl/test_shellctl_client.py` ›
`test_shellctl_client_blocking_calls_use_grace_read_timeout`,
`test_shellctl_client_forced_delete_uses_terminate_grace_timeout`.
Gap: set a small pool limit and verify the effective bound on direct, single-proxy
and per-scheme routes. The explicit mounts in `api/core/helper/ssrf_proxy.py`
still construct separate pools with default limits.
`api/tests/unit_tests/services/enterprise/test_base.py` ›
`test_concurrent_calls_share_one_client`, `test_error_response_does_not_close_shared_client`;
`api/providers/vdb/vdb-weaviate/tests/unit_tests/src/dify_vdb_weaviate/test_weaviate_vector.py` ›
`test_shutdown_client_logs_debug_when_close_fails`.
Gap: give two wrappers the same client. Dropping either wrapper must leave
it open. Check that owner shutdown closes it once. Also exercise failed
readiness and replacement. With three client doubles, only the last
published client received an explicit close.
`dify-agent/tests/local/dify_agent/client/test_client.py` ›
`test_stream_events_enforces_total_timeout_before_connecting`,
`test_async_stream_events_enforces_total_timeout_before_connecting`.
Gap: give the stream a positive one-second budget and a 30-second read
timeout. The synchronous transport still receives 30 seconds. Hold the
first byte or a later chunk and verify expiry in both clients.
`dify-agent/tests/local/dify_agent/runtime/test_command_runner.py` ›
`test_expired_deadline_does_not_start_output_replay`,
`test_output_replay_is_bounded_by_remaining_timeout`,
`test_read_output_timeout_error_propagates_before_deadline`,
`test_caller_cancellation_during_output_replay_still_propagates`.
`api/tests/unit_tests/services/knowledge_fs/test_text_store_tidb.py` ›
`test_search_connection_and_each_sql_share_the_remaining_deadline`,
`test_search_deadline_closes_real_pymysql_socket_when_server_never_replies`.
Gap: check the hint near expiry. With 0.25 ms left it requests 1 ms, the
smallest positive value. Keep the tighter local limit and reject late results.
`api/tests/unit_tests/services/run_job/test_service.py` ›
`test_wait_observes_a_chatflow_reply_saved_without_a_run_row` asserts one launch.
`api/providers/vdb/vdb-baidu/tests/unit_tests/src/dify_vdb_baidu/test_baidu_vector.py` ›
`test_create_table_raises_timeout_if_table_never_becomes_normal`.
Gap: hold the index pending after the table is ready. With the fake SDK,
`rebuild_index_timeout_in_seconds=2` bounds table creation, but index
readiness still uses 3,600 seconds.
`api/providers/vdb/vdb-elasticsearch/tests/unit_tests/src/dify_vdb_elasticsearch/test_elasticsearch_vector.py` ›
`test_init_client_cloud_configuration`, `test_init_client_regular_https_and_http_fallback`.
Gap: pass `ELASTICSEARCH_REQUEST_TIMEOUT=1500` through the factory.
The current urllib3 transport receives 1,500 seconds instead of the
documented 1.5 seconds on both paths.
`cli/src/auth/device-flow.test.ts` ›
"does not retry device polling after cancellation during backoff",
"does not poll a resumed authorization when already cancelled",
"does not accept approval if cancellation happened while polling".
`api/tests/unit_tests/services/test_hosted_moderation_service.py` ›
`test_parallel_outage_does_not_hide_inflight_results_or_submit_more_batches`;
`api/tests/unit_tests/services/test_hosted_moderation_adapters.py` ›
`test_queue_redis_retry_and_http_use_one_deadline`;
`api/tests/unit_tests/libs/test_archive_storage.py` ›
`test_get_object_stream_closes_body_when_cancelled`,
`test_download_closes_body_after_incomplete_read`.
`api/tests/unit_tests/core/mcp/test_utils.py` ›
`test_sse_connect_error_cleanup` raises while constructing the manager.
Gap: with an in-memory transport, fail inside `__enter__` and also exit
normally. The helper's internally created client stays open in both cases.
The current SSE and streamable HTTP callers pass a client they own.
`api/tests/unit_tests/controllers/console/agent/test_roster.py` ›
`test_agent_chat_stream_preflight_raises_first_error_event`,
`test_agent_chat_stream_preflight_preserves_first_normal_event`.
Gap: retain the original generator while closing the Flask response.
With a ping and a message
buffered, closing after zero, one or two reads skips source cleanup.
After the third read, delegation to the source has begun and close reaches it.
`api/tests/unit_tests/core/base/tts/test_audio_mime.py` ›
`test_inspected_stream_closes_source_once_even_before_consumption`.
`api/tests/unit_tests/core/base/tts/test_app_generator_tts_publisher.py` ›
`test_runtime_rejects_a_non_mp3_incremental_response_before_emitting_audio`.
Gap: retain a close-counting source through the publisher. Exhaustion and
a later chunk type conflict close it once. Rejecting WAV after inspection
or cancelling during either of the first two reads currently skips close.
`api/tests/unit_tests/libs/test_smtp.py` › `test_smtp_cleanup_preserves_send_result`,
`test_real_smtp_accepted_message_survives_cleanup_disconnect`.
`dify-agent/tests/local/dify_agent/server/test_app.py` ›
`test_default_outbound_http_keepalive_limits_avoid_api_pool_exhaustion`.
`docker/tests/test_compose_environment.py` ›
`test_consolidated_settings_reach_consumers_and_respect_root_precedence` checks
configuration delivery.
Gap: run `api/docker/entrypoint.sh` with a local WSGI response and make two
ordinary HTTP requests on one socket, 1.65 seconds apart. With keep-alive set
to 0, 1 and 5 seconds, the Compose API's `gevent` worker allows reuse only at 5.
The standalone script's default `GeventWebSocketWorker` allows all three with
Gunicorn 26.2.0. This check does not exercise an upgraded WebSocket.
`dify-agent/tests/local/dify_agent/client/test_client.py` ›
`test_stream_events_yields_terminal_event`,
`test_stream_events_does_not_reconnect_when_interrupted_close_fails`,
`test_stream_events_until_terminal_false_surfaces_caller_close_error_after_terminal`.

`api/tests/unit_tests/extensions/test_ext_socketio.py` ›
`test_build_redis_options_omits_socket_timeout`. Gap: pass a pub/sub URL with
`socket_timeout` through the manager to `Redis.from_url`. The resulting pool can
still inherit a read timeout even when the options dictionary omits it.
`api/tests/unit_tests/services/data_source/website_crawl/gateways/test_outbound_proxy.py`
› `test_the_status_stream_is_read_without_a_read_timeout_and_closed_after_the_first_result`.
Gap: return an unread stream with a rejected status, no content or an unexpected media
type. Check the reported error and closure in each case. An already buffered response
cannot establish that the receiver closed the stream.

**Gap.** Exercise a proxy closing an idle socket early and verify the client does not
replay a non-idempotent request with an unknown outcome.

### DIFY-EXT-08 — Decode streamed records independently of network read boundaries

**Rule.** A streaming operation MUST enable incremental reads in the transport.
Preserve the declared item type. A binary stream yields byte buffers on each read.
When the protocol allows a final fragment to contain data, account for
and append those bytes before emitting the result. Compare a single
fragment, a data-bearing final fragment and an empty end marker.
When an adapter accepts a single item, a list or an iterator, check the same item
contract before each delivery. Validation MUST NOT read ahead on a live iterator.
Text readers MUST carry unfinished characters, lines and records across reads. Split only on the
protocol's delimiters and preserve whitespace in the payload. Assemble a fragmented line
once. When converting to JSON Lines, emit one line per selected event. Preserve the
decoded values, including newlines inside strings.
Replay published stream examples through a real consumer. A sequence
of decoded payloads must be labelled as such. In a wire example, keep
the separators between records. Several valid JSON values on consecutive
SSE data lines form a single payload until a blank line ends the event.
For UTF-8 protocols such as SSE, verify decoding at the byte boundary
even when the transport supplies a conflicting charset. A line iterator
may already have decoded or split the payload before the parser sees it.
For mixed text and structured output, keep quote, escape and nesting state across
reads. At end of stream, return ordinary text that only matched part of a control
marker. Check both the ordered records and the surrounding text at every split point.
For equivalent string and text-part representations, vary the representation
on each side of a split. Keep the same parser state and whitespace policy when
a complete marker fits in one part and when it spans several.
Where a step allows one action, enforce the same selection or rejection policy for
each accepted representation before dispatch. Field order MUST NOT resolve conflicting
aliases. Use one protocol decision for dispatch, storage, publication and replay.
A tool name containing words from the terminal marker remains a tool name.
Drain decoded records before reading more or bound the queue between reader and consumer.
Check cancellation and the deadline on reads that yield no record and before delivering
each record, including any already buffered. When collecting the final text, apply events
in protocol order, appending deltas and discarding prior output on replacement.
If batching promises a maximum wait, measure from the oldest unsent
delta and release it even when the source goes quiet. Checking elapsed
time only when another event arrives cannot enforce that bound. Verify
the first delivery time as well as the final text and event order.
Persist each delta once. Updating an observation may carry the full step snapshot.
Do not append that snapshot again or discard independent deltas with equal text. Process
control data even when the text is empty or the record also signals completion.
Flush a completed tool call whether the terminal record starts the call,
continues its arguments or only carries the finish reason.
Track completion at the owning scope. A chatflow's `message_end` cannot
finish its workflow. Track pending forms by ID and replace repeated hints.
After the last form resolves, wait for the workflow's own terminal event.
When an output combines several streams, check completion for every
required part. Define whether a part may be empty. For speech synthesis,
test missing audio for a nonempty utterance separately from an empty
chunk followed by valid audio.
If required metadata is opt-in, request it upstream and preserve records containing
only that metadata through every adapter (see DIFY-OPS-07 for usage accounting).
If a single-result call receives an iterator, read through the protocol’s terminal
record. Combine all required chunks, including trailing metadata, and propagate
failures up to that point. If the first result is terminal, do not request another
record or wait for EOF. Close the iterator even on error (DIFY-EXT-07).
When adapting a blocking reply to a single event, preserve the caller's
requested return type and the reply's structured fields. If the adapter
implements stop sequences locally, match literal sequences and deliver the
shortened text in both modes. Check the actual message handed to the caller.

**Why.** The same answer can lose indentation or break midway through a character when a proxy
repackages the bytes. Repeatedly scanning an unfinished line makes long answers progressively
slower. Reading ahead without a bound can buffer an entire response for a slow consumer.

**Evidence.**

- `87e2048f1b1` nitpick: fix small typos in template.en.mdx (#13156)
  corrected two malformed JSON fragments. `45874c699d9` Nitpick/fix
  typos in document (#13413) fixed the other 18 across the same
  sample reply in three languages. The six message lines still had
  no blank lines between them. #40929 removed the embedded templates.
- `b2ee738bb13` Ignore SSE comments to support openrouter streaming (#2432) — comment lines
  were reaching the JSON decoder.
- `589099a0051` fix: possible unsent function call in the last chunk of streaming response
  in OpenAI provider (#2422) — a function call beginning in the final record had been
  buffered for a next record that never arrived.
  `06652685785` Add Fireworks AI as new model provider (#8428) handled
  that case. Its decoder still skipped completion after appending the
  final argument fragment to a pending call.
- `55f95dbc368` feat(agent): init agent server (#36087) parsed fragmented
  thinking tags in strings but bypassed that parser for text parts in lists.
  `1b3e8e9943f` chore(agent-v2): sync daily changes (#38298) fed text parts
  through the incremental parser too. It also buffered Agent App output.
  The configured window is checked on a later push. A quiet source
  can hold the first delta past the advertised half second.
- `6f82525a72b` fix(agent): flush trailing incomplete action/thought prefixes in ReAct
  stream parser (#43353) preserved an unfinished marker as text. `1450421e435`
  fix(agent): keep braces inside JSON strings from closing the ReAct action payload
  (#45741) distinguished a quoted brace from the end of an object.
- `7d5cc3721c4` fix(agent): tolerate malformed ReAct action payloads (#45201) gave known
  name fields a fixed priority and selected the first item of a decoded list. The raw
  stream can still emit each object separately, leaving the runner with the last one.
- `8429877b024` fix: Agent is configured for ReAct inference mode, an error is reported
  when viewing the agent log (#12920) suppressed the tool name for final answers.
  The log check matches two substrings while dispatch compares the entire name.
- `34cba83ac4d` fix: bug that overwrote the llm model thought process when final_answ… (#17074)
  preserved earlier text by appending the final answer. In `api/core/agent/cot_agent_runner.py`
  the saves before and after tool execution also supply the same step text twice.
- `a45ac6ab981` fix: ark token usage is none (#8351) — the provider adapter had to
  request usage explicitly and stop both layers from skipping records with no choices.
- `4637ddaa7fe` feat: add o1-series models support in Agent App (ReACT only)
  (#8350) built a text-only message after applying local stops.
  `46e95e83091` fix: OpenAI o1 Bad Request Error (#12839) later wrapped the
  original message, leaving the shortened text unused.
- `71d5c35e8f4` fix(agent): preserve Unicode separators in SSE streams (#39008) — only CR, LF
  and CRLF split lines. `75b2eac4b9b` fix(agent-sdk): decode SSE lines incrementally (#47513)
  stopped rescanning the whole prefix on every read.
- `344821ed357` enforce utf-8 encoding for provider response (#1973)
  requested UTF-8 and overrode missing or Latin-1 response encodings
  in the former OpenAI-compatible adapter.
- `ac4bb5c35f6` Add tongyi tts&tts function optimization (#2177)
  split long text into sentences. The original streaming loop returned
  the first byte result without submitting the remaining sentences.
- `c75558e986e` fix(nodejs-client): preserve SSE field value whitespace (#44083) — removed only
  the optional space after the field separator.
- `ec3a4826a7f` fix(cli): emit one JSON line per SSE event (#47482) — line breaks
  between SSE data fields had split a single JSON object across output records.
- `969572d1537` fix(cli): honor SSE consumer backpressure (#47077) — replaced a background
  reader and unbounded queue with reads driven by iteration.
- `bb406a4bbfb` fix(cli): track pending forms and wait for workflow completion (#47194)
  removed hints for filled and expired forms and kept the run open for a later stop.
- `eff2623b25c` fix(php-sdk): avoid buffering streaming responses (#44271) — forwarded the
  requested mode to the HTTP transport as well as the workflow and audio request bodies.
- `678ad6b7eb2` Fix/file stream azure blob (#6196) — delegating to each Python `bytes`
  value yielded integers. Delegating to the chunk iterator preserved byte buffers.
- `d619fa17673` feat: implement blob chunk handling in plugin manager (#18101)
  emitted the allocated buffer on the end flag before appending that fragment.
  `d5e6e38c58f` refactor: unify blob chunk merging logic for plugin tool and agent
  (#24575) appended it first and returned only bytes actually written.
- `7ae417b4b63` fix(tool): validate return type from _invoke method to ensure ToolInv… (#12079)
  checked each tool result after wrapping a single message in a list. The later
  generator adapter removed that check.
- `d7481b539de` fix(nodejs-client): collect workflow text_chunk and apply message_replace in
  toText (#44177) — collected text chunks and discarded earlier output on replacement.
- `5a7dfd15b80` fix: Drain non-stream plugin chunk iterator (#31564) released the stream
  but discarded everything after the first chunk. `a7789f2c912` fix: some Qwen3 models only
  support streaming output. (#32766) accumulated all chunks, kept the last reported usage
  and closed the iterator in `finally`.
  `9547c33067f` feat: add end-user authentication and connections (SNP-911) (#47362)
  closed the plugin stream as soon as the credential check or revocation returned
  its one result. Draining here would make success depend on another read.
- `d9622af455b` fix(agent-sdk): stop yielding buffered SSE events after cancellation (#46733) —
  checked for a stop on heartbeat reads and between events decoded from the same chunk.

**Test case.** `cli/src/call/sse.test.ts` › "handles multi-byte utf-8 split across chunks",
"applies backpressure while the consumer handles a yielded event",
"emits one event per blank-line-terminated record".
Gap: pass the six message lines from the old English chat example to
`parseSSE`. With only a final LF it yields nothing. With one final blank
line it yields one payload that fails JSON decoding. Terminate each
record separately and expect six events and the complete answer, with
the same leading space, under both single and fragmented reads.
`web/features/new-rag/retrieval/services/__tests__/knowledge-query-events.spec.ts`
› "posts the admitted request and parses chunked SSE events". Gap: replay
`evidence` and `done` at every byte boundary using LF, CRLF and CR. Splitting
the second CRLF of the first event between CR and LF currently joins both
payloads into one `done` string. CR alone also loses the two records.
`cli/src/call/render/render.test.ts` › "streams each multi-line SSE event as one JSON line".
`cli/src/call/fold.test.ts` › "folds a chat run and copies the reply hint from message_end".
Gap: repeat with a workflow run ID. Request A, B and an updated A, fill A and
expire B. Expect only B after the fill, then no form hints. End the message,
cut the stream and check for `incomplete`. A subsequent workflow stop must give `failed`.
`api/tests/unit_tests/clients/test_plugin_credential_auth.py` ›
`test_first_result_returns_without_reading_remainder` fails on another read and
checks closure. Retain a reference to the iterator when testing explicit cleanup
so garbage collection cannot hide a missing close.
`api/tests/unit_tests/extensions/storage/test_opendal_storage.py` › `test_load_stream`
checks each chunk. Gap: give Azure two chunks and assert that the first read returns
the first buffer before the adapter requests the second.
`api/tests/unit_tests/core/plugin/utils/test_chunk_merger.py` ›
`test_merge_blob_chunks_single_chunk_file`, `test_merge_blob_chunks_data_integrity`,
`test_merge_blob_chunks_concurrent_files`. For strict reassembly see DIFY-SEC-08.
`api/tests/unit_tests/core/tools/__base/test_tool.py` ›
`test_invoke_supports_list_and_generator_results`. Gap: supply a valid message then
a dictionary through both paths. `Tool.invoke` currently yields the dictionary.
Require rejection before delivery and no second pull while the first item is in use.
`api/tests/unit_tests/core/app/apps/agent_app/test_app_runner.py` ›
`test_agent_message_deltas_are_debounced_to_agent_message` checks the
final batch. Gap: pause after the first delta beyond the configured
window. Observe the queue before releasing the second delta or the
terminal event. Repeat with zero delay and check for duplicates.
`dify-agent/tests/local/dify_agent/adapters/llm/test_model.py` ›
`test_request_stream_splits_embedded_thinking_tags_from_text_content_parts`.
Gap: replay `a<think>\nx\n</think>b` at every split using strings, text parts
and both mixed orders. Compare part kinds and exact content. A complete tag pair
inside one list item currently trims the newlines around `x`, while splitting
inside the tag pair across two list items preserves them.
`api/tests/unit_tests/core/base/tts/test_app_generator_tts_publisher.py` ›
`test_runtime_generates_incremental_mp3_after_the_sentence_threshold`,
`test_runtime_generates_the_final_buffer`.
Gap: give the publisher `First. Second. tail` and vary the two replies
independently. With a mock provider it reports `finish` even if either
or both replies contain no audio.
`api/tests/unit_tests/core/plugin/impl/test_base.py` ›
`test_stream_request_handles_data_lines_and_dict_payload`.
Gap: feed UTF-8 bytes in one read and byte by byte through HTTPX.
In both cases a synthetic SSE response labelled Latin-1 corrupted `中`.
With no charset, literal U+2028 and U+2029 inside JSON strings split
the record. JSON-escaped U+2028 round-tripped.
`api/tests/unit_tests/core/agent/output_parser/test_cot_output_parser.py` ›
`test_trailing_incomplete_prefix_is_flushed_char_by_char`,
`test_escaped_quote_around_brace_in_action_input` and
`test_code_block_action_list_uses_first_action`.
Gap: send the same two actions as a bare array and in a fenced JSON block. Reverse
the order of conflicting `input` and `action_input` fields in a separate case. Check
the chosen action and arguments at the runner, including one-character reads.
`api/tests/unit_tests/core/agent/test_cot_agent_runner.py` ›
`test_format_with_final`, `test_run_with_action_and_tool_invocation`.
Gap: compare `lookup`, `final_answer_lookup` and `Final Answer`. Both tools
reach invocation. The second loses its name on the first save, skips a thought
event and formats its observation as a final answer.
Gap: run `test_run_increase_usage_aggregation` with real thought storage. With a
single `alpha` before the tool call, the stream contains it once but the saved row
reads `alphaalpha`. Separately preserve both a step and an answer that each say `beta`.
`sdks/php-client/tests/streaming_test.php` checks the transport option and both request bodies.
`sdks/nodejs-client/src/http/sse.test.ts` › "toText preserves multi-line indentation",
"toText replaces streamed text on message_replace".
`api/tests/unit_tests/core/agent/test_fc_agent_runner.py` ›
`test_run_replays_tool_calls_without_visible_text`.
`dify-agent/tests/local/dify_agent/client/test_client.py` ›
`test_sse_line_decoder_is_independent_of_chunk_boundaries`,
`test_sync_sse_parser_preserves_unicode_line_separators`,
`test_stream_events_observes_caller_stop_on_heartbeat`,
`test_stream_events_checks_stop_between_buffered_events`.
Gap: “aborts when signal fires” supplies one event per read. In `cli/src/call/sse.ts`,
`parseSSE` drains the entire decoded queue before checking the signal again. Cancelling after
the first event still delivers the second if both arrived in one read. Test the same bytes
in one read and two reads. In both cases only the first event should reach the consumer.
Gap: check the provider request option, then return two text chunks followed by usage
without choices or by an error. Assert the complete text and usage or the error, and
one close in either case when collecting a single result.
`api/tests/unit_tests/core/plugin/impl/test_model_runtime.py` ›
`test_invoke_llm_resolves_plugin_fields`, `test_invoke_llm_returns_plugin_stream_directly`.
Gap: return `{}` in one terminal record, split it across two records
with completion on the second, then put completion in a third record.
Assert one complete call and the finish reason at the decoder. The old
Fireworks adapter dropped both only in the second case.
Gap: test an adapter that promises local stops with `left.ENDr` and
each stop separately. Expect `left.` for `END` and `left` for `.`, with
the same usage and any supported tool calls. The current host passes
stop sequences to the plugin and forwards the text it gets back.

### DIFY-EXT-09 — Retry only when the operation and its input are safe to replay

**Rule.** One layer MUST own retries within the original deadline (DIFY-EXT-07). Retry a
transient failure only if the body can be reproduced and the operation is idempotent, the
receiver deduplicates the same request identity, or the protocol confirms that execution never
started. A timeout, lost response or retry delay alone gives no such guarantee.
When several failures share HTTP 429, require an explicit transient
reason before scheduling a retry. Surface a quota refusal, an unknown
reason or an advised wait beyond the remaining budget to the caller.
Keep local response decoding and transformation outside the transport retry
loop. A parsing failure after a successful write cannot justify sending it again.
If omission selects a different mode from an explicit default, preserve
presence through client validation. Bind the selected mode to the request
identity (DIFY-DATA-12). Replay an older job with its saved behaviour,
even when a fresh request would acquire a new default.
For an idempotent delete with an authoritative existence check, verify
absence after an uncertain result. Stop on confirmed absence, retry only
if the same target remains and fail if verification itself fails.
For a retry that changes the payload, identify which part was rejected.
Prefer the provider's structured reason. A general parameter error alone
cannot tell the caller to discard an attachment. Do not interpret a status
or error phrase inside an echoed filename as a transport failure.
Where a protocol allows one text fallback before the first stream chunk,
preserve unrelated content and tool pairs. Never restart the request after
receiving a chunk, even if it carries only usage.
When retries end, distinguish the final attempt's failure from the last HTTP
response seen. Preserve the failure's cause and identify which hop failed
before treating a resource as permanently absent.
Recheck deduplication when changing endpoints or protocols, even if the
client still sends stable IDs. For a multi-request operation, a transient
failure on the first part and the same failure after an accepted part can
require different recovery.
If an earlier write is confirmed, preserve its validated reference even when
a later step fails. Report the failed step and let the caller retry that step
alone. A command that promises a machine-readable reference must also report
failure to write that output.
After an explicit refusal before dispatch, an independently authorized route
may serve that call if the contract permits it (DIFY-OPS-06). Keep the override
local to the invocation. Never switch routes on a reservation timeout or an
error settling work that already ran, even if the error type matches the refusal.
For a resumable stream, reconnect to the existing operation at the last delivered cursor.
Only a delivered event resets a consecutive reconnect budget. Opening a connection or
receiving a heartbeat makes no progress. Never extend the deadline or reconnect after a
terminal event.
When resuming a writable session, authenticate each connection and order joins
within the resource, actor and page. Transfer ownership before closing the old
connection. Late acknowledgements, edits or disconnects from the previous
connection MUST NOT affect its replacement. A newly elected writer may need
to reload authoritative state before saving (DIFY-WEB-11).
Classify terminal results using the protocol's completion reason even when there is no
visible output. A later accounting record with no reason MUST preserve the earlier
decision. An empty result after an explicit refusal or limit is not a transient failure.

**Why.** A server can finish a write before its response is lost. A second attempt may launch
another run or charge for another resource. Nested retry loops multiply both effects.

**Evidence.**

- `ba3eb121cc4` fix(agent): fix BYOA task files and test results (#47818)
  enabled file results only for new Overview tests with omitted `outputs`.
  An explicit text declaration and a legacy job kept their original behaviour.
- `a2b34dea723` feat(agent): add on-demand read_media multimodal tool
  (#46499) limited fallback to marked media before the first chunk.
  A temperature validation error can still remove the image, and an
  echoed filename containing “HTTP 503” can prevent an image fallback.
- `bec38906898` fix(dify-agent): enforce short-lived Agent Stub authorization
  (#40884) returned the uploaded file's reference on link failure and accepted
  it in a separate command that requests only the link.
- `fae098c6c0a` fix(retention): harden V2 archive deletion recovery (#41358)
  rechecked the archive marker after both acknowledged and transiently failed
  deletes. A failed check could not confirm removal.
- `fdb53fdeb1c` fix: Set ApiTool’s do_http_request to do not retry. (#26721) — disabled
  automatic transport retries for arbitrary custom tool requests.
- `f8aaa57f31b` feat: add retry mechanism for zhipuai (#5926) wrapped
  both sending and parsing. Replaying the old method with a failing parser
  sent the same POST three times. The bundled SDK was removed in #9270.
- `aaabad76238` fix(knowledge-fs): skip permanently unresolvable remote images
  (#44460) on `deploy/konwledge` preserved the last request exception. The
  distinction between a permanent host lookup failure and a proxy error
  reached main in #44165.
- `017d7538aee` fix(billing_service): change retry condition to handle specific reque…
  (#12091) corrected an inverted transport exception filter. A transport error
  still cannot establish whether a write took effect.
- `9848d311e64` fix(api): fall back to custom models when hosted credits are
  insufficient (#46958) caught a definitive refusal only during reservation.
  The same model could run with workspace credentials without changing the
  saved choice or rerunning inference after a failed settlement.
- `0cd3824608d` fix(nodejs-client): avoid retrying write requests after transport failures
  (#43079) — checking that a body could be sent twice still let POST and PATCH repeat.
- `0be453d27b2` fix(trace): send Langfuse traces over OpenTelemetry (#45606)
  replaced an ingestion protocol with deduplication. After an accepted
  part, the exporter now stops whole-trace retries even on HTTP 503.
- `a550230cfa2` fix(dify-agent): upgrade E2B to 2.55.1 with safe replay and full snapshots
  (#43930) — removed the adapter's second retry loop. The SDK can replay an idempotent
  connection operation while a create interrupted by a gateway error fails once.
- `a9f08809f9b` fix(dify-agent): map Anthropic and Gemini finish reasons (#47897) —
  preserved the reason across blank usage chunks. Empty limit and refusal responses
  stop the agent after one gateway request.
- `05c73860131` fix(dify-agent): end SSE streams on terminal events (#40042) — a disconnect
  after the terminal event no longer reopened the stream. `9469247b88f` fix(dify-agent):
  reset the SSE reconnect budget once a stream resumes (#46110) bounded consecutive stalls
  while allowing later interruptions after progress.
- `07eb4903b8f` feat: 429 rate-limit handling on the unified ErrorBody contract
  (openapi + difyctl) (#37313) distinguished `too_many_requests` from
  `rate_limit_error` before checking retry eligibility. The current CLI
  reports either refusal without the old automatic retry.
- `c4c5034d08b` fix(workflow): replace stale collaboration sessions on reconnect (#47177)
  checked the page sequence under the room lock. Shared membership rejected
  the old socket even while another worker still considered it connected.

**Test case.** `sdks/nodejs-client/src/http/client.test.ts` ›
"does not retry %s after a network failure", "does not retry %s with a readable body".
`api/tests/unit_tests/controllers/openapi/test_app_run.py` ›
`test_translate_maps_app_concurrency_to_too_many_requests`,
`test_translate_maps_workflow_quota_to_rate_limit_error`.
`cli/src/plugins/http/index.test.ts` › “maps 401 to auth_expired and 429 to rate_limited”.
Gap: pass both reasons and a future code with `Retry-After` through the
client. Check the preserved server code and exact request count for each.
`api/tests/unit_tests/services/external_agents/test_control_plane_applications.py` ›
`test_overview_omitted_outputs_freezes_its_file_mode_separately_from_explicit_text`,
`api/tests/unit_tests/repositories/external_agents/test_runtime_repository.py` ›
`test_legacy_overview_intent_is_replayed_without_upgrading_its_file_results`.
Gap: send the same input directly and after `zExternalTestPayload.parse`.
The generated client preserves omission on the first path. Parsing first
inserts a text declaration and causes a conflict with the same key.
`api/tests/unit_tests/core/helper/test_ssrf_proxy.py` ›
`test_retry_exhaustion_preserves_the_last_request_error` and `test_retry_exhaustion_keeps_the_last_status`.
`api/tests/unit_tests/core/plugin/impl/test_base.py` ›
`test_request_with_plugin_daemon_response_applies_transformer`.
Gap: count requests with a 400, an invalid success body, a failing
transformer and an invalid event after a delivered one. The current
plugin client sends one POST in each case with an in-memory transport.
`api/tests/unit_tests/services/retention/workflow_run/test_bundle_archive_maintenance.py` ›
`test_delete_marker_accepts_retryable_delete_error_when_head_confirms_absent`,
`test_delete_marker_retries_when_marker_remains_then_succeeds`,
`test_delete_marker_fails_closed_when_head_fails`.
`api/tests/unit_tests/libs/test_archive_storage.py` ›
`test_object_exists_raises_when_existence_is_unknown`.
`dify-agent/tests/local/dify_agent/adapters/llm/test_model.py` ›
`test_media_retry_is_local_to_marked_content_before_first_chunk`,
`test_media_rejections_with_error_words_in_filenames_retry_as_text`.
Gap: return the same format rejection with filenames `503.png` and
`HTTP 503.png`. Compare the attempt count and saved prompt with a real
upstream 503, an unrelated parameter error and an error after the first
chunk. Only the two format rejections should replace marked content.
`api/tests/unit_tests/services/knowledge_fs/test_remote_images.py` ›
`test_load_remote_image_does_not_treat_proxy_dns_failures_as_missing_remote_hosts`.
Gap: alternate a permanent target lookup failure and HTTP 503 in both orders.
With the lookup failure last, the exception still carries the earlier 503.
Only that order should produce `REMOTE_IMAGE_HOST_NOT_FOUND`.
`api/providers/trace/trace-langfuse/tests/unit_tests/src/dify_trace_langfuse/test_provider.py` ›
`test_a_failure_of_the_first_part_is_resent`,
`test_a_failure_after_an_accepted_part_is_not_resent`,
`test_span_ids_are_stable_across_redelivery`. The first two assert the
exception class that controls retry.
`dify-agent-runtime/internal/agentcli/file_test.go` ›
`TestRunFileUploadPreservesReferenceWhenPublicURLRequestFails` and
`TestRunFilePublicURLUsesExistingReferenceWithoutUploading`.
Gap: pass the partial output into recovery after removing the local file.
Fail the output writer as well. The CLI currently ignores that write error.
`dify-agent/tests/local/dify_agent/runtime_backend/test_e2b_sdk.py` ›
`test_resource_creates_are_not_replayed_after_bad_gateway`,
`test_sdk_replays_idempotent_lifecycle_after_bad_gateway`,
`test_destroy_exhausts_one_sdk_retry_budget`.
`dify-agent/tests/local/dify_agent/client/test_client.py` ›
`test_stream_events_resets_reconnect_budget_after_each_delivered_event`,
`test_stream_events_still_bounds_consecutive_reconnects_after_progress`,
`test_stream_events_does_not_reconnect_after_terminal_transport_error`.
`api/tests/unit_tests/services/test_workflow_collaboration_service.py` ›
`test_reconnect_supersedes_only_its_previous_sid_across_workers`,
`test_page_resume_is_scoped_to_the_workflow_and_authenticated_account`.
`web/app/components/workflow/collaboration/core/__tests__/collaboration-manager.socket-and-subscriptions.spec.ts`
› "resumes the same page on reconnect and ignores the old join acknowledgement",
"reloads the new leader from the authoritative graph after editor reentry".
`dify-agent/tests/local/dify_agent/adapters/llm/test_model.py` ›
`test_request_stream_ignores_blank_and_trailing_empty_finish_reasons`,
`test_agent_does_not_retry_empty_terminal_finish_reasons`.
`api/tests/unit_tests/core/test_model_manager.py` ›
`test_hosted_credit_denial_uses_custom_only_for_this_invocation`,
`test_hosted_credit_fallback_does_not_catch_other_reservation_errors`,
`test_hosted_credit_fallback_does_not_retry_after_model_invocation`.
`api/tests/unit_tests/services/billing_client/test_transport.py` ›
`test_request_error_is_retried_then_unavailable` checks a GET connection failure.
Gap: simulate a lost reply after accepting a POST. The shared transport sent
both `/quota/reserve` and `/tenant_utms` twice. Only the former carried a
request ID. Verify the receiver's deduplication contract or suppress replay.

### DIFY-EXT-10 — Translate supported older formats at the boundary

**Rule.** A reader that supports several wire formats MUST recognise each supported shape or
version explicitly and convert it to one validated internal representation. Restrict the
conversion to that contract. Reject incompatible state or require explicit migration before
use. Writers emit the format promised for the selected version.
If the protocol lets callers name the catalog they used, distinguish an
omitted fingerprint from an empty or stale one. Reject a mismatch before
dispatch. Omitting an optional compatibility check MUST NOT skip
authorization or request validation.
Before dropping a variant, identify every place it can survive, including
snapshots and replay logs. For each, keep a reader through the retention
period or plan an explicit migration or drain. Test records emitted by the
previous writer, including a mixed page of events.
When storage and detail responses describe the same resource differently,
test each source kind with its own writer's output. A field that identifies
one kind cannot identify an entire generation of the format. Check which
identity reaches the restored control as well as which ID is sent on save.
For ordered versions, use the format's parser. Preserve prerelease qualifiers
when checking minimum versions. Handle provider-specific build labels explicitly.
Agree on the accepted grammar across manifest validation and consumers.
If a reader cannot compare a version, handle that item without disrupting the list.
For negotiated protocols, track the preferred version and the supported set separately
for each role. Raising a client's preferred version MUST NOT silently drop a supported
reply or expand what the server advertises. When keeping an older
SDK argument name for callers, map it to the wire name for that operation only.
Replay existing positional calls with the last optional argument both
omitted and supplied. Preserve the meaning of supported arguments and
reject obsolete shapes that would silently reassign a value to another
field. Exercise the runtime even if the type checker rejects an old call.
For each supported overload, compile a consumer against the public
declarations and run the same call. Compare the encoded request for
equivalent object and positional forms in the same response mode.
Resolve public aliases before selecting an implementation or comparing its defaults.
Check the branch taken with the value actually sent by the client.
Correcting a published error code changes the wire contract even when
the status and message stay the same. Check the operation's error map
with both spellings across the supported versions (DIFY-EXT-03).
When adding structured output alongside legacy text, preserve the promised text.
Exercise the old and new consumers with every producer version reachable
during rollout or rollback. If a mixed pair cannot work, prevent that
combination from being deployed.
In a combined view, suppress a second representation only when equivalent. Compare
parsed values without losing scalar types or array order. Keep repeated records
within each channel.
For base64-wrapped JSON, decode the bytes with the producer's character
encoding before parsing. A successful parse can still return corrupted text.
Use the operation's argument contract to decide whether a string is one
literal value or an encoded parameter object. A string that parses as
JSON may still be the caller's entire text argument.
Derive a file's byte size from the bytes stored. Use that size for `Content-Length`
only when delivering the same representation. Keep archive input limits separate
from the size of normalized members and the digest of the rebuilt archive.
Distinguish a batching target from a hard request limit. For a hard
limit, measure the whole encoded body, including framing, and define
what happens when even one item cannot fit.
Where both a field length and a request byte limit apply, expose both
constraints. Passing the field check alone cannot establish that the
request fits. Test the final encoding with equal-length ASCII and
multibyte input.
If a reader accepts a legacy archive layout, specify which readers support
it. Compare extracted content from the original, the legacy export and the
repaired archive. A successful scan with no matching members can hide a
format mismatch.
When file types are shared, separate upload eligibility from each
reader's supported formats. Pass the same minimal document through
each advertised preview and extraction route and check its text.
When an archive declares a reading order, resolve its internal references
before applying the preview limit. File names and archive order can disagree
with the document. Filling the budget exactly at a part boundary does not
establish that the preview is complete.
Readers of the same manifest must agree on line endings and delimiter positions.
A delimiter inside a value is data, including an indented line in a YAML scalar.
Project structured blocks into text in reading order. Distinguish markup
from already decoded text before stripping tags. Once both share a string,
a tag pattern can also remove a literal comparison.
Quote string identifiers and option values that supported YAML loaders infer
as booleans or numbers. Check the parsed value through the consuming model.
Converting a boolean back to a string cannot recover a country code like `NO`.
Use safe YAML loading and validate the root type at each consumer before
iteration. Define what an absent file, an empty document and an explicit
empty collection mean. Iteration alone also accepts a string or a mapping
where the consumer expects a list.
Use the file format's parser to identify logical records. Preserve delimiters and
line endings inside quoted CSV fields. Reject unterminated records before import
and distinguish the physical line of a parse error from an item's index.
Before slicing a row to the headers, check every populated column,
including fields beyond the last header. Ignore unused trailing columns
only after that check. Reject duplicate destinations after normalising
the header names, before converting cells into a mapping.
Read text columns without number or missing-value inference. Preserve leading
zeros through job serialization. Apply the import contract's own empty-field
rules. Bound the scan
and the accepted count separately. Classify a row before charging it against
the accepted count. If skipped rows consume the scan budget,
report incomplete input before publishing a job that promises a complete import.
For partial imports, count every rejected record even after capping the
diagnostics. Keep file-level notices out of the row counts. Report whether
accepted records were saved before indexing failed, so callers can choose
which stage to retry. Recheck access to the job's dataset on each poll
(DIFY-SEC-01).
Apply preview limits only to callers
whose contract permits truncation. Report which fields were shortened. Enforce redaction
independently of that choice (DIFY-SEC-10).
Handle each supported value both on its own and inside containers. A shortened
element marks the entire collection as truncated, even when later elements fit.
Check this flag wherever it also decides whether to store a full copy (DIFY-DATA-02).
For a head-and-tail preview, compare complete input with the combined
byte budget before slicing. Preserve it verbatim when it fits. Otherwise
keep disjoint ranges. An upstream truncation flag describes missing data
even when the received page is short. Keep the source offset independent
of the preview length. State whether markers count toward the limit.
When a byte limit cuts a UTF-8 preview inside the final code point, keep the longest
complete prefix. Require evidence of truncation and a decoding error confined to that
incomplete suffix. Never discard invalid interior bytes or errors in untruncated input.
For a code point limit, decode the source format first. A UTF-16 surrogate pair
represents one code point. Apply the format's malformed-input policy to unpaired units.
Advance a byte-counted field on the original bytes. A format may count
that same field as one token when skipping fallback text.
Filter decoded text by code point. Matching the individual bytes of a UTF-8
sequence in a Unicode character class can delete unrelated printable characters.
For the meaning of stored values after decoding, see DIFY-ARCH-12.

**Why.** An upgrade can strand users on older clients. An indiscriminate fallback can turn
malformed data into an empty history and overwrite the last good state on the next save.

**Evidence.**

- `09a5f8da1da` feat(app_dsl_service): Refines version compatibility logic (#18798) — the
  importer distinguished supported older revisions from newer versions needing confirmation.
- `7678df49b64` fix(openapi): check the catalog only for clients that name one (#46808)
  let clients without a catalog reach normal validation while refusing empty and stale headers.
- `23dcb2dc1b9` fix(vector): use semantic version comparison for version check (#24409)
  stopped comparing `base_version` strings, which lose prerelease information.
- `e78f1cdc6a4` refactor: improve plugin version validation to support full
  semantic versioning (#25161) validates with `packaging.version.Version`
  and preserves the original spelling for a different parser in the web app.
  `9843fec3931` fix: elasticsearch_vector version (#28028) accepted `-SNAPSHOT`
  by discarding every suffix starting with a hyphen.
- `c2606f9062f` fix: correct behaviour of code fix (#24152) selected the Python
  template using the editor's `python` spelling and read the generated `code`
  even when the input already contained that template.
- `905f6b77829` fix(api): accept MCP protocol version 2025-11-25 (#44066) — kept the
  previous client preference explicitly in the accepted set while the server still
  negotiated down to it.
- `ba5e7d76fd8` fix: accept legacy plugin daemon list responses (#38265) — normalised both old
  array envelopes only for the plugin list response, leaving other operations' checks intact.
- `9231fdbf4c4` Feat/support parent child chunk (#12092) changed preview
  strings to objects. `db2aa83a7c2` Revert "Feat/parent child retrieval" (#12095)
  rolled back the UI alone, leaving the API on the new shape.
- `ccfb47d2c5f` feat: support ODT document extraction (#39973) added ODT
  to both document extension lists and tested workflow routing. File
  preview uses a separate extractor.
- `141ca8904a3` fix(api): ensure JSON responses are properly serialized in ApiTool (#27097)
  preserved the original JSON text even for arrays and scalars. `b85102c8e85` fix: normalize
  json part before deduplicating (#42196) compared structured results with that text
  independently of object key order or escaping when rendering for the model.
- `62ca01df7c9` fix(dify-agent): avoid duplicating and falsely truncating
  shell outputs between 4 KiB and 8 KiB (#47043) (#48311) preserved complete
  output through the combined limit. The limit covers payload bytes only.
- `d9860b8907f` fix(api): Disable SSE events truncation for service api (#27484) — preserved
  complete event fields for API consumers while retaining bounded previews for the UI.
- `caf1a5fbab6` Fix variable truncator handling for UpdatedVariable (#27197)
  covered size calculation and direct values. `8ff6de91b0a` Fix UpdatedVariable
  truncation crash (#27359) also admitted the type inside arrays.
- `70051950ab2` fix: preserve UTF-8 byte size for text uploads (#40034) measured
  the encoded buffer passed to storage. Character counts understated multibyte uploads.
- `d80a16f715c` feat(knowledge-fs): add Tidy review and agent connections over MCP
  (#45514) capped rewrite text at 20,000 characters. The product adapter
  separately checks the encoded request against a 16,384-byte limit.
- `0be453d27b2` fix(trace): send Langfuse traces over OpenTelemetry (#45606)
  grouped spans by their individual protobuf sizes, without the envelope.
- `5893ebec55f` fix: code node garbled in Javascript (#4615) decoded UTF-8
  in the Node.js runner instead of passing the binary string from `atob` to JSON.
- `09ec107c7af` refactor(api): parse LLM tool parameters through a pydantic
  adapter (#44058) validated the object form while preserving the raw
  string when exactly one parameter is supplied by the model.
- `c9e0118ae9b` fix(api): accept CRLF SKILL.md when importing skill zips
  (#41657) counted and wrote the normalized manifest bytes. `2b369e5c944`
  fix(api): keep literal dashes inside skill frontmatter (#43602) stopped
  splitting the package description at inline `---`.
- `d3bfcd498bc` fix: Refactor web reader to use readabilipy (#19789)
  formatted a list of blocks directly into the article. `09ddcbe01e1`
  fix(api): flatten readabilipy plain_text items in web reader tool (#41954)
  joined the text fields but also stripped angle-bracketed content.
- `3fda2245a4b` improve: extract method for safe loading yaml file and avoid using
  PyYaml's FullLoader (#4031) shared a loader between model definitions and
  position lists. Its dictionary annotation did not describe both consumers.
- `5ec7d856294` fix: issues by pydantic2 upgrade (#5171) quoted `NO` and
  lowercase boolean spellings in built-in tool options.
- `322cd37de10` fix: handle backslash path separators in DOCX ZIP entries
  exported on…(#33129) (#33131) retried workflow extraction with normalised
  member names. The implementation moved to Graphon.
- `e41a5c8006d` fix(evaluation): reject malformed CSV quoting during import
  (#47565) prevented an unfinished quoted field from absorbing later examples.
- `b7b033fac80` feat(evaluation): clarify batch fields and missing-node errors
  (#46538) allowed unused trailing columns from a spreadsheet template.
- `212b22c92bd` fix(skills): preserve PPTX presentation slide order (#43893)
  followed the presentation's slide IDs through its relationship table.
- `ab7c2cf000b` minor fix: Object of type int64 is not JSON serializable
  (#23109) read annotation cells as strings before enqueuing the job.
  `79effdd498a` fix(api): preserve literal NA in annotation CSV imports (#42221)
  disabled automatic missing-value recognition. Text columns alone still lost `NA`.
- `724cd57dbfc` fix: dos in annotation import (#29470) bounded the parser
  at the record limit plus one before filtering rows.
- `e14d04e0df9` fix(knowledge): report CSV import errors and keep valid segments
  (#48193) published counts and the first 100 row errors before terminal status.
  A completed job can include rejections.
- `df0460f8763` fix(binding-files): keep UTF-8 text preview when max_bytes splits a character
  (#41761) — an incomplete trailing character no longer turns a text preview into binary data.
- `aeda37db687` fix(rag): stop the document cleaner from stripping valid characters
  ï, ¿, ¾ (#39215) removed three byte values from a decoded text filter while
  preserving the separate rule for U+FFFE.
- `af8a7a43293` fix: honor RTF Unicode fallback lengths in skill attachments
  (#43789) counted the binary payload in bytes and the control word with
  that payload as one fallback unit.
  `1ba3ef469cd` fix(api): combine UTF-16 surrogate pairs in RTF extraction (#44565)
  combined pairs and replaced unmatched surrogates before truncating the preview.
- `43bcf40f809` refactor: update installed app component to handle missing
  params and improve type safety (#27331) used `upload_file` to identify
  legacy document sources. Flat Notion and website records lacked that
  field. #29912 later separated raw source and expanded detail. #33942
  added the raw file ID to the reader.
- `5b7071e4b0d` Feat/sdk vision support (#1531) removed the second
  positional `query` parameter from Node completion calls. The previous
  three-argument call now sent the query as `user` and selected streaming
  from the nonempty user string.
- `0b8dcaba8fb` Chore: Add type files and unit test ci for Node.js SDK (#2268)
  declared a single chat configuration object. At runtime it became `inputs`,
  losing the top-level `query` and `user`. `41e536109b6` fix: Incorrect
  argument types in createChatMessage (#4861) aligned the declarations with
  the positional implementation. Both forms are supported today.
- `2d3a1b94560` fix(php-sdk): use last_id for conversation pagination (#44659) — kept the
  public argument `$first_id`, sent `last_id` for conversations and retained `first_id`
  for messages.
- `964fa132cbb` Chore: fix typo, no code change (#23331) changed
  `compilance_rate_limit` to `compliance_rate_limit` on a 429 response.
- `cc14bb83e0f` refactor(agent): replace Agenton with native Pydantic AI modules (#43833) —
  the snapshot reader converted retained state to version 2 and rejected invalid legacy slots.
  The success event schema also changed. Reading the snapshot alone does
  not exercise the surrounding event.

**Test case.** `api/tests/unit_tests/core/plugin/impl/test_base.py` ›
`test_request_with_plugin_daemon_response_accepts_legacy_plugin_list_top_level_array`,
`test_request_with_plugin_daemon_response_accepts_legacy_plugin_list_data_array`.
`web/app/components/datasets/documents/detail/settings/__tests__/document-settings.spec.tsx`
› "preserves file identity and name when restoring stored source %j".
Gap: repeat with all three writers in `api/services/knowledge/documents/contracts.py`.
The file appears in the preview picker. A flat `notion_page_id` and a
website `url` each produce no item. The settings save uses the original
document ID independently.
`api/tests/unit_tests/services/knowledge/indexing/adapters/test_estimate.py` ›
`test_estimates_segments_and_limits_previews` and
`web/app/components/datasets/create/step-two/components/__tests__/preview-panel.spec.tsx` ›
"should render text preview chunks".
Gap: render each version's text preview from the other version's payload.
In a historical fixture the newer UI read `item.content.length` on a string
and the older UI passed an object to React as a child.
`api/tests/unit_tests/constants/test___init__.py` ›
`test_document_extensions_include_odt_for_document_etl_modes` and
`api/tests/unit_tests/services/test_file_service.py` ›
`test_get_file_preview_validates_extension_and_caps_text`.
Gap: preview an uploaded ODT with the production extraction adapter.
In a local fixture Graphon's ODT reader recovered the paragraph. In
both ETL modes preview selected the plain text reader and failed
encoding detection. The same paragraph in a text file survived.
`api/tests/unit_tests/services/agent/test_skill_package_service.py` ›
`test_inspection_and_normalization_keep_distinct_size_meanings`,
`test_description_keeps_literal_dashes_inside_frontmatter`.
`api/tests/unit_tests/services/test_skill_management_service.py` ›
`test_import_skill_package_accepts_crlf_skill_md`.
Gap: feed both readers the same ZIP. An indented `---` in a multiline YAML
description cuts the package description short while draft import keeps it.
A closing line of `---junk` is rejected by the package reader but accepted by
draft import.
`api/tests/unit_tests/core/tools/test_tool_engine.py` ›
`test_agent_invoke_parses_json_string_parameters`,
`test_agent_invoke_rejects_non_dict_parameter_string`.
Gap: send `{"query":"hello"}` as text. With one model-supplied string
parameter, even alongside a form field, the tool receives that entire
string as `query`. With two model parameters it receives `hello`.
`api/tests/unit_tests/core/tools/utils/test_web_reader_tool.py` ›
`test_extract_using_readabilipy_flattens_plain_text_items`.
Gap: use the installed parser on a paragraph with `n &lt; 10 and m &gt; 20`
beside a formatted paragraph. Readabilipy 0.3.0 returns the comparison intact
but the adapter currently reduces it to `n  20`.
`api/tests/unit_tests/controllers/console/billing/test_compliance.py` ›
`test_get_compliance_download_translates_rate_limit` and
`web/app/components/header/account-menu/__tests__/compliance.spec.tsx` ›
“shows the message for %s”.
Gap: replay both historical bodies through `validateDefinedErrors`.
Both pass the generic error schema. Only the corrected spelling is a
defined error for the current download operation.
`api/tests/unit_tests/core/plugin/entities/test_plugin_daemon.py` ›
`test_parameter_option_value_casts_to_string` covers an integer input.
Gap: load the option through YAML before validating it. With PyYAML and
`PluginParameterOption`, unquoted `NO` becomes `"False"` and `'NO'` stays `"NO"`.
`api/tests/unit_tests/core/helper/test_position_helper.py` ›
`test_position_helper_with_all_commented` includes two empty list entries.
Gap: a file containing only a comment currently raises `TypeError`.
A single scalar `first` produces five positions, one per character.
Test both alongside an absent file and an explicit `[]`.
`api/tests/unit_tests/services/test_evaluation_service.py` ›
`test_parse_csv_dataset_rejects_unterminated_quote`,
`test_parse_csv_dataset_preserves_quoted_multiline_input`,
`test_parse_xlsx_dataset_allows_an_unused_trailing_column`,
`test_parse_csv_dataset_reports_empty_header_columns`.
Gap: a third value under two headers disappears in CSV. An explicit blank
third header or the equivalent XLSX reports column C. Also try two
node reference headers differing only in spacing around the colon.
Both readers currently let the last value replace the first.
`api/tests/unit_tests/services/test_annotation_import_service.py` ›
`test_preserves_literal_na_and_other_non_nan_text`, `test_skips_blank_nan_and_missing_fields`,
`test_rejects_record_count_over_maximum`.
Gap: serialize a batch containing only digit strings as strict JSON.
Check that `001` survives as text. Mixed columns can hide type inference.
Gap: combine skipped and excess rows. With a two-record limit, three valid
records are rejected. Insert a row with a blank question after the first
record and `AnnotationImportService` currently publishes only the first two.
With just two valid records, the same blank-question row is skipped at
the start but causes a limit error at the end.
`api/tests/unit_tests/services/knowledge/segments/test_application.py` ›
`test_csv_import_reports_rows_saved_before_an_indexing_failure`,
`test_batch_import_status_rechecks_read_access_on_each_poll`.
`api/tests/unit_tests/services/knowledge/segments/test_adapters.py` ›
`test_csv_import_reports_match_persisted_segments`.
Gap: between two valid records, reject 111 rows. Expect both valid records
in storage, 111 failures, 100 row errors and one truncation notice.
`api/providers/vdb/vdb-milvus/tests/unit_tests/src/dify_vdb_milvus/test_milvus_vector.py` ›
`test_check_hybrid_search_support_branches`.
`api/providers/vdb/vdb-elasticsearch/tests/unit_tests/src/dify_vdb_elasticsearch/test_elasticsearch_vector.py` ›
`test_init_get_version_and_check_version`.
Gap: compare multi-digit releases and prereleases at the minimum. With synthetic
server versions the Elasticsearch adapter accepts `8.0.0-rc1` and rejects `8.0.0rc1`.
`api/tests/unit_tests/core/plugin/impl/test_plugin.py` ›
`test_plugin_manifest_invalid_version_format`.
Gap: send `minimum_dify_version` through `PluginDeclaration.Meta`,
the generated `zMeta` and `web/app/components/plugins/plugin-item/index.tsx`.
Both schemas accept `1.0.0rc1` and `1.0.0-rc.1`. With current version
`1.0.0` the card throws on the first spelling and renders the second.
`web/app/components/app/configuration/config/code-generator/__tests__/get-code-generator-res.spec.tsx` ›
"should generate code, normalize code payloads, and apply the confirmed result".
Gap: extend `api/tests/unit_tests/controllers/console/app/test_generator.py` ›
`test_instruction_generate_code_node` with the unchanged Python template.
`python` currently selects modification while `python3` selects generation.
An edited template should still select modification.
`api/tests/unit_tests/core/tools/custom_tool/test_tool.py` ›
`test_invoke_with_non_dict_json_response_creates_text_message_with_serialized_json`.
`api/tests/unit_tests/core/tools/test_tool_engine.py` ›
`test_convert_tool_response_deduplicates_equivalent_json`,
`test_convert_tool_response_preserves_distinct_json`,
`test_convert_tool_response_deduplicates_only_matching_json`.
`api/tests/unit_tests/core/mcp/test_types.py` › `test_protocol_versions`.
`api/tests/unit_tests/controllers/openapi/auth/test_pipelines.py` ›
`test_a_request_built_from_another_catalog_is_refused`.
`api/tests/unit_tests/controllers/openapi/test__catalog.py` ›
`test_a_guarded_route_refuses_a_request_built_from_another_catalog`.
`api/tests/unit_tests/controllers/mcp/test_mcp.py` ›
`test_initialize_echoes_supported_body_version`, `test_initialize_falls_back_for_unsupported_body_version`.
`dify-agent/tests/local/dify_agent/layers/shell/test_layer.py` ›
`test_render_prompt_observation_preserves_non_truncated_output_within_budget`,
`test_render_prompt_observation_truncates_non_truncated_output_over_budget`.
`dify-agent/tests/local/dify_agent/runtime/test_modules.py` ›
`test_legacy_snapshot_conversion_preserves_only_retained_state`,
`test_invalid_legacy_state_is_rejected`.
Gap: replay a version 1 `run_started` and `run_succeeded` together through
`RedisRunStore.get_events` and `iter_events`. A pending `ask_human` call converts
to `interrupted` in the snapshot, but `deferred_tool_call` in the success
event currently fails validation before either event is returned. Ordinary
and null `output` both pass with the same snapshot.
`dify-agent/tests/local/dify_agent/runtime/test_runner.py` ›
`test_legacy_ask_human_pause_accepts_first_new_user_turn` covers the default
tool name used by the API. Gap: try a custom name accepted by the old client
configuration. For `ask_reviewer`, migration leaves an unanswered call marked
complete and the first new turn fails before the model is invoked.
`sdks/php-client/tests/conversation_pagination_test.php` checks both conversation pages and
the adjacent message operation at the transport boundary.
`sdks/nodejs-client/src/client/chat.test.ts` › “creates chat messages in blocking mode”,
“creates chat messages in streaming mode”. Gap: compare both overloads in
each mode at `fetch` with files and a separate `user` field inside `inputs`.
`sdks/nodejs-client/src/client/completion.test.ts` ›
“creates completion messages in blocking mode”. Gap: replay the old
JavaScript call `createCompletionMessage(inputs, query, user)` with a
fake transport. It still dispatches with shifted arguments. An explicit
fourth argument of `false` fails validation as `files` before dispatch.
`api/tests/unit_tests/core/app/apps/common/test_workflow_response_converter.py` ›
`test_truncator_selection_based_on_invoke_from`, `test_service_api_node_finish_event_no_truncation`,
`test_stream_responses_mask_sensitive_segments`.
Gap: reverse a long and a short update in `__updated_variables`. In the Web App
finish event a shortened first update can currently produce `process_data_truncated=false`.
`VariableTruncator._truncate_array` takes the last item's flag. Verify both orders,
the complete Service API response and the stored original (DIFY-DATA-02).
`api/tests/unit_tests/services/test_file_service.py` ›
`test_upload_text_uses_utf8_bytes_and_marks_record_used`.
`web/features/new-rag/tidy/__tests__/review.spec.ts` ›
"accepts what the API accepts: some text, up to its length limit",
`api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_route_behaves_as_recorded`.
Gap: submit `adopt` through the generated client and Console adapter. With
108 bytes of JSON overhead, 6,000 ASCII letters reached a transport double.
The same number of `中` characters produced a 413 before dispatch. Check
the exact byte limit and one byte above it as well.
`api/providers/trace/trace-langfuse/tests/unit_tests/src/dify_trace_langfuse/test_provider.py` ›
`test_large_units_are_split_by_size`. Gap: in the message fixture, two spans
totalling `MAX_REQUEST_BYTES` (3,000,000) produce a 3,000,055-byte body.
One more input byte splits it into two requests. Document the target's scope
and test the encoded size at the boundary and for a single oversized span.
`api/tests/unit_tests/core/helper/code_executor/javascript/test_javascript_transformer.py` ›
`test_get_runner_script`. Gap: run the generated script under Node.js and
compare the returned code points for ASCII, CJK, emoji and combining marks.
Include unescaped UTF-8 input. ASCII-only JSON escapes can hide this error.
`api/tests/unit_tests/controllers/files/test_upload_file_delivery.py` ›
`test_inline_preview_uses_file_metadata`, `test_zero_size_omits_content_length`.
`dify-agent/tests/local/dify_agent/server/test_binding_files.py` ›
`test_real_read_script_handles_utf8_truncation_at_multibyte_boundary`.
`api/tests/unit_tests/core/rag/cleaner/test_clean_processor.py` ›
`test_clean_preserves_valid_extended_characters`.
`api/tests/unit_tests/core/rag/extractor/test_word_extractor.py` ›
`test_parse_docx_reads_real_paragraph_table_order`.
`api/tests/unit_tests/services/test_skill_management_service.py` ›
`test_build_assistant_attachment_context_extracts_docx_text`.
Gap: change only the ZIP member separators in a two-paragraph DOCX.
Graphon recovers both paragraphs. The skill text reader returns empty
text and `WordExtractor` raises `KeyError`. Normalising the member
names restores all three results.
`api/tests/unit_tests/services/test_skill_management_service.py` ›
`test_build_assistant_attachment_context_preserves_pptx_slide_order`,
`test_pptx_extraction_ignores_unreferenced_external_and_missing_slide_parts`.
Gap: give the first slide exactly six characters (`Step 2`) and allow six
characters after the header. With or without a second text slide, the current
preview omits the truncation marker.
`api/tests/unit_tests/services/test_skill_management_service.py` ›
`test_build_assistant_attachment_context_extracts_rtf_text`,
`test_extract_rtf_text_truncation_preserves_supplementary_characters`.

### DIFY-EXT-11 — Preserve input identity through every batch transformation

**Rule.** A batch adapter MUST associate each result with its original key or position before
filtering, caching or combining batches. Keep each batch's temporary results separate from
the full output, including when the final batch is shorter. For a positional contract,
preserve duplicate inputs and missing slots. For a sparse result, carry the corresponding
keys. If one input can yield several results, give each worker a separate
output list and flatten the lists in input order after the workers finish.
For a positional reply, check counts per outbound request before joining
the replies. A short reply and an extra result can cancel out in the total.
Reject a mismatch before caching even the first item from that reply.
For a successful test, derive the response length from the actual request.
Use distinguishable results. For the refusal case, return a full batch
for the short final request and verify what reaches the writer.
Waiting for workers in order cannot reorder appends to a shared list.
Validate one count per input before persisting the batch. When resuming,
retry only pending items but derive the document total from all persisted
items in that version. Keep that total separate from work done by the retry.
Never zip a compacted result list with the original requests. When deduplicating
hits, scope IDs to their source and keep fallback content keys distinct from ID keys.
Specify what a content hash identifies. For equality of indexed text, hash
the text after cleanup on both import and edit. Keep a source checksum
separate if a caller also needs to distinguish the original inputs.
Filter from a stable sequence so removing one item cannot skip its neighbour.
If callers still need the original positions, build a new result. Iterating
over a copy alone does not protect the caller's list.
Before caching normalized embeddings, check the result for finite components
and the required norm. Preserve the missing position on a dropped vector.
Validate returned positions against the exact list sent before attaching source
metadata or restoring omitted fields. A zero-based index must satisfy `0 <= i < count`.
For keyed replies, accept only keys requested in that batch. Compute
missing keys from the distinct keys requested and returned. A repeated
request must never overwrite a successful lookup with a miss. Compare
the same input with cold and warm caches. If a client
constructs partial models after validation fails, validate each item's fields
before acting on it or caching it. Passing the same model instance back to
its validator can leave invalid fields unchecked.
If partial success is supported, one malformed value MUST NOT discard
valid siblings that happen to follow it in the reply.
When a batch issues one lookup per item, match each reply to that lookup's
name and type before caching or combining it. Membership in the overall
request is insufficient. A failed lookup MUST NOT reuse the previous reply.
Choose keys for the operation. Within a provider, distinguish catalog entries
by model name, type and source through rendering. A setting shared by sources
uses type and name so disabling an LLM leaves a namesake embedding model alone.
Share a result only when all inputs that affect it agree and the operation permits
sharing. Grouped writes preserve the target set and propagate errors unless the
contract treats them as success. Skip empty batches.
Count calls at the outbound boundary, including preflight checks. A helper
that accepts a list can still send one request per item. Check each item's
outcome even when the SDK reports a single exception for the batch.
A tolerated missing item must not hide a failed sibling.
Separate batch admission from per-item delivery. When malformed input rejects
the whole request, report the original position before deduplication. Check
batch-wide limits on the admitted identities before side effects (DIFY-DATA-05).
Bound the client's accumulated selection and the adapter's downstream calls
separately. When a poll spans many pages, split independent lookups at the
API limit, then merge by identity. A smaller database batch cannot make an
oversized HTTP request admissible.
For a batch that allows partial success, return one outcome per accepted identity in order.
An existing item or a failed delivery must not prevent processing later items.
Before splitting parallel lists for a write, check that they describe the
same number of items. Assign each storage ID once and pass it through to
the writer. An ID allocated before dispatch is not evidence of insertion.
Return inserted IDs only for writes the adapter can confirm.
When users assign inputs to destinations, validate the entire assignment
before uploading anything. Define whether positions count all inputs or
only eligible ones. For a one-to-one mapping, check the destination type,
existence and uniqueness as well as the count. Stage changes separately
so a bad final destination cannot alter the caller's first one.
If the provider caps results at the number of candidates, bound the request by
the count **after** filtering and deduplication. Handle an omitted limit explicitly.
Apply the caller's output limit again after expanding grouped results.
Keep a durable mapping from each logical ID to its stored object. When an ID scheme
changes, cleanup must find existing objects under both schemes until migration ends.
For hits that refer to a parent, request both the record type and the parent key
in every search projection that must resolve them. A provider may store both fields
and return neither unless asked.
Decode named columns by name. An omitted optional column must not shift
the remaining values or prevent reading an otherwise valid hit.
Use the declared ID in ordering and lookup tables. Renaming a file for portability
or translating a label MUST NOT change the keys read by consumers.
For a catalog that promises distinct entries, check the declared IDs for
collisions within their scope and compare them with the expected set.
Checking filenames and record counts alone can miss a duplicate and a missing ID.
For multimodal indexing, check the selected model's capability. Pair each
file ID with its actual content and media type. A filename may label a hit
but cannot stand in for the image sent for embedding.
Carry the embedding purpose through dispatch and caching. An asymmetric
model may produce different vectors for the same text as a query and as
a document. Neither the text nor a batch size of one identifies its role.
Character limits at the splitter and token limits at the provider are
independent. If shortening is permitted, count the resulting input again.
Do not round the ratio before multiplying or silently embed an empty
string. A nonempty prefix can still contain nearly all the tokens.
Split large inputs before computing bulky intermediate results. Keep each outgoing
request within the provider's limits. When several sources share a result limit, apply
their merge and duplicate rules as you select items. Stop when the limit is reached
or no source can contribute another item.
When fitting conversation history into a model request, budget for the current turn
first. Choose the prompt format once for budgeting and generation. A model
can support function calls while a node explicitly requests a plain prompt.
Drop whole older turns so a tool result stays with its call. Apply any lossy
format conversion to the outgoing copy, leaving history intact for other consumers.
Recount the final messages and requested output together before invocation.
Keep the context window, output ceiling and default request separate.
Do not infer a missing ceiling from the default. Resolve output parameter
aliases consistently when reporting limits and sizing requests. Where
several names constrain the same output, respect the tightest valid bound.
A shared parameter template alone does not establish that two bounds
are aliases. Preserve a distinct minimum when lowering the maximum.
Changing declaration order must not change which bound is adjusted.
If the minimum response and required input cannot both fit, stop with a
clear size error instead of raising the allowance past the context limit.
Preserve the order of parts within a turn across storage and replay. If a user
can refer to the first and second files, retain their positions, including
repeats. A database scan order cannot recover the order of selection.
After filtering unsupported parts, collapse a lone text part to a string only
if it has no provider state to round-trip. Empty text can still carry that state.
Check pairing again in the final prompt. When flattening a turn into text,
match observations by call ID before rendering, then flush the complete
turn before the next user message or the end of history.
For parallel tool calls, distinguish an invocation from the provider's label.
Allocate distinct internal IDs even when the provider repeats a name or ID. Reserve
IDs already used in retained history. A repeated snapshot of the same invocation
MUST update its existing entry. Preserve the provider's original ID with the call
and restore it for the matching result or retry on the wire. A stream position
alone cannot identify a call across responses.
Associate each argument fragment with its call before dropping the stream's
correlation fields. Use the latest call for an unlabelled fragment only when
the protocol guarantees that ordering. Reject a continuation with no target.
Keep arguments and results per invocation before writing history. Deriving
stable IDs on read cannot recover a pair overwritten under a shared tool name.
When evaluating a model response, bind evidence to the selected output of that run
and check that its text reached the final prompt. Missing evidence fails only metrics
that require it. Propagate cancellation, lease loss and exhausted run quotas to the
coordinator so that workers stop taking new work.
Adding a document filter MUST preserve the requested search and its scoring
metric. Match IDs against the exact field the index stores. Check both which
hits qualify and how the eligible hits rank, including on existing indexes.
Verify the result limit on each search path. Routing and filtering
determine eligibility but do not constrain how many hits are returned.
Separate each source's candidate limit from the final result limit.
Verify which setting supplies each one before and after reranking.
For adapters sharing a score filter, apply the same boundary after converting the
provider's metric. Keep a measured zero distinct from missing data. Check scores
below, at and above the cutoff. Document exceptions at the provider's limits.
When changing the conversion, replay saved cutoffs against identical hits.
Preserving their order does not preserve which documents qualify.
Specify whether the threshold is absolute or relative to the returned batch.
For an absolute cutoff, avoid scaling by that batch's extrema. Changing
only `top_n` can otherwise change whether the same top hit passes.
For relative scoring, define empty, single-hit and all-tied results.
When a response format identifies the metric, choose the conversion
before decoding erases that distinction. Convert each measured value once.
Never turn a missing distance into a perfect match.
Use zero to represent a disabled cutoff only if it admits every eligible score
in that adapter's domain. Define the policy for unscored hits separately.
Use the same presence check for filtering, metadata projection and sorting.
Apply a cutoff to the score it describes. An earlier score that can change during
reranking cannot decide final eligibility. Define the fallback when reranking is off.
If the filter moves from the provider to the caller, return the score
needed by that caller. Compare both paths with no other source contributing hits.

**Why.** A single unusable result can shift all later answers by one. Caching those answers
under the wrong keys makes the corruption survive retries. An unbounded bulk request can
fail outright on a large input that previously worked one item at a time.

**Evidence.**

- `51e5f422c46` test: add comprehensive unit tests for VectorService and
  Vector classes (#28834) supplied 1,000 vectors on every call for 2,500
  texts. Three calls satisfied the assertion even though the last batch
  had only 500 texts. The file was outside default discovery (DIFY-TEST-13).
- `bd6175157cb` feat: enhance comfyui workflow (#10085) removed an
  image encoding round trip but uploaded images before parsing the
  workflow or checking the destination IDs. Repeating one ID overwrote
  the first binding. A shallow copy exposed partial updates even when
  a later ID was missing. #13836 removed this built-in adapter.
- `14f3d44c378` refactor: improve handling of leading punctuation removal (#10761)
  broadened cleanup after the paragraph processor computed `doc_hash`.
  `d042cbc62e2` fix: fix remove_leading_symbols remove [ (#34832) preserved
  opening brackets, including a link following removable punctuation.
- `a1cd043fdc1` fix: Incorrect order of embedded documents in CacheEmbedding (#1671) —
  collecting hits before misses reordered mixed batches. The fix stored each by input index.
- `cef49da576b` feat: Add caching mechanism for latest plugin version retrieval
  (#14968) keyed manifests by plugin but removed just one occurrence of
  each returned ID from a list of misses. A second occurrence wrote `None`.
- `8d81c30003c` fix(rag): keep generated QA pairs in source order (#48029)
  grouped each chunk's answers before combining results across chunks.
- `4d502ea44d3` fix: openai embedding list out of bound (#1879) and `18af84e1938` fix:
  array oob in azure openai embeddings (#1905) — both adapters had replaced their full
  output buffer with the last batch, leaving too few slots to assemble the result.
- `4669eb24bef` add embedding input type parameter (#8724) passed the
  role into the adapters. Jina v3 still used the task in the credentials.
  `4c9ef6e8301` fix: update usage for Jina Embeddings v3 (#8771) selected
  `retrieval.query` or `retrieval.passage` from the role at dispatch.
- `0f59d76997f` fix: add context_size and max_chunks to Tongyi embedding to resolve
  issue #7189 (#7227) — 26 texts formed groups of 25 and 1, yet the adapter
  still called the SDK 26 times. The group limit and usage sum were independent.
- `bfd905602fc` feat(api): support wenxin text embedding (#7377)
  shortened each text by the ratio of the token budget to its estimated
  size. The original test used a string of identical digits.
  `4cbeb6815b3` Fix: Wrong cutoff length lead to empty input in openai
  compatible embedding model. (#7133) moved rounding after multiplication
  in three adapters. Replaying the Ollama request restored a nonempty
  prefix but still exceeded the same budget on mixed text.
- `2a909e634b7` feat: support Ernie-lite-pro-128k (#12161) used the
  `max_tokens` template for both `min_output_tokens` and `max_output_tokens`.
  The former adapter could set both from a single `max_tokens` argument.
- `059c089f93a` fix: external data tool batch retrieve bug (#1472) — tools with identical
  configuration could send different variable names. Each variable got its own result.
- `29c70736dca` fix(api): Preserving the content transform logic in fetch_prompt_messages
  (#33666) decided the message shape after filtering. Graphon 0.9.0 also retains
  the part when `opaque_body` is present.
- `f751864ab37` fix(api): return inserted ids from Chroma and Clickzetta add_texts
  (#33065) passed the same IDs to each writer and its caller. Clickzetta's worker
  can still skip a mismatched batch without signalling failure.
- `1c3c40db69a` fix: tablestore TypeError when vector is missing (#22843)
  looked up content, metadata and the optional vector by column name in
  both vector and full-text results.
- `9a51d2da579` feat: add billing subscription plan api (#29829) caught errors
  around the entire batch. A plan missing an expiry suppressed every
  subsequent entry. #30339 isolated validation per plan. `d945bea1293`
  refactor(api): read billing subscription and usage through the generated client
  (#45131) revalidated each plan's dumped fields.
- `303c6ecc1d4` fix: The init_azure_openai() method in the core/hosting_configuration.py file
  doesn't work (#19704) (#19705) — handling a schema inside the exception
  branch skipped successful replies and could read the previous iteration's value.
- `36b221b170c` Fix model_setting_map key mismatch (#23699) looked up the
  model type before its name. `e153c483b66` fix: the model list encountered two children
  with the same key (#27956) aligned catalog deduplication and React keys on all three fields.
- `934f724130e` fix: invitations get suspended when an existing member appears
  (#19584) removed an early exit on an existing member. `120c38bad8d`
  feat(enterprise): reject member invites that would exceed licensed seats
  (#38995) counted new accounts separately from new memberships before inviting anyone.
  `99650364b12` fix(api): validate member invitation email addresses (#43643)
  rejected a malformed address before the invitation service could process a valid sibling.
- `1f29565673b` fix(rag): use doc_id dedup key for any provider, not only dify (#35759)
  retained distinct sources with identical text when providers supplied IDs.
- `90150a6ca9b` Feat/optimize chat prompt (#158) counted a draft including
  the current question before loading history. In the simple chat path
  introduced in #3160, the user message follows the history calculation.
- `d7213b12cc0` fix: extract params by function calling for models supporting
  tool call (#5334) admitted single-call models in the extractor's execution
  branch. The history estimator still tested the multi-call flag twice
  until #32746 added the single-call flag there too.
- `afed3610fc3` fix organize agent's history messages without recalculating tokens (#4324)
  removed an entire turn when it exceeded the remaining budget. `14bb0b02acc`
  Feat/Agent-Image-Processing (#3293) copied the agent's messages before replacing images
  with placeholders on later model calls.
- `cd078a62640` feat:add gpt-3.5-turbo-0125 (#2347) also reduced the
  1106 model's output ceiling from 16,385 to 4,096. Its context window
  stayed at 16,385 and its request default at 512.
- `c0bb2ec8515` feat: If combining text and files, place the text prompt after the
  fi… (#23779) moved the query after the files in replayed user messages.
  It kept the files in the order returned by the query.
- `4f0488abb53` fix: wrong order of history prompts in ReAct agent mode (#5236)
  flushed assistant history before the next user message. Correct turn order
  alone cannot establish that each action has the right observation.
- `fcd2f4eb18a` fix(agent): keep replayed tool call IDs stable (#43796)
  derived IDs from thought, position and tool name. The stored payloads
  still use the name alone.
- `defd5520ea0` fix: invalid new tool call creation logic during response handling
  in OAI-Compat model (#17781) switched from names to IDs for merging fragments.
  An unnamed fragment without an ID still targeted the most recent call.
- `05d88e3af6d` fix(dify-agent): keep parallel tool calls that share a plugin tool ca…
  (#45207) separated parallel calls and retained their original IDs through JSON
  round trips. Reusing an older internal ID also let history compaction erase a
  newer result.
- `288474aa9b7` fix(evaluation): upgrade Ragas and validate Faithfulness evidence
  (#46963) — carried the full output selector and discarded text missing from the prompt.
  `0c9a5be916c` fix(evaluation): validate evidence and enforce execution limits (#47267)
  applied the same missing-context policy to DeepEval and separated run failures from row errors.
- `a371390d6ce` optimize: batch embedding and qdrant write_consistency_factor parameter
  (#21776) — embedded and wrote each slice before computing the next, avoiding a full set
  of intermediate vectors.
- `43254c1ded9` chore: avoid duplicate token counting during dataset indexing
  (#39466) counted each transformed segment once before sharding. Summing
  only the retried workers' counts had dropped completed segments.
- `8e26f026af9` fix(vdb): balance multi-keyword Qdrant results (#44352) — a frequent first
  term could take every slot. Both adapters now take turns, skipping already selected ids.
- `7e611ffbf3e` multi-retrival use dataset's top-k (#8416) selected the dataset
  limit for high-quality retrieval. The economy branch of `DatasetRetrieval`
  kept the request limit while the tool used dataset settings for both.
- `4271602cfca` fix: opensearch metadata filtering returns empty (#20701) mapped
  `metadata.document_id` as a keyword on new indexes. `37c3283450c` fix: opensearch
  vector search falls back to keyword search (#20723) restored vector scoring
  over the filtered documents. A terms clause alone had replaced the vector query.
- `7d230acf401` tencent vectordb compatible with version 1.1.3 and below (#20056)
  decoded legacy string metadata, then overwrote the converted distance with
  the raw score. `b4e152f7752` FEAT: Tencent Vector search supports backward
  compatibility with the previous score calculation approach. (#22820)
  made the two conversions mutually exclusive.
- `2042353526b` fix:score threshold (#24897) made equality count in the
  adapters and index processors it changed, including after distance conversion.
  It did not touch `63e34e52276` feat: support MyScale vector database (#6092),
  which used a strict cosine distance cutoff and omitted the computed score
  from the returned metadata.
  `790a6ec2030` fix: return empty list instead of raising exception for qdrant
  search when score_threshold is 1 (#24032) handled an endpoint separately.
  `54e51be665a` fix: apply score threshold after reranking in hybrid search (#35263)
  kept candidates for fusion before applying the user's threshold.
- `16df9851a22` feat(api): optimize OceanBase vector store performance and configurability
  (#32263) added batch inserts and changed the default L2 conversion from
  `1 - d / sqrt(2)` to `1 / (1 + d)`.
- `660fc3bb347` Resolve 9508 openai compatible rerank (#9511) scaled the
  returned subset by its minimum and maximum. A single 0.9 became zero.
  Returning 0.8 alongside it changed the first score to one.
- `da5c003f978` chore: tablestore full text search support score normalization
  (#23255) made scoring optional. The normalised path still tests the score
  by truthiness before writing it, then sorts by the expected key.
- `f29685f8a12` fix score_threshold is none, return all top K documents (#7581)
  skipped filtering for `None`. `49cee773c53` fixed score threshold is none (#8342)
  supplied zero when filtering was disabled at four call sites.
- `40846c262c8` perf: tidb_on_qdrant_vector delete_by_ids use batch delete (#33846) replaced
  per-document deletes with one set predicate. `fc64427ae10` fix: fix qdrant delete size is
  too large (#35042) split that predicate into bounded batches.
- `c0431ec843d` fix: workflow online users polling for large app lists (#35786)
  admitted up to 1,000 distinct app IDs per POST and read permitted apps
  in Redis pipelines of 50.
- `fd1e40d22e0` Lindorm VDB bugfix (#17357) grouped deletes but retained
  one existence check per ID. The handler logs both missing items and other
  failures from `BulkIndexError` and returns normally.
- `b283b10d3e3` Fix/lindorm vdb optimize (#25748) applied routing
  and document filters to both search paths, but only the vector query
  still specified a result count.
- `216180c7fd3` fix(vdb-weaviate): backward-compatible cleanup + preserve positional alignment
  (#41915) — kept one ID per document and also deleted older objects by `doc_id`
  metadata. A generated UUID fills a missing slot but cannot reconstruct its `doc_id`.
- `cd7fa8027ae` fix(api/core/model_manager.py): Avoid mutation during iteration.
  (#6536) traversed snapshots when removing existing documents and balancing
  entries. `Vector._filter_duplicate_texts` still edits the list it receives.
- `27dae156db3` fix: colon in file mistral.mistral-small-2402-v1:0 (#4673) changed
  the filename while keeping the model ID and ordering key. In `631cbcd7810` [fix]
  rename yaml files to fit windows (#11379), both rerank ordering keys lacked the
  `:0` suffix still present in the IDs, so neither received its declared position.
- `c87f710d583` Fix: update qwen model and model config (#8584) corrected one
  duplicate. All 51 filenames matched the ordering list but the models still
  declared only 50 distinct IDs. `6cd22f3bca2` fix: update qwen2.5-coder-7b model
  name (#8861) restored the missing ID.
- `56af1a0adf7` pref: change ollama embedded api request (#6876) replaced
  one request per text with a single positional reply for all inputs.
- `c9ff0e39616` Add model hunyuan-embedding (#6657) sent a request
  per text but appended all returned vectors to one list. Its direct
  two-text test checked the combined count and total usage.
- `686b51f0d7f` fix(rag): keep embedding vectors aligned when one in a batch is dropped
  (#45569) — matched each vector to its index inside its provider batch before skipping invalid
  vectors and writing the cache.
- `5a8a9015602` fix: float values are not json for nan value close #11827 (#11840)
  skipped NaN document vectors. `463fbe26804` fix: better gard nan value from numpy
  for issue #11827 (#11864) rejected a NaN query vector before caching it.
- `8a6ce288558` fix: multimodal segment attachment indexing (#38080) sent
  attachment updates through `create_multimodal`. The document's text was its filename.
- `596559efc9f` fix(rag): include is_summary and original_chunk_id in default vector
  projection (#34950) restored the two fields needed to map summary hits to segments.
- `3d1ce4c53f0` bug: fixed bedrock rerank bug (#12774) capped a supplied limit at
  the number of outbound sources. The old expression still assumed a numeric limit.
  `fc60b554a1c` Fixes #9159: Modify to make it works to llama.cpp rerank API (#9160)
  recovered missing text from the sent list using the returned index.

**Test case.** `api/tests/unit_tests/core/rag/embedding/test_cached_embedding.py` ›
`test_partial_hit_preserves_input_order`, `test_large_batch_respects_model_chunk_limit`,
`test_nan_vector_does_not_shift_later_provider_batches`, `test_query_nan_is_rejected`.
`test_cache_miss_normalizes_and_persists`, `test_query_cache_miss_normalizes_and_stores`.
Gap: use identical text in both roles, in both orders. A simulated plugin
returned distinct vectors. Each role made one call and reused only its own
result. Check the provider task independently of the plugin request field.
Gap: replay the former image adapter with A, an ineligible input and B.
Map the two images to Y and X and verify both bindings by content.
Repeat with X twice, a missing second node, a short list and malformed
input. Expect zero uploads on refusal and unchanged source settings.
The historical adapter attempted both uploads even for invalid JSON.
Gap: count the provider's outbound calls for a full group and one extra
item. The embedding cache test counts calls to the model adapter.
`api/tests/unit_tests/services/errors/test_plugin.py` ›
`test_fetches_from_marketplace_on_cache_miss` and `test_returns_cached_version`.
Gap: request A, B, A with only A available. With a simulated marketplace
and cache, the first reply reports both missing despite caching A.
Repeating the request returns A's version. A, B alone works in both cases.
`api/tests/unit_tests/core/rag/splitter/test_text_splitter.py` ›
`test_from_encoder_uses_character_lengths`. Gap: for a 384-token
budget compare 192 smileys (`🙂`) followed by 192 zeros with the
reverse order. Both fit one 384-character chunk. The old adapter's
own GPT-2 counter measured 396 tokens for both inputs, then 396 and
372 after the proportional cut. Check the final provider count.
Gap: for A, B, C return just A and C through a simulated plugin stream.
SQLite currently stores C's vector under B. Looking up B again returns
that vector without a call. A zero vector in B's slot instead leaves B
uncached. Also reject an extra fourth result.
Gap: give the former adapter two texts and simulate zero vectors for A,
two for B. Passing the combined result to the SQLite cache in a synthetic
two-item batch stores B's vector under A. Its declared one-item limit
keeps A uncached when the caller splits the requests first.
`api/tests/unit_tests/repositories/knowledge/test_segment_repository.py` ›
`test_token_count_mismatch_rolls_back_segments_and_state` and
`api/tests/unit_tests/services/knowledge/indexing/adapters/test_execution.py` ›
`test_partial_worker_failure_retries_only_incomplete_segments_and_keeps_total`.
Retrying the 17-token segment preserves the total of 30.
Gap: in `api/tests/unit_tests/core/rag/index_processor/processor/test_paragraph_index_processor.py`
› `test_transform_builds_split_documents`, exercise the real cleaner and
hash function together. After a `DatasetDocumentStore` round trip, `first`,
`.first` and `##first` all read as `first` with three distinct hashes.
Compare those with a segment written directly from the cleaned text.
Gap: check cache writes after normalizing synthetic vectors `[x, x]`. For both
documents and queries, `1e-240` currently yields infinities and `1e240` yields
a zero vector. Neither result trips a NaN check.
`api/tests/unit_tests/services/test_billing_service.py` ›
`test_get_plan_bulk_skips_invalid_items_from_http_response`.
Gap: move the invalid item before, between and after two valid plans.
The original loop returned zero, one and two valid plans respectively.
The current loop keeps both in every order.
`api/tests/unit_tests/core/entities/test_provider_configuration.py` ›
`test_system_catalog_requires_a_matching_hosted_deployment_schema`.
Gap: compare a list with its individual lookups. With a synthetic plugin
returning B's schema for A and no schema for B, the list currently includes
B while both named reads are empty. Repeat with a wrong model type and
with a warm schema cache.
`api/tests/unit_tests/core/plugin/impl/test_model_runtime_factory.py` ›
`test_model_provider_factory_get_models_filters_provider_and_model_type`.
Gap: feed a catalog fixture with two declarations of the same model in
place of two distinct variants. The factory currently preserves both rows.
Check the identities before publication.
`api/tests/unit_tests/services/retention/conversation/test_messages_clean_policy.py` ›
`test_malformed_billing_item_does_not_interrupt_other_tenants`.
Gap: include a valid but unrequested key in the simulated response.
`get_plan_bulk_with_cache` currently returns that plan and queues a cache write for it.
`api/tests/unit_tests/core/entities/test_provider_configuration.py` ›
`test_get_provider_models_system_deduplicates_sorts_and_filters_active`.
Gap: include a duplicate and a custom variant of the same LLM alongside
a namesake embedding model. Check the rendered rows and the active subset
after disabling the LLM.
`api/tests/unit_tests/controllers/console/workspace/test_members.py` ›
`test_bulk_invite_rejects_invalid_email_before_inviting`.
`api/tests/unit_tests/services/workspace/test_member_service.py` ›
`test_bulk_invitation_deduplicates_equivalent_normalized_emails`,
`test_bulk_invitation_retains_partial_results_under_workspace_lock`,
`test_link_that_cannot_be_indexed_is_reported_failed_and_not_mailed`.
`api/tests/unit_tests/core/rag/index_processor/processor/test_qa_index_processor.py` ›
`test_transform_preserves_source_order_when_workers_finish_in_reverse` and
`test_transform_keeps_other_chunks_when_one_yields_no_pairs`.
`api/tests/unit_tests/core/rag/datasource/vdb/test_vector_factory.py` ›
`test_vector_init_uses_default_and_custom_attributes` covers the factory. Gap:
return only the requested Weaviate properties in both vector and BM25 searches.
With a current summary node, assert the persisted parent, summary and score.
Omitting either field in a simulated response loses the hit during resolution.
`api/tests/unit_tests/core/rag/rerank/test_rerank_model.py` ›
`test_empty_documents_list` checks only the result. Gap: at the text rerank boundary,
assert zero dispatches for empty and fully filtered input. Both currently reach the
plugin client once with an empty list. Test a provider with a count cap using two
duplicate inputs and a requested limit of five, then repeat with no limit.
`test_score_threshold_filtering_weighted` covers the final filter. Gap: a vector
score of 0.2 combined with a keyword score of 1 at weights 0.25 and 0.75 must
survive a cutoff of 0.8. The vector score alone must fail it.
`api/tests/unit_tests/core/rag/rerank/test_rerank_model.py` ›
`test_score_threshold_filtering`, `test_top_k_selection`. Gap: combine them
through the adapter. Return prefixes of `[0.9, 0.8, 0.1]` at a cutoff of 0.5.
The current runner given absolute scores keeps one, two and two hits. With
the former adapter's scaling it keeps zero, one and two.
Gap: compare `None` and zero in `RetrievalService._filter_documents_by_vector_score_threshold`.
With synthetic scores, only `None` retains a negative score. A hit carrying a
document ID but no score passes both.
`test_rerank_with_mismatched_indices` covers overflow. Gap: after `[a, a, b]` becomes
`[a, b]`, reject `-1` as well as `2`. The former currently selects `b` silently.
`api/providers/vdb/vdb-tencent/tests/unit_tests/src/dify_vdb_tencent/test_tencent_vector.py` ›
`test_create_add_delete_and_search_behaviour`.
Gap: replay both response formats through vector and full-text searches
with a missing score, a null and a measured zero. With a cutoff of 0.5,
a missing score on a synthetic legacy hit becomes 1, while the same
omission on a current-format hit excludes it. Null raises in both.
`api/providers/vdb/vdb-myscale/tests/unit_tests/src/dify_vdb_myscale/test_myscale_vector.py` ›
`test_search_builds_where_clause_for_cosine_threshold` checks strict inequality.
Gap: with synthetic distances 0.25, 0.5 and 0.75 and a cutoff of 0.5,
the semantic path keeps only 0.25. Hybrid retrieval with no text hits
or reranker keeps none. Supplying `1 - distance` as the hit score
restores 0.25 and 0.5 on the hybrid path.
`api/providers/vdb/vdb-oceanbase/tests/unit_tests/src/dify_vdb_oceanbase/test_oceanbase_vector.py` ›
`test_distance_to_score_for_supported_metrics`, `test_search_by_vector_paths`.
Gap: replay synthetic distances 0.30, 0.34 and 0.40 through both conversions.
At a saved cutoff of 0.75 the middle hit changes from included (0.75958)
to excluded (0.74627). Make that change explicit in the upgrade plan.
`api/tests/unit_tests/core/entities/test_provider_configuration.py` ›
`test_get_provider_models_system_deduplicates_sorts_and_filters_active`.
Gap: present two models in reverse order, with distinct filenames and IDs. Verify
the order is read from the IDs even if filenames and labels change.
`api/tests/unit_tests/core/prompt/test_simple_prompt_transform.py` ›
`test_get_last_user_message_with_files_and_context_files`,
`api/tests/unit_tests/core/memory/test_token_buffer_memory.py` ›
`test_message_files_use_persisted_ownership`.
Gap: replay one user turn with two images. Reversing unordered SQLite reads
swapped the images in the prompt. The text remained last in both cases.
`api/tests/unit_tests/core/app/apps/test_base_app_runner.py` ›
`test_recalc_llm_max_tokens_updates_parameters`.
`api/tests/unit_tests/core/plugin/backwards_invocation/test_model.py` ›
`test_model_token_limits_use_schema_maximum_not_default`,
`test_model_token_limits_do_not_invent_unknown_output_capacity`,
`test_model_token_limits_respect_the_tighter_declared_alias`.
Gap: replay the two historical rules with 20 tokens remaining and
requested bounds of 5 and 30. The current resolver names the minimum
as the output parameter and the runner sets both bounds to 20.
Reversing the rules leaves 5 and 30 unchanged. Removing the template
only from the minimum gives 5 and 20.
Gap: with a synthetic 100-token window and 80 input tokens, the plugin
limit resolver recognises `max_tokens`, `max_completion_tokens` and
`max_output_tokens`. The app runner reduces 30 to 20 for the first but
keeps 30 for the other two unless they declare the `max_tokens` template.
Gap: with a deterministic counter, a 100-token window and 30 requested
output tokens, send a 60-token query through `ChatAppRunner`. Adding a
40-token turn leaves the history allowance at 70. The model double
receives 100 input tokens and a minimum of 16 more for output. Even
without history, an 86-token query produces a total of 102.
`api/tests/unit_tests/core/workflow/test_node_runtime.py` ›
`test_chat_parameter_extractor_with_memory`.
Gap: keep `reasoning_mode=prompt`, return empty history and vary only the
model's tool flags. With a 10,000-token window, the fixture's query
and one token per character, Graphon 0.9.0 requests
8,541 history tokens without tools and 7,573 with either tool flag.
Both runs produce the same six messages. Only the estimate switched templates.
`api/tests/unit_tests/core/prompt/test_agent_history_prompt_transform.py` ›
`test_get_prompt` checks counts. Gap: also assert the retained call IDs, results and order.
`api/tests/unit_tests/core/agent/test_base_agent_runner.py` ›
`test_organize_history_reuses_stable_tool_call_ids` checks two call and result IDs.
Gap: pass that SQLite history through `CotAgentRunner._organize_historic_prompt_messages`
with enough budget. The pairs `tool1 → o1` and `tool2 → o2` become one action
`tool1` with observation `o2`, both at end of history and before a new user turn.
`dify-agent/tests/local/dify_agent/adapters/llm/test_model.py` ›
`test_request_stream_updates_reemitted_tool_call_lists_in_place`,
`test_tool_call_id_metadata_survives_model_messages_json_round_trip`,
`test_agent_compaction_preserves_recent_tool_results_across_repeated_plugin_ids`.
`api/tests/unit_tests/core/app/apps/agent_app/test_app_runner.py` ›
`test_tool_activity_persists_parallel_same_name_calls_without_reusing_an_active_index`,
`test_tool_call_part_binds_late_call_id_to_delta_row`.
`api/tests/unit_tests/core/plugin/impl/test_model_runtime.py` ›
`test_invoke_llm_resolves_plugin_fields` combines text chunks.
Gap: open two calls to the same tool and interleave their arguments. With
IDs the blocking adapter reconstructs both. In a synthetic stream that drops
both continuation IDs, Graphon 0.9.0 appends both fragments to the second call.
`api/tests/unit_tests/core/agent/test_fc_agent_runner.py` ›
`test_clear_text_and_image_content`, `test_keeps_knowledge_retrieval_image_message`.
Gap: pass an unsupported image and one text part through prompt filtering.
With no provider state expect plain text. Repeat with `opaque_body` set to
`false` and check the structured part survives through the next request.
Gap: extend `test_run_replays_tool_calls_without_visible_text` through a
SQLite save and reload. Two calls to the same tool with different arguments
and results reach the next model request intact. Both streaming and blocking
replays give distinct stable IDs but repeat the second pair. Different names
preserve both pairs.
`api/tests/unit_tests/core/evaluation/runners/test_llm_evaluation_runner.py` ›
`test_llm_runner_keeps_only_selected_context_seen_in_prompt_roles`.
`api/tests/unit_tests/core/evaluation/frameworks/deepeval/test_deepeval_evaluator.py` ›
`test_missing_text_context_keeps_independent_deepeval_metric`.
`api/tests/unit_tests/services/test_evaluation_service.py` ›
`test_execute_targets_notifies_started_workers_after_fatal_failure`.
`api/tests/unit_tests/repositories/test_file_grant_repository.py` ›
`test_resolve_owned_files_preserves_order_duplicates_and_file_kind`.
`api/providers/vdb/vdb-clickzetta/tests/unit_tests/src/dify_vdb_clickzetta/test_clickzetta_vector.py` ›
`test_add_texts_batches_and_insert_batch_behaviors`.
Gap: exercise the real queue with a recording cursor. For three documents,
two embeddings and a batch size of two, `add_texts` returns three IDs although
only two reach `executemany`. Test excess embeddings as well.
`api/providers/vdb/vdb-tablestore/tests/unit_tests/src/dify_vdb_tablestore/test_tablestore_vector.py` ›
`test_write_row_and_search_helpers`. Gap: permute the columns with and
without a vector and assert content, record ID and vector in both paths.
`api/providers/vdb/vdb-tidb-on-qdrant/tests/unit_tests/src/dify_vdb_tidb_on_qdrant/test_tidb_on_qdrant_vector.py` ›
`test_delete_by_ids_splits_into_batches`, `test_delete_by_ids_with_unexpected_error`.
`api/tests/unit_tests/controllers/console/app/test_workflow.py` ›
`test_workflow_online_users_batches_redis_reads`,
`test_workflow_online_users_rejects_excessive_workflow_ids`.
Gap: give `web/app/components/apps/hooks/use-workflow-online-users.ts`
1,001 distinct IDs across pages. The hook builds one body of 1,001.
The server rejects it before its first lookup.
`api/providers/vdb/vdb-lindorm/tests/unit_tests/src/dify_vdb_lindorm/test_lindorm_vector.py`
› `test_delete_by_ids_paths`.
Gap: count all client calls for 100 IDs. Return a 404 and a 500 for two
submitted IDs. Verify that the caller learns about the failed deletion.
The current test injects both errors for a single request ID and checks
neither the errors nor the final outcome.
`api/providers/vdb/vdb-weaviate/tests/unit_tests/src/dify_vdb_weaviate/test_weaviate_vector.py` ›
`test_missing_doc_id_falls_back_to_fresh_uuid4`, `test_legacy_object_with_matching_doc_id_is_reaped`
check ID positions and the deletion filter with a client double.
`api/tests/unit_tests/core/rag/datasource/vdb/test_vector_factory.py` ›
`test_create_batches_texts_and_skips_empty_input`.
Gap: repeat with 2,500 texts. The factory forwards 500 texts and 1,000
vectors together on the last write when the embedding double always
returns 1,000. Require one vector per text at each write.
`test_create_multimodal_filters_missing_uploads` checks the encoded content,
file ID and type reaching the embedding call after a missing upload is skipped.
`test_filter_duplicate_texts_and_getattr`. Gap: with `a,b,c,d,e` and existing
IDs `a,b,d`, assert all five checks and survivors `c,e` in order.
`api/tests/unit_tests/core/rag/datasource/test_retrieval_service.py` ›
`test_retrieve_deduplicates_cross_modal_hits_by_provider_and_keeps_the_highest_score`.
Gap: for one provider, a hit without an ID is still lost when its text equals
another hit's ID.
`api/providers/vdb/vdb-qdrant/tests/unit_tests/src/dify_vdb_qdrant/test_qdrant_vector.py` ›
`test_qdrant_full_text_search_does_not_starve_later_keywords`,
`test_qdrant_full_text_search_deduplicates_overlapping_keyword_matches`.
`api/providers/vdb/vdb-opensearch/tests/unit_tests/src/dify_vdb_opensearch/test_opensearch_vector.py` ›
`test_search_by_vector_validates_and_builds_documents`, `test_search_by_full_text_and_filters`.
Gap: use two eligible documents and an excluded nearest hit. Move the query
closer to the other eligible document and check for a swap. Repeat on an index
created before the keyword mapping change. The client double checks request shape.
`api/providers/vdb/vdb-lindorm/tests/unit_tests/src/dify_vdb_lindorm/test_lindorm_vector.py` ›
`test_search_by_vector_validation_and_success`, `test_search_by_full_text_success_and_error`.
Gap: vary `top_k` between one and two on the same routed search.
Full-text requests omit `size` and return all three synthetic hits.
`api/tests/unit_tests/core/workflow/nodes/knowledge_retrieval/test_retrieval.py` ›
`test_dataset_retrieval_treats_null_reranking_mode_as_reranking_model`.
Gap: search two datasets with limits 1 and 3, requesting two results.
Without reranking, high-quality retrieval asks for 1 and 3 candidates,
economy asks for 2 each. Check the final count after eligibility filtering.
`api/tests/unit_tests/core/external_data_tool/test_external_data_fetch.py` › `test_fetch_success`
varies both configuration and variable. Gap: vary only the variable, complete the two calls
in reverse order and verify that each variable receives its own result.
Gap: with equivalent synthetic hits at a cutoff of 0.5, Chroma and Qdrant
keep a score of 0.5. Weaviate converts a distance of 0.5 to that score and
drops it. At 1, Chroma keeps a perfect hit. Qdrant returns before dispatch.
`api/providers/vdb/vdb-tablestore/tests/unit_tests/src/dify_vdb_tablestore/test_tablestore_vector.py` ›
`test_write_row_and_search_helpers` checks normalisation of zero in isolation.
Gap: feed a synthetic zero-score hit with a document ID through full-text
search. With normalisation enabled and a cutoff of 0.2, sorting currently
raises `KeyError` instead of returning an empty result.
`api/providers/vdb/vdb-qdrant/tests/unit_tests/src/dify_vdb_qdrant/test_qdrant_vector.py` ›
`test_search_and_helper_methods` checks the empty result. Assert the call count too.

### DIFY-EXT-12 — Resolve portable references in the destination before creating dependants

**Rule.** A transfer format MUST distinguish a bundled resource from a reference to an
existing one. Read bindings from the version being exported. Preserve the chosen reference
policy through staging and confirmation. Check the right to export each dependency and
resolve retained references in the destination. For interdependent resources, plan the
identity mapping before applying it, rewrite only the declared references and preserve
version pins. Roll back or compensate a failed import without deleting anything reused
from the destination.
Act on every version check outcome before processing dependencies. A
rejected version MUST stop the import before staging, writing or caching
resources, whether the input lists dependencies or leaves them implicit.
An import awaiting confirmation may store its pending state separately.
Separate references needed to create a valid object from plugins the
operator may install later. Committing a draft grants no installation
rights. A missing advisory check cannot establish that the draft can run.
If an export omits a required asset, keep an explicit placeholder with
enough metadata to repair it. Remove the source locator. A placeholder
can appear in a manifest but cannot supply runtime data or satisfy a
publication check.
Use package-local IDs for bundled resources. Removing an obsolete source ID
from new exports should leave older packages readable without trusting the ID.
Resolve naming conflicts once for all records representing the imported object.
Define how to report exhausted alternatives and reclaim resources already
staged or committed in an earlier transaction (DIFY-DATA-17).
Include the full suffix in the length check on every generated name,
including the last fallback used after all numbered alternatives.

**Why.** A source identifier can be meaningless in another workspace. Processing in file order
breaks forward or circular references, while indiscriminate rollback can delete resources that
predate the import.

**Evidence.**

- `5172f0bf397` feat: Check and compare the DSL version before import an app
  (#10969) returned early for pending imports but let a failed version check
  reach creation. `a35b28dbef7` refactor: cleanup duplicate code (#36173)
  shared the comparator across App and pipeline imports. Each caller still
  decides when to stop.
- `91144207e0` refactor(DSL imports): using organization/name/version to fetch DSL dependencies.
  (#20757) — resolved marketplace metadata using the published identity and version.
- `0755abe47fe` fix(agent): allow package imports with missing plugins (#42913)
  deferred reporting missing plugins until after the Agent import committed.
- `3dd0ded122` feat(api): keep roster Agent links through app package export and import on request
  (#44550) — distinguished a link to a roster entry from an embedded agent and rejected
  ambiguous bindings.
- `dad74d78465` fix: omit source IDs from ifpkg manifests (#43824) removed
  audit references to the source and tolerated unknown resource metadata.
- `11038c5936e` fix(agent): auto-rename duplicate package imports (#42623)
  used the same available name for the App and Agent after staging files.
- `912c0fa8d1c` fix(agent): add agent app duplicate endpoint (#37571)
  reserved room for each numbered suffix but underestimated the longer
  timestamp fallback.
- `73c30485998` fix(agent): preserve DSL asset placeholders and count draft
  references (#39015) kept omitted files and skills visible for repair,
  excluded them at runtime and blocked publication until replacement.
- `2fc0a67125` feat(api): bundle called workflow tools in app packages (#44592) — allocated
  target ids before rewriting calls between workflows and tracked the apps created by this
  attempt for cleanup. File authority and cleanup also follow DIFY-SEC-14 and DIFY-DATA-17.

**Test case.** `api/tests/unit_tests/services/test_app_package_service.py` ›
`test_unresolvable_roster_reference_fails_the_import`,
`test_published_export_projects_the_exported_versions_bindings`, `test_confirm_keeps_roster_link`.
`api/tests/unit_tests/services/rag_pipeline/dsl/test_importing.py` ›
`test_a_refused_document_fails_with_its_message_and_writes_nothing`.
`api/tests/unit_tests/services/test_app_dsl_service.py` ›
`test_failed_import_does_not_report_creation`.
Gap: try an unparseable App DSL version with and without a valid dependency.
Both failed in a SQLite fixture and the Console gateway retained no App.
Only the explicit dependency set the internal creation flag and triggered
a write to the cache double. A database rollback cannot undo that call.
`api/tests/unit_tests/services/app/test_console_service.py` ›
`test_export_bundles_only_workflows_the_caller_may_export`,
`test_import_recreates_workflows_that_call_each_other`,
`test_import_into_the_same_workspace_reuses_the_existing_tool`,
`test_failed_import_deletes_the_workflows_it_created`.
Gap: retry before the queued cleanup runs and with dispatch unavailable.
The target App row is gone, but its `WorkflowToolProvider` still reserves
`summarize`. Importing the same package as a new app creates `summarize_2`.
`api/tests/unit_tests/services/agent/test_roster_package_reader.py` ›
`test_export_accepts_legacy_agent_and_preserves_caller_transaction`,
`test_manifest_yaml_ignores_unknown_fields`,
`test_manifest_rejects_dangling_resource_references`.
`api/tests/unit_tests/services/agent/test_roster_package_importer.py` ›
`test_import_uses_available_name_for_app_and_agent`,
`test_import_rolls_back_only_the_failed_transaction`,
`test_plugin_dependencies_do_not_block_import`,
`test_dependency_cache_failure_does_not_fail_committed_import`.
Gap: follow the committed import with a dependency check. When the cache
write fails or the entry expires, `check_app_dependencies` returns the same
empty list as a package with no dependencies, without checking installation.
Gap: fill 99 and then all 100 import names. The last available name works.
Exhaustion currently wraps `StopIteration` as a generic import failure.
No App or Agent is added, but the fixture retains four stored objects and
four file records. Check eventual reclamation separately.
`api/tests/unit_tests/controllers/console/agent/test_api_access.py` ›
`test_publish_and_copy_keep_the_source_and_target_publication_histories_separate`.
Gap: copy a 255-character App with the first 98 choices taken, then copy
again. SQLite accepts 255 and 261 characters respectively. Both name
columns declare 255. Check the production dialects as well.
`api/tests/unit_tests/services/agent/test_config_service.py` ›
`test_manifest_preserves_missing_config_assets_and_download_rejects_them`,
`api/tests/unit_tests/services/agent/test_workflow_publish_service.py` ›
`test_publish_validation_rejects_missing_config_assets`.
Gap: compare both states through the generated validators (DIFY-EXT-04).
They accept a nonempty `file_id` on a missing asset and an empty one
on an available asset. The server rejects both combinations.
