# Proposal

## Why

Workspace editors move knowledge pipelines between workspaces as DSL files: import a file or a link, confirm
an import whose DSL version differs, check which plugins the imported pipeline lacks, and export it again.
On `main` one 1,007-line service does all of this on a session its caller owns. It reads the caller from
framework globals, reaches the database, Redis, remote hosts and the plugin runtime directly, and reports any
exception, including database errors, as a failed import carrying the raw text.

Row API-125 of langgenius/dify#39993 moves the capability to the backend architecture standard: unified
admission, framework-free use cases, ports, one composition root and import contracts. Normal paths keep
their behavior. There is no canonical spec for knowledge pipeline DSL yet, so this change adds one.

## What Changes

- Adds the `knowledge-pipeline-dsl` capability spec for import, confirmation, dependency check and export.
- Corrections, all on failure paths or in the order of effects:
  - An unexpected fault during an import is a generic server error, not a failed import with internal text.
    Every expected failure is still a failed import with its message.
  - A document with a wrongly shaped part fails with a message that names the part, where `main` showed
    Python's error text or a database error.
  - A version that is text but not a version fails with "Invalid DSL version: x" before anything is written.
  - A failed import writes nothing: no orphan pipeline, no replaced dependency record. Dependencies are
    remembered only after the import is saved, and a cache failure there is logged and does not fail the
    import. A confirmed pending import is removed before the save commits, as on `main`, so a failed removal
    fails the confirmation and writes nothing.
  - Access is checked before the pipeline is looked up. With Enterprise RBAC, a missing pipeline on dependency
    check and export is reported as a missing knowledge base.
  - A pipeline identifier that is not a UUID is "Pipeline not found" instead of a database error.
  - Export skips a node only when its configuration or provider cannot be read. Any other fault is a server
    error.

Out of scope: who may call the endpoints, the differences between a direct and a confirmed import, the
request fields that are accepted and ignored, the DSL format and version, and App or snippet DSL behavior,
except that the shared link fetcher's error is no longer a `ValueError`.

## Capabilities

### New Capabilities

- `knowledge-pipeline-dsl`: import a knowledge pipeline from a DSL, confirm a pending import, check an
  imported pipeline's missing plugins, and export a pipeline as a DSL.

### Modified Capabilities

- None.

## Impact

- Wire: request and response shapes, statuses and the exported document are unchanged. A few
  expected-failure messages change wording. The OpenAPI reference drops a `409` on
  `POST /rag/pipeline/dataset` that `main` never returned.
- Other callers: creating a knowledge base from a DSL and publishing a customized template use the new use
  cases and keep their results.
- Data: no migration. Pending imports, remembered dependencies and documents exported before the change stay
  valid.
- Acceptance: Markdown scenarios verified by backend unit tests with fakes and SQLite, because the end-to-end
  runner cannot provide remote hosts or the plugin runtime.
