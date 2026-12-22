# Design

## Context

Row API-125 of langgenius/dify#39993, based on `main`. Four console endpoints in
`controllers/console/datasets/rag_pipeline/rag_pipeline_import.py` stack decorators, open a session and call
`RagPipelineDslService`, which also serves `rag_pipeline_datasets.py` (create a knowledge base from a DSL) and
`publish_customized_pipeline_template`.

## Goals

- Replace `RagPipelineDslService` completely, with no wrapper.
- Handlers do admission, parsing, one use-case call and serialization.
- Every expected failure is a named error. Behavior is kept except the corrections in `proposal.md`.

## Decisions

- **Document rules in `domain/rag_pipeline/dsl.py`.** Parsing, the workflow checks, the chunk-structure rule
  and the export document are decided from values alone.
- **The workflow is validated apart from the envelope.** A version-mismatch import is held as pending without
  reading the workflow, as on `main`.
- **Two error families.** `PipelineDslError` (domain) for a document that breaks a rule;
  `PipelineDslOperationError` (service) for everything else.
- **Use cases in `services/rag_pipeline/dsl/{importing,exporting}.py`.** Each catches only the two error
  families and returns `ImportFailed`. Nothing else is caught.
- **Direct and confirmed imports differ only in `ImportWriteRules`.** The use case owns that policy. The
  repository reads explicit fields and does not know which path called it.
- **`SQLAlchemyPipelineDslRepository` writes an import in one transaction.** Lookups, the chunk-structure
  rule, name numbering, row locks and all writes stay atomic, as on `main`.
- **The repository translates what persistence refuses.** Variable errors, values JSON cannot store, a name
  longer than its column and foreign upload files become document errors.
- **Export reads the draft once with `Workflow.to_dict(include_secret=...)`.** Secret masking stays in the
  model. LLM environment models for the dependency analysis come from the same read.
- **Redis records in `repositories/knowledge/pipeline_dsl_import_store.py`.** Same keys, TTL and JSON as
  `main`, pinned by golden tests.
- **Kernel-facing adapters in `services/rag_pipeline/dsl/adapters.py`.** The fetcher, the Knowledge Index
  settings reader, plugin dependencies and creator access need `core` or `configs`.
- **`PipelineDatasetFromDslService` for `POST /rag/pipeline/dataset`.** One controller per use case. It
  imports through a port and then restricts the knowledge base to its creator.
- **Publish-template receives the exporter as a keyword argument.** The legacy static method is outside this
  row. Remove `template_dsl`, `dsl_export` and `context` when that slice moves.
- **`ImportMode` and `ImportStatus` in `services/entities/dsl_import_status.py`.** The use cases import them
  without pulling in the App DSL entities.
- **`mode` stays a string on the wire.** The handler parses it, so the request contract and the `422` for a
  non-text mode stay as on `main`.

## Error mapping

| Error                                                  | HTTP answer                                   |
| ------------------------------------------------------ | --------------------------------------------- |
| Document and operation errors during import or confirm | `400` (`201` on create dataset), failed       |
| `PipelineNotFoundError` on dependency check or export  | `404 pipeline_not_found`                      |
| `PipelineExportError`, `PipelineDslDependencyError`    | `400 invalid_param`                           |
| Unknown `mode`                                         | `400 invalid_param`, "Invalid import_mode: x" |

## Import contracts

`rag-pipeline-dsl-application-boundary` keeps the use cases free of frameworks, persistence, `core` and
`configs`. `console-rag-pipeline-dsl-controller-boundary` keeps the controller away from repositories, models
and database clients. The domain is covered by the global `domain-boundary` contract.

## Risks

- A document with two faults may report a different one first: workflow variables are built in the write,
  after the Knowledge Index settings are read.
- Other open PRs rewrite the same controllers. Resolved at merge time.
- Row locks and upload-file locks are tested on SQLite only.
