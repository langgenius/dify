# Design

## Context

The four console endpoints for knowledge pipeline DSL sit in `controllers/console/datasets/rag_pipeline/rag_pipeline_import.py`. Each handler stacks six or seven decorators, opens a database session, builds `RagPipelineDslService` on it, commits or rolls back by result status, and, for imports, runs the enterprise creator-access sync itself.

`RagPipelineDslService` (`services/rag_pipeline/rag_pipeline_dsl_service.py`, 1,007 lines) does the rest on that caller-owned session: link fetching, YAML parsing, version policy, writes to `pipelines`, `workflows`, `datasets` and `dataset_collection_bindings`, Redis, plugin-runtime calls, the dataset-reference cipher and export shaping. It reads the caller from `flask_login.current_user`, raises bare `ValueError`, and has three catch-all handlers that report any fault as a failed import with the raw exception text.

Two other callers use the class: `rag_pipeline_datasets.py` (create a knowledge base from a DSL) and `RagPipelineService.publish_customized_pipeline_template` (export with secrets).

This change does not overlap API-127, so it runs in parallel: its branch starts from `main` and its pull request targets `main`. The change reuses API-127's shapes: three import contracts per slice, enum members that carry their own traits, frozen `slots` and `kw_only` records, named errors for every expected failure, and a composition-root wiring test.

The agreed inputs are `pipeline-dsl-refactor-plan.md` (problems P1–P18, answers Q1–Q5), `data-structures-review.md` (27 structures) and `behavior-changes.md` (13 changes, four decisions).

## Goals / Non-Goals

Goals:

- Replace `RagPipelineDslService` completely. No wrapper, no forwarding class, no "old service as adapter".
- Thin handlers on unified admission that call one use case each.
- Use cases free of framework, ORM, cache, HTTP and execution-kernel imports, enforced by import contracts.
- Every expected failure is a named error. No catch-all handler.
- Keep the wire schemas, the Redis records, the exported document and all existing messages.

Non-Goals:

- Any change to who may call the endpoints. Overwrite stays authorized at workspace level.
- Unifying direct import and confirmed import. Their differences are kept and named.
- The App and snippet DSL services, including their copies of the dataset-reference cipher.
- The other problems of `rag_pipeline_datasets.py` and `rag_pipeline.py` (decorator stacks, inline RBAC, static methods on a caller session). Only their call sites into this slice change.

## Decisions

### 1. Layout

```text
api/
  domain/rag_pipeline/
    dsl.py                # PipelineDsl, PipelineWorkflowDsl, PipelineIcon, constants,
                          #   document rules, export document builder
    errors.py             # PipelineDslError and the three document errors
  services/rag_pipeline/dsl/
    contracts.py          # commands, results, port records, ports
    errors.py             # PipelineDslOperationError and the five operation errors
    importing.py          # PipelineDslImportService
    exporting.py          # PipelineDslExportService
  services/rag_pipeline/dataset_from_dsl.py  # PipelineDatasetFromDslService and the port it needs
  services/rag_pipeline/dsl/adapters.py   # kernel-facing adapters (not covered by the application contract)
  services/entities/dsl_import_status.py  # ImportMode, ImportStatus (moved, import-free)
  services/dsl_dataset_reference.py           # per-workspace dataset-reference cipher, shared with the app DSL
  repositories/knowledge/
    rag_pipeline_repository.py    # + SQLAlchemyPipelineDslRepository
    pipeline_dsl_import_store.py  # Redis: pending imports and remembered dependencies
  fields/rag_pipeline_fields.py   # RagPipelineImportResponse (moved, same name)
  extensions/application_services/rag_pipeline.py  # wiring
```

`services/rag_pipeline/dsl/` holds the slice. The application contract names `contracts`, `errors`, `importing` and `exporting` one by one; `dsl/adapters.py` is left out because it must import the execution kernel. `services/rag_pipeline/rag_pipeline_dsl_service.py` and its test are deleted.

### 2. Domain rules are pure

`domain/rag_pipeline/dsl.py` owns everything that can be decided from values alone:

- `PipelineDsl.parse(mapping)` validates the envelope: top level is a mapping, a missing version becomes `CURRENT_PIPELINE_DSL_VERSION`, the version is text, pipeline data is present and is a mapping. It keeps name and description as `str | None`, where absent means "keep the existing value" on overwrite and the empty string on create.
- `PipelineDsl.require_workflow()` validates the workflow part separately and returns `PipelineWorkflowDsl`. The split is deliberate: a version-mismatch import is held as pending without validating the workflow, as today.
- `PipelineWorkflowDsl` keeps the graph and the three variable lists as opaque JSON mappings, because they are stored verbatim. It validates only that the graph is a mapping and that `nodes` is a list of mappings with mapping `data`. `without_viewport()` and `with_dataset_references(restore)` return new values. `knowledge_index_nodes()` returns the node data of every Knowledge Index node and raises when there is none.
- `chunk_structure_conflicts(...)` is the published-pipeline rule as a pure function. The repository calls it inside the write transaction.
- `build_export_document(...)` builds the exported mapping from plain values and applies the export rules: default icon, blanked secret variable values and removed credential references unless secrets are included, and encrypted dataset references. The repository returns the draft as stored, so "what a shared document leaves out" has one owner.
- `PipelineDsl.from_yaml(text)` reads the document's text, so "this text is a pipeline DSL" is decided in one place.

Layer rules this design follows: the domain holds types and pure rules and no contracts. Contracts and errors modules define their own names and re-export nothing. Use-case policy stays in the use case: the two import paths (direct, confirmed) differ only in the `ImportWriteRules` value that `importing.py` gives the write (`target_required`, `fallback_dataset_name`, `number_dataset_name`, `keep_published_chunk_structure`, `replace_dataset_settings`). The repository reads those explicit fields and knows nothing about paths. Only a direct import remembers dependencies; that is a step of the direct use case. The version policy stays in the helper shared with the app and snippet DSL.
`services/dsl_dataset_reference.py` holds the cipher with today's key derivation, IV and padding. A golden test pins its output. `AppDslService` uses the same module, so there is one copy; its config flag and plain-UUID passthrough stay in the app service because the pipeline never had them.

Version comparison stays in `services/dsl_version.py`, which is shared with the App DSL. The use case calls it.

### 3. Ports and who implements them

| Port (in `contracts.py`)       | Role                                                                                                    | Implemented by                                                                                                                                   |
| ------------------------------ | ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| `PipelineDslRepository`        | `pipeline_exists`, `save_import` (one bounded write transaction), `read_export_source` (one short read) | `SQLAlchemyPipelineDslRepository`                                                                                                                |
| `PendingImportStore`           | `hold`, `load`, `consume` for pending imports                                                           | `RedisPipelineDslImportStore`                                                                                                                    |
| `PipelineDependencies`         | `validate(raw)`, `remember`, `missing`, `for_export`                                                    | `PluginPipelineDependencies` in `dsl/adapters.py`, which uses the same Redis store for the remembered record and the plugin runtime for the rest |
| `KnowledgeIndexSettingsReader` | Knowledge Index node data → `RagPipelineDatasetSettings`                                                | `KnowledgeConfigurationSettingsReader` in `dsl/adapters.py`                                                                                      |
| `DslSourceFetcher`             | `fetch(url) -> str`                                                                                     | `RemoteDslSourceFetcher` in `dsl/adapters.py`, given `fetch_yaml_url` from `services.dsl_source` by the composition root                         |
| `GrantDatasetCreatorAccess`    | a callable `(context, dataset_id)`, best effort                                                         | `sync_pipeline_dataset_creator_access` in `dsl/adapters.py`, over `try_sync_creator_access_policy_member_bindings`                               |

Each port is shaped by what the use case needs and raises named errors. No port returns an ORM object, a Pydantic kernel model or a session.

`save_import` runs the pipeline lookup, the chunk-structure rule, the dataset name lookup, the collection binding, the draft workflow row lock, the upload-file reference lock and all writes in one transaction, so the checks stay atomic with the write as they are today. It reuses `get_or_create_dataset_collection_binding` and builds workflow variables with `variable_factory`, because those are persistence values.

`read_export_source` returns the masked workflow content for the document and the unmasked graph and environment variables as an opaque `WorkflowDependencySource` (the graph and the LLM models named by environment variables) that only `PipelineDependencies.for_export` reads. That matches today, where dependency extraction reads the unmasked draft.

### 4. Use cases and the order of effects

`PipelineDslImportService.import_pipeline(context, command)`:

1. Resolve the source. For a link: rewrite a GitHub blob link, fetch with no session open, check size, decode.
2. Parse YAML, `PipelineDsl.parse`, compare versions. An unparseable version fails here.
3. If a target is named, check it exists in the workspace. A target that is not a UUID is "not found".
4. If the version needs confirmation, hold the pending import and return `ImportPending`.
5. Validate declared dependencies, then the workflow, then read the Knowledge Index settings.
6. `save_import` with the direct import's `ImportWriteRules`.
7. After the commit: remember dependencies (failure is logged), grant creator access when a knowledge base was created (best effort), return `ImportCompleted`.

`confirm_import(context, import_id)` loads the pending import, checks the owner, parses the held document, saves with the confirmed import's `ImportWriteRules`, then consumes the pending import (failure is logged) and grants creator access.

`import_as_new_dataset(context, yaml_content, icon)` is step 2 onward with inline content and the caller's icon. It grants no access, because its one caller, `PipelineDatasetFromDslService`, decides visibility.

Each use case wraps its body in one `except (PipelineDslError, PipelineDslOperationError)` that returns `ImportFailed`. Nothing else is caught.

`PipelineDslExportService.export` reads the source, closes the session, asks `PipelineDependencies.for_export`, builds the document and dumps YAML. `check_dependencies` checks the pipeline exists and returns `PipelineDependencies.missing`.

### 5. Error model and the public contract

There are two error families, one per layer. `domain/rag_pipeline/errors.py` defines `PipelineDslError` for a document that breaks a rule, with `InvalidPipelineDslError`, `PipelineDslWorkflowError` and `ChunkStructureConflictError`. `services/rag_pipeline/dsl/errors.py` defines `PipelineDslOperationError` for an operation refused for a reason outside the document, with `PipelineDslSourceError`, `PipelineNotFoundError`, `PendingImportError`, `PipelineDslDependencyError` and `PipelineExportError`. Neither inherits from the other and neither module re-exports the other's names. Each error carries today's message.

Wrong types are refused, never read as absent. Only an absent or null `version` is the current version, and only an absent or null `dependencies` declares none; `0`, `false`, `""`, `[]` as a version and `""`, `0`, `false`, `{}` as dependencies fail the import. A knowledge retrieval node's `dataset_ids`, when present, must be a list of text. A reference of the right type that this workspace cannot restore is still dropped, which is the rule for documents from another workspace.

Adapters translate at their edge:

- `fetch_yaml_url` in `services/dsl_source.py` turns `httpx.HTTPError`, `httpx.InvalidURL`, the SSRF proxy's retry and blocked-host errors, a malformed host and a body that is not UTF-8 into `YamlUrlFetchError` with the "Error fetching YAML from URL:" prefix. `YamlUrlFetchError` is not a `ValueError`. Any other exception is a fault and propagates. The fetcher adapter turns `YamlUrlFetchError` into `PipelineDslSourceError`.
- The settings reader and `PipelineDependencies.validate` turn Pydantic validation errors into slice errors with the same text.
- The repository turns `VariableError` and `UploadFileReferenceNotFoundError` into `PipelineDslWorkflowError`.
- The Redis store turns unparseable stored JSON into `PendingImportError` or `PipelineDslDependencyError`. Redis connection errors are not translated: before the commit they are server errors, after it the use case logs them.

Handlers map `PipelineNotFoundError` to the existing HTTP `PipelineNotFoundError` (404, `pipeline_not_found`), and `PipelineExportError` and `PipelineDslDependencyError` to `InvalidArgumentError` (400, `invalid_param`, same message). An invalid `mode` is parsed to `ImportMode` by the request model and raises `InvalidArgumentError` with "Invalid import_mode: x", so the wire schema stays a string.

### 6. Admission and the controller

All four handlers use `console_account_admission(allowed_roles=…, rbac_checks=[…])` with the owner, admin and editor roles and the same RBAC permission and locator as today. Each handler takes its payload from `@model_validate`, builds a command, calls one use case from `application_services().knowledge.pipeline_dsl`, maps errors through `_pipeline_dsl_errors()` and serializes with `dump_response`. The import handlers `match` on the result variant to choose the status.

`RagPipelineImportResponse` moves to `fields/rag_pipeline_fields.py` under the same name, beside `rag_pipeline_import_fields`, the function both controllers use to turn a result variant into the response fields. `get_rag_pipeline` stays in `datasets/wraps.py` for the controllers that still use it.

### 7. Composition

`extensions/application_services/rag_pipeline.py` gains `PipelineDslServices(importing, exporting)` and `build_pipeline_dsl_services(database_client, redis)`. The knowledge group exposes it as `application_services().knowledge.pipeline_dsl`. Nothing else constructs these classes.

The two other callers change at their call site only:

- `rag_pipeline_datasets.py` is admitted by `console_account_admission` with the dataset editor roles (owner, admin, editor, dataset operator) and the `knowledge` rate limit, for both of its handlers, and calls its own use case, `knowledge.pipeline_dsl.dataset_creation.create`. `PipelineDatasetFromDslService` imports through the `NewDatasetImporter` port it declares, then restricts the new knowledge base to its creator through `restrict_pipeline_dataset_to_creator`, which holds the two RBAC calls the handler used to make. The `201` and the response model stay.
- `publish_customized_pipeline_template` takes `context` and `dsl_export` as keyword arguments. `PipelineDslExporter` is declared beside that consumer, in `services/rag_pipeline/rag_pipeline.py`. Its controller passes `application_services().knowledge.pipeline_dsl.template_dsl` and maps `PipelineExportError` to `InvalidArgumentError`, which keeps today's `400 invalid_param` and message.
- No controller other than `rag_pipeline_import.py` reaches `PipelineDslImportService` or `PipelineDslExportService` directly.

### 8. Boundary contracts

Two contracts in `api/.importlinter`, shaped like API-127's. The domain is covered by the global `domain-boundary` contract:

- `rag-pipeline-dsl-application-boundary`: the application modules of `services.rag_pipeline.dsl` (`contracts`, `errors`, `importing`, `exporting`) and `services.rag_pipeline.dataset_from_dsl` must not import `configs`, `controllers`, `core`, `extensions`, `flask`, `models`, `repositories`, `sqlalchemy`, `tasks`, `werkzeug`. Indirect imports count. This is why `ImportMode` and `ImportStatus` move to `services/entities/dsl_import_status.py`: `dsl_entities.py` and `dsl_version.py` import them from there, and every existing importer keeps working.
- `console-rag-pipeline-dsl-controller-boundary`: `controllers.console.datasets.rag_pipeline.rag_pipeline_import` must not import `extensions.ext_database`, `extensions.ext_redis`, `extensions.ext_storage`, `models`, `repositories`, `sqlalchemy`. This needs `controllers/console/datasets/rag_pipeline/__init__.py` and the parent package's `__init__.py`; API-127 adds the same parent file with the same content. The role enum comes from `enums.account`, and the Redis store declares the three commands it issues as a `Protocol` instead of importing `extensions.ext_redis`, which the existing knowledge-persistence contract forbids.

No baseline exception is added. Any that names the deleted module is removed.

### 9. Tests

- Domain: plain-value tests for parsing, phases, the chunk-structure rule, the export document and the cipher golden values.
- Use cases: in-memory fakes for every port. One test per failure in decision 5, and a test that an unexpected exception is not turned into `ImportFailed`.
- Repository: SQLite sessions, the pattern #39053 set for this service. Covers create, overwrite, both phases, the name suffix, the binding reuse, cross-workspace targets and rollback on failure.
- Redis store: a fake Redis. Golden JSON for both records, written by the old models before they are deleted.
- Adapters: `httpx.MockTransport` for the fetcher, real kernel models for the settings reader and dependency extraction, a fake plugin installer.
- Controller: a fake use case, no `MagicMock`, no `SimpleNamespace`.
- Composition: `test_build_application_services_wires_pipeline_dsl` in `test_ext_application_services.py`.

`test_rag_pipeline_dsl_service.py` is deleted, `test_rag_pipeline_import.py` is rewritten, the pipeline case of `test_github_import_urls.py` moves to `services/test_dsl_source.py`, which also covers each fetch failure, and the `TID251` exemption is removed.

### 10. Helper and inner-function placement

Rule: a helper lives in the narrowest module that owns the fact it encodes, next to its only callers.

| Helper                                                                             | Today                                                     | Planned home                                                                                                                            | Why                                                                                                    |
| ---------------------------------------------------------------------------------- | --------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| Envelope defaults and checks                                                       | inline in `import_rag_pipeline`                           | `PipelineDsl.parse`                                                                                                                     | A rule of the document                                                                                 |
| Viewport removal, dataset-reference restore                                        | inline in `_create_or_update_pipeline`                    | methods on `PipelineWorkflowDsl`                                                                                                        | Transformations of the workflow value                                                                  |
| `_generate_aes_key`, `encrypt_dataset_id`, `decrypt_dataset_id`                    | instance methods using no state                           | module functions in `services/dsl_dataset_reference.py`                                                                                 | Pure, shared with the app DSL                                                                          |
| Export shaping, credential removal                                                 | `export_rag_pipeline_dsl`, `_append_workflow_export_data` | `build_export_document` and a private `_without_credentials` beside it                                                                  | Export format rules, no I/O                                                                            |
| `_extract_dependencies_from_workflow`, `_extract_dependencies_from_workflow_graph` | service methods                                           | private functions in `dsl/adapters.py`; model nodes go through the shared `DependenciesAnalysisService.extract_model_node_dependencies` | They read kernel models. Splitting by node type removes the 90-line `match` and the nested `if` chains |
| GitHub blob rewrite                                                                | inline before the fetch                                   | inside the shared `fetch_yaml_url`                                                                                                      | Shared utility, reused                                                                                 |
| Source resolution (`InlineDsl`, `RemoteDsl`)                                       | `if/elif` on the mode                                     | private `_resolve_source` in `importing.py`                                                                                             | Used only by the import use case                                                                       |
| Dataset create and update block                                                    | copied in import and confirm                              | private `_stage_dataset` in the repository, reading the write's `ImportWriteRules`                                                      | Persistence, one copy                                                                                  |
| Collection binding get-or-create                                                   | inline, twice                                             | reuse `get_or_create_dataset_collection_binding`                                                                                        | Already exists                                                                                         |
| Dataset name suffix                                                                | `generate_incremental_name` on full rows                  | same function on a names-only query, inside `_stage_dataset`                                                                            | Must be read in the write transaction                                                                  |
| Redis key builders, TTL, stored schemas                                            | module constants and models in the service                | private to `pipeline_dsl_import_store.py`                                                                                               | Stored format                                                                                          |
| Fetch timeout                                                                      | inline tuple                                              | inside the shared `fetch_yaml_url`                                                                                                      | Shared utility, reused                                                                                 |
| Result-to-status mapping                                                           | repeated `if` and `match` in two handlers                 | one private `_import_response` in the controller                                                                                        | Transport concern, used by both import handlers                                                        |

No nested functions are planned. I will re-run this audit on the finished code and report it with the result.

### 11. Data structures

As approved in `data-structures-review.md`, with three updates from this design: the two import paths are an `ImportWriteRules` value with five fields, owned by the use case, the fetcher is an adapter, and `PipelineExportSource` carries a `WorkflowDependencySource`.

## Risks / Trade-offs

- **A missed expected failure becomes a 500.** Mitigation: one test per failure, and the existing DSL fixtures run through the new code. The fetcher's error list is taken from reading `remote_fetcher` and the SSRF proxy, not from memory.
- **Message precedence on a double fault.** Workflow variables are now built inside the write, after the Knowledge Index settings are read. A document that has both an invalid variable and an invalid Knowledge Index node reports the node first, where today it reports the variable. Single faults are unaffected.
- **Domain imports a crypto library.** The cipher needs `Crypto`. If the `domain-boundary` contract rejects it, the cipher moves to `dsl/adapters.py` behind a two-method port, with no behavior effect.
- **Overlap with #47780.** It rewrites the same controller and service. Whichever merges second resolves the conflict. This design does not try to pre-empt it.
- **Export read outside the publish transaction.** Publishing a template now reads the draft in its own short session. The publish code does not modify the draft before exporting, so the data is the same.
