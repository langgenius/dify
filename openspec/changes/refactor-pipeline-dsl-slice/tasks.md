# Tasks

Verification commands run from the repository root unless noted. "Targeted tests" means `make test TARGET_TESTS=./api/tests/unit_tests/<path>`. Edits, commits, pushes and pull request actions happen on Gareth's Mac. Checks run in the cloud on a synced copy.

## 0. Branch setup

- [ ] 0.1 On the Mac, in `/Volumes/9100Pro/home/Documents/Code/dify`: `git fetch origin main`, then `git worktree add ../dify-api-125 -b refactor/api-125-pipeline-dsl origin/main`. Verify: `git -C ../dify-api-125 merge-base HEAD origin/main` equals the fetched `origin/main`.
- [x] 0.2 Copy this change folder to `openspec/changes/refactor-pipeline-dsl-slice/` in the worktree. Verify: `openspec validate refactor-pipeline-dsl-slice --strict` passes.
- [x] 0.3 Check out the same base in the cloud and move the change to the Mac as one patch. Verify: the patch applies cleanly on the Mac worktree and `git diff --cached --stat` matches the cloud.

## 1. Acceptance

- [x] 1.1 Confirm no executable Gherkin applies: the delta spec has Markdown scenarios only. Verify: `grep -c '```gherkin' openspec/changes/refactor-pipeline-dsl-slice/specs/knowledge-pipeline-dsl/spec.md` returns 0.
- [x] 1.2 Capture golden values from the current code before deleting it: the encrypted form of a dataset reference for a fixed workspace, the Redis key and JSON of a pending import and of a remembered dependency record, and the exported YAML of a fixture pipeline with and without secrets. Verify: the values are pinned as constants in `libs/test_dsl_dataset_reference.py`, `repositories/knowledge/test_pipeline_dsl_import_store.py` and `domain/rag_pipeline/test_dsl.py`.
- [x] 1.3 Fill the scenario-to-test map at the bottom of this file as tests are added. Verify: every scenario in the delta spec has at least one entry.

## 2. Implementation and Verification

### Shared moves

- [x] 2.1 Add `api/services/entities/dsl_import_status.py` with `ImportMode` and `ImportStatus`; import them from there in `services/entities/dsl_entities.py` and `services/dsl_version.py`. Verify: `grep -rn "class ImportStatus\|class ImportMode" api` shows one definition each; targeted tests `services/test_dsl_version.py` and the App DSL tests pass unchanged.
- [x] 2.2 Move `RagPipelineImportResponse` to `api/fields/rag_pipeline_fields.py` and update its two importers. Verify: `make type-check`; the regenerated contract in 2.17 shows no diff for this schema.

### Domain

- [x] 2.3 Add `api/domain/rag_pipeline/{dsl,errors}.py` and `api/services/dsl_dataset_reference.py` as in design decision 2. Verify: targeted tests `domain/rag_pipeline/`, including the 1.2 golden values, the two-step validation, all five `ImportPhase` traits and the export rules; the `domain-boundary` contract passes.

### Application slice

- [x] 2.4 Add `services/rag_pipeline/dsl/contracts.py` (commands, the result union, port records, the seven ports) and `errors.py` (the operation errors, separate from the domain's document errors). Verify: `make type-check`.
- [x] 2.5 Add `importing.py` with `import_pipeline`, `confirm_import` and `import_as_new_dataset`. Verify: targeted tests `services/rag_pipeline/dsl/test_importing.py` with in-memory fakes: every failure of design decision 5 with its exact message, the order of checks, pending without workflow validation, effects only after save, a logged cache failure after save, and an unexpected exception that is not turned into `ImportFailed`.
- [x] 2.6 Add `exporting.py` with `export` and `check_dependencies`. Verify: targeted tests `test_exporting.py`: with and without secrets, default icon, both export failures, unknown pipeline, nothing remembered.

### Persistence

- [x] 2.7 Add `SQLAlchemyPipelineDslRepository` to `repositories/knowledge/rag_pipeline_repository.py`: `pipeline_exists`, `save_import`, `read_export_source`. Verify: targeted tests `repositories/knowledge/test_rag_pipeline_repository.py` on SQLite: create, overwrite, both phases, name suffix, binding reuse, published chunk-structure conflict, another workspace's pipeline, and no rows left after a failure.
- [x] 2.8 Add `repositories/knowledge/pipeline_dsl_import_store.py`. Verify: targeted tests with a fake Redis and the 1.2 golden JSON, including a record written in the old shape, a corrupt record and the TTL.

### Adapters

- [x] 2.9 Add `services/rag_pipeline/dsl/adapters.py`: the fetcher, the settings reader, `PluginPipelineDependencies` with dependency extraction split per node type, and the creator-access function. List the exception types `remote_fetcher` and the SSRF proxy raise by reading them, and translate each. Verify: targeted tests `services/rag_pipeline/dsl/test_adapters.py`: fetch success, error status, invalid URL, stream error, blocked host; settings validation message unchanged; dependency extraction equals the old output for the fixture graphs; an invalid node is skipped and another fault is not.

### Composition and consumers

- [x] 2.10 Add `PipelineDslServices` and `build_pipeline_dsl_services` to `extensions/application_services/rag_pipeline.py` and expose it as `pipeline_dsl` on the knowledge group. Verify: new `test_build_application_services_wires_pipeline_dsl` in `extensions/test_ext_application_services.py`.
- [x] 2.11 Move `rag_pipeline_datasets.py` to its own use case, `PipelineDatasetFromDslService` in `services/rag_pipeline/dataset_from_dsl.py`. Verify: targeted tests `controllers/console/datasets/rag_pipeline/test_rag_pipeline_datasets.py` (same `201` and body), `services/rag_pipeline/test_dataset_from_dsl.py` (restricted to the creator only after a completed import) and `services/rag_pipeline/dsl/test_adapters.py` (both RBAC calls, in order, only with RBAC).
- [x] 2.12 Give `publish_customized_pipeline_template` the `context` and `dsl_export` arguments and map `PipelineExportError` in its controller. Verify: the publish-template cases in `services/rag_pipeline/test_rag_pipeline.py` and the controller test: the stored template YAML is unchanged, and both export failures still return `invalid_param` with today's message.

### Transport

- [x] 2.13 Rewrite `controllers/console/datasets/rag_pipeline/rag_pipeline_import.py` as in design decision 6 and add `controllers/console/datasets/rag_pipeline/__init__.py`. Verify: targeted tests `controllers/console/datasets/rag_pipeline/test_rag_pipeline_import.py` with a fake use case: admission injects the workspace, a non-editor is forbidden, each result variant maps to its status, an invalid mode returns `invalid_param` with today's message, each mapped error keeps its code and message, and an unexpected exception is not mapped.

### Deletion and boundaries

- [x] 2.14 Delete `services/rag_pipeline/rag_pipeline_dsl_service.py`, `tests/unit_tests/services/rag_pipeline/test_rag_pipeline_dsl_service.py`, `RagPipelineDatasetCreateEntity`, and the `TID251` exemption; move the GitHub cases out of `test_github_import_urls.py`. Verify: `grep -rn "rag_pipeline_dsl_service\|RagPipelineDslService\|RagPipelineDatasetCreateEntity\|RagPipelineImportInfo" api` returns nothing.
- [x] 2.15 Add the three import contracts to `api/.importlinter` and remove any baseline exception that names a deleted module. Verify: `make lint` (ruff and import-linter) passes.
- [x] 2.16 Re-run the helper and inner-function audit on the finished code and save it as `helper-audit.md` beside this plan. Verify: every production helper is listed with its home and reason; no `continue`, `break`, `assert` narrowing, `Legacy` name or duplicated literal in the diff (`git diff origin/mainrawl... | grep -nE "^\+.*\b(continue|break|assert )"` returns nothing in production files).

### Contract and final checks

- [x] 2.17 Regenerate API contracts and the Markdown reference with Node 24 in the cloud. Never edit generated files by hand. Verify: the only diff under `packages/contracts/generated/` and `api/openapi/markdown/` is the removal of the unreachable `409 dataset_name_duplicate` response of `POST /rag/pipeline/dataset`, which is reported.
- [x] 2.18 Run `vp check --fix` on this change folder and `openspec validate refactor-pipeline-dsl-slice --strict`. Verify: both pass.
- [x] 2.19 Run `make lint`, `make type-check`, and the targeted suites for every path above in the cloud. Verify: all pass; record the commands and results for the pull request description.
- [x] 2.20 List every behavior change against `main` again, from the finished diff, and compare it with `behavior-changes.md`. Verify: the two lists match, or each difference is reported to Gareth.
- [ ] 2.21 After Gareth types "yes" in the working thread: commit and push from the Mac with his identity and no Claude trailers, and open one draft pull request with base `main`, linking langgenius/dify#39993 and ENG-1612. Verify: the pull request shows only this row's commits, and the author and committer are Gareth.

## Scenario-to-test map

Paths are relative to `api/tests/unit_tests/`. Homes per requirement:

| Requirement                                                        | Test file                                                                                                                  |
| ------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------- |
| Admit pipeline DSL operations for workspace editors                | `controllers/console/datasets/rag_pipeline/test_rag_pipeline_import.py`                                                    |
| Read a DSL document from inline content or a link                  | `services/rag_pipeline/dsl/test_importing.py`, `services/rag_pipeline/dsl/test_adapters.py`, `services/test_dsl_source.py` |
| Accept only a well-formed pipeline DSL document                    | `domain/rag_pipeline/test_dsl.py`, `services/rag_pipeline/dsl/test_importing.py`                                           |
| Decide from the DSL version whether an import needs confirmation   | `services/rag_pipeline/dsl/test_importing.py`                                                                              |
| Create a pipeline and its draft workflow from a DSL                | `repositories/knowledge/test_rag_pipeline_repository.py`, `domain/rag_pipeline/test_dsl.py`                                |
| Create the pipeline's knowledge base from its Knowledge Index node | `repositories/knowledge/test_rag_pipeline_repository.py`, `services/rag_pipeline/dsl/test_adapters.py`                     |
| Overwrite an existing pipeline from a DSL                          | `repositories/knowledge/test_rag_pipeline_repository.py`                                                                   |
| Hold a pending import for its owner                                | `repositories/knowledge/test_pipeline_dsl_import_store.py`, `services/rag_pipeline/dsl/test_importing.py`                  |
| Confirm a pending import                                           | `services/rag_pipeline/dsl/test_importing.py`, `repositories/knowledge/test_rag_pipeline_repository.py`                    |
| Report the declared plugins an imported pipeline lacks             | `services/rag_pipeline/dsl/test_exporting.py`, `services/rag_pipeline/dsl/test_adapters.py`                                |
| Export a pipeline as a DSL document                                | `services/rag_pipeline/dsl/test_exporting.py`, `domain/rag_pipeline/test_dsl.py`                                           |
| Protect secrets and workspace references in exported documents     | `domain/rag_pipeline/test_dsl.py`, `services/test_dsl_dataset_reference.py`                                                |
| Create a knowledge base from a DSL                                 | `services/rag_pipeline/dsl/test_importing.py`, `controllers/console/datasets/rag_pipeline/test_rag_pipeline_datasets.py`   |
| Report import failures without exposing internal faults            | `services/rag_pipeline/dsl/test_importing.py`, `controllers/console/datasets/rag_pipeline/test_rag_pipeline_import.py`     |
