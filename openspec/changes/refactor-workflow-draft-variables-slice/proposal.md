# Proposal

## Why

While debugging a workflow draft, an editor inspects the values each node produced, edits a value to try a different path, resets it to the last run, or clears it. The same inspector is used for chatflow and workflow apps, for snippets, and for knowledge pipelines. Today the three console controllers each stack their own decorators, open their own database sessions, and call one large service that also serves the workflow runtime. The pipeline controller imports helpers from the app controller, and the service treats a pipeline or snippet identifier as an app identifier, which makes some edits fail with a server error.

This change migrates the capability to the backend architecture standard (unified admission, framework-neutral application services, ports, composition roots, import-boundary contracts) and slices it by capability: one owner-neutral draft-variable capability, and one use case per owner (app, snippet, knowledge pipeline) that only its own controller calls. It is tracked as sheet row API-124 under langgenius/dify#39993 and is based on `main`.

There is no canonical spec for draft variables yet. This change adds one that records the behavior the refactor must preserve, plus the narrow corrections below.

## What Changes

- Adds the `workflow-draft-variables` capability spec, which documents listing, reading, editing, resetting, and deleting draft variables for the three owners.
- **Correction 1 (editing a read-only variable):** the edit is rejected as an invalid request with the existing message. Today it is a server error.
- **Correction 2 (file values on pipelines and snippets):** setting a newly uploaded file as the value of a pipeline or snippet draft variable succeeds. Today the ownership check of the uploaded file looks for an app and the edit is a server error.
- **Correction 3 (variable removed during an edit):** an edit that loses a race with a deletion is reported as a missing variable. Today it is a server error.
- **Correction 4 (admission order on pipelines):** access is decided before the pipeline is looked up, as it already is for apps. A caller without edit access is told so even when the pipeline does not exist.
- **Correction 5 (offloaded values):** when a variable whose value is stored as a file is deleted or reset, the stored file is removed only after the change is saved. A failure to remove the file is logged and does not fail the request.
- **Correction 6 (value that does not fit the type):** an edit whose value does not fit the variable's type is rejected as an invalid request. Today only file-shape mistakes are; other mismatches are a server error.
- **Correction 7 (reset after the node was removed):** resetting a node variable whose node is no longer in the draft is rejected as an invalid request. Today it is a server error.
- **Correction 8 (unreadable stored value):** reading a variable whose stored data is inconsistent (marked truncated without a record of its full content, or a value JSON cannot carry) is rejected as an invalid request that names the variable. Today it is a server error.
- **Definition edits:** the two app operations that replace or patch the conversation-variable and environment-variable definitions of the draft move to the same standard, with an app-owned use case. Their results are unchanged; a malformed body is now reported before a missing app.
- **Documentation:** every operation declares the errors it can return, and the pipeline operations share the request models of the app operations. The wire format is unchanged.

Out of scope:

- How the workflow runtime saves and loads draft variables during a run.
- Definition edits through the OpenAPI surface, which keep using the workflow service.
- Any change to who may use the inspector.

## Capabilities

### New Capabilities

- `openspec/specs/workflow-draft-variables/spec.md`: inspect, edit, reset, and delete the draft variables of an app, snippet, or knowledge pipeline draft.

### Modified Capabilities

- None.

## Impact

- Callers: request and response shapes are unchanged. The corrections are on failure paths, except Correction 2, which turns a failing edit into a successful one.
- Frontend: the web client does not match on the status or error codes that change, and its generated client paths are unchanged.
- Data: no schema migration. Existing draft variables stay valid.
- Acceptance: behavior is specified with Markdown scenarios and verified by backend unit and integration tests, not with executable Gherkin.
- Breaking changes: none.
