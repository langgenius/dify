# Proposal

## Why

Workspace editors move knowledge pipelines between workspaces as DSL files: they import a file or a link, confirm an import whose DSL version differs, check which plugins the imported pipeline still needs, and export a pipeline back to a file. That behavior is implemented by one large legacy service that works on a database session owned by its caller. The console endpoints own the transaction and the creator-access step, the service reads the caller from framework globals, and it reaches the database, the cache, remote hosts, and the plugin runtime directly. Every failure during an import, including programming faults and database errors, is reported as a failed import that carries the raw exception text.

This change migrates the capability to the backend architecture standard (unified admission, framework-neutral application services, ports, one composition root, import-boundary contracts) without changing what callers observe on the normal paths. It is tracked as sheet row API-125 under langgenius/dify#39993, in parallel with the API-127 change and based on `main`.

There is no canonical spec for knowledge pipeline DSL yet. This change adds one that records the behavior the refactor must preserve, plus the narrow behavior corrections below.

## What Changes

- Adds the `knowledge-pipeline-dsl` capability spec, which documents current import, confirmation, dependency check, and export behavior.
- **Correction 1 (error reporting):** expected import failures are still reported as a failed import with the same descriptive message. Unexpected internal faults are no longer reported as failed imports carrying internal exception text. They are reported as generic server errors. This also applies when a knowledge base is created from a DSL.
- **Correction 2 (malformed documents):** a DSL whose nested structure is wrong is still a failed import, but the message names the invalid part instead of an internal error text. An overwrite that names a malformed pipeline identifier is reported as "Pipeline not found".
- **Correction 3 (unparseable version):** a DSL whose version is text that is not a version is rejected with "Invalid DSL version" before anything is written. Today the import runs, reports failure with an empty message and identifiers of records that do not exist, and, when a knowledge base is created from a DSL, keeps the records while reporting failure.
- **Correction 4 (failed imports write nothing):** a failed import leaves no pipeline, workflow, or knowledge base behind, and does not replace the dependency list remembered for an existing pipeline. Today creating a knowledge base from a DSL can leave an orphan pipeline, and a failed overwrite replaces the remembered dependencies.
- **Correction 5 (ordering of effects):** remembered dependencies are stored, and a confirmed pending import is consumed, only after the import is saved. A confirmation that fails while saving can be retried. A cache failure after the import is saved does not fail the import.
- **Correction 6 (admission order):** access checks run before the pipeline is looked up. A caller who lacks access to dependency check or export is told so even when the pipeline does not exist. With Enterprise RBAC enabled, a missing pipeline is reported as a missing knowledge base.
- **Correction 7 (export of a damaged draft):** during export, a node whose configuration is invalid is still skipped when collecting plugin dependencies. Any other fault while reading a node is a server error instead of being skipped silently.

Out of scope:

- Any change to who may import, confirm, check, or export. In particular, overwriting an existing pipeline stays authorized at workspace level.
- The differences between a direct import and a confirmed import. They are documented as they are.
- The request fields that are accepted and ignored (name, description, and icon on import).
- The DSL format, the DSL version, and App or snippet DSL behavior.

## Capabilities

### New Capabilities

- `openspec/specs/knowledge-pipeline-dsl/spec.md`: import a knowledge pipeline from a DSL, confirm an import that needs confirmation, check an imported pipeline's missing plugins, and export a pipeline as a DSL.

### Modified Capabilities

- None.

## Impact

- Callers: request and response shapes, import statuses, messages for expected failures, and the exported document are unchanged. The corrections above are the only observable differences, and all of them are on failure paths or in the ordering of effects.
- Other entry points: creating a knowledge base from a DSL and publishing a pipeline as a customized template use the same import and export behavior and keep their current results.
- Data: no schema migration. Pending imports and remembered dependencies stored before the change stay valid after it. DSL files exported before the change can still be imported.
- Acceptance: imports depend on remote hosts and the plugin runtime, which the end-to-end runner cannot provision. Behavior is therefore specified with Markdown scenarios and verified by backend unit and integration tests against fakes (see `design.md`), not with executable Gherkin.
- Breaking changes: none for well-formed use. Clients that parsed internal exception text out of failed imports caused by server faults will see a generic server error instead.
