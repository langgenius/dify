# Tasks

## 1. Domain and use cases

- [x] 1.1 Add `domain/rag_pipeline/{dsl,errors}.py` and `services/dsl_dataset_reference.py`, with golden values
      for the reference cipher and the exported document.
- [x] 1.2 Add `services/rag_pipeline/dsl/{contracts,errors,importing,exporting}.py`, tested with in-memory fakes.
- [x] 1.3 Add `services/rag_pipeline/dataset_from_dsl.py` for `POST /rag/pipeline/dataset`.

## 2. Persistence and adapters

- [x] 2.1 Add `SQLAlchemyPipelineDslRepository`, tested on SQLite: create, overwrite, both import paths, name
      numbering, binding reuse, chunk-structure conflict, foreign targets, rollback.
- [x] 2.2 Add `repositories/knowledge/pipeline_dsl_import_store.py` with golden Redis records.
- [x] 2.3 Add `services/rag_pipeline/dsl/adapters.py` with named errors for each refusal it translates.

## 3. Wiring and transport

- [x] 3.1 Wire `application_services().knowledge.pipeline_dsl` and test the wiring.
- [x] 3.2 Rewrite `rag_pipeline_import.py` and `rag_pipeline_datasets.py` on `console_account_admission`.
- [x] 3.3 Delete `RagPipelineDslService`, its tests and its lint exemption.
- [x] 3.4 Add the two import contracts.

## 4. Checks

- [x] 4.1 Regenerate the API contracts and the Markdown reference.
- [x] 4.2 Run ruff, import-linter, pyrefly and the targeted unit tests.
- [x] 4.3 Compare every touched path with `main` and record each difference.

## Scenario-to-test map

Paths are relative to `api/tests/unit_tests/`.

| Requirement                                                        | Test files                                                                                             |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------ |
| Admit pipeline DSL operations for workspace editors                | `controllers/console/datasets/rag_pipeline/test_rag_pipeline_import.py`                                |
| Read a DSL document from inline content or a link                  | `services/rag_pipeline/dsl/test_importing.py`, `services/test_dsl_source.py`                           |
| Accept only a well-formed pipeline DSL document                    | `domain/rag_pipeline/test_dsl.py`, `repositories/knowledge/test_rag_pipeline_repository.py`            |
| Decide from the DSL version whether an import needs confirmation   | `services/rag_pipeline/dsl/test_importing.py`                                                          |
| Create a pipeline and its draft workflow from a DSL                | `repositories/knowledge/test_rag_pipeline_repository.py`                                               |
| Create the pipeline's knowledge base from its Knowledge Index node | `repositories/knowledge/test_rag_pipeline_repository.py`, `services/rag_pipeline/dsl/test_adapters.py` |
| Overwrite an existing pipeline from a DSL                          | `repositories/knowledge/test_rag_pipeline_repository.py`                                               |
| Hold a pending import for its owner                                | `repositories/knowledge/test_pipeline_dsl_import_store.py`                                             |
| Confirm a pending import                                           | `services/rag_pipeline/dsl/test_importing.py`                                                          |
| Report the declared plugins an imported pipeline lacks             | `services/rag_pipeline/dsl/test_exporting.py`, `services/rag_pipeline/dsl/test_adapters.py`            |
| Export a pipeline as a DSL document                                | `services/rag_pipeline/dsl/test_exporting.py`, `domain/rag_pipeline/test_dsl.py`                       |
| Protect secrets and workspace references in exported documents     | `repositories/knowledge/test_rag_pipeline_repository.py`, `services/test_dsl_dataset_reference.py`     |
| Create a knowledge base from a DSL                                 | `controllers/console/datasets/rag_pipeline/test_rag_pipeline_datasets.py`                              |
| Report import failures without exposing internal faults            | `services/rag_pipeline/dsl/test_importing.py`                                                          |
