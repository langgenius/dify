# Agent V2 Backend Composition

## Purpose

Define what the standalone Agent backend does within one run: assemble the current model and input, make configured tools and knowledge available, and return a validated result. This capability does not define how Dify selects the product configuration, how Workflow routes or retries node outcomes, or how the separate KnowledgeFS investigation flow works.

See [Backend KnowledgeFS](../agent-v2-backend-knowledge-fs/spec.md) for the investigation flow and [Agent Stub](../agent-v2-agent-stub/spec.md) for sandbox access to Dify.

See [Agent V2 Skills](../agent-v2-skills/spec.md) for eager and on-demand Skill loading.

## Requirements

### Requirement: Validate Composition Before Execution

A run SHALL identify exactly one model module and use unique, backend-registered module names. The backend SHALL validate the current module configuration, compatible restored state, module references, and any declared output contract before acquiring execution resources or invoking the model. A reference SHALL resolve to a configured module of the expected kind; an arbitrary caller-supplied implementation SHALL NOT be loaded.

#### Scenario: Reference a module of the wrong kind

- **GIVEN** a run configures a model and a runtime Binding
- **WHEN** a module reference names a configured module of the wrong kind
- **THEN** the admitted run fails without acquiring the Binding or invoking the model

### Requirement: Require Meaningful Current User Input

The backend SHALL assemble the current user input separately from instructions and restored history. Whitespace-only text SHALL NOT count as input. Structured user content or an eager user-query knowledge set can supply input without nonblank user text. Instructions and history alone SHALL NOT satisfy the current input requirement.

#### Scenario: Resume with instructions and history but no new input

- **GIVEN** a run supplies instructions and valid prior history, but has no structured user content or eager user-query knowledge set
- **WHEN** its current user text contains only whitespace
- **THEN** the run fails without acquiring execution resources or invoking the model

### Requirement: Restrict Media Fallback to Attachment Rejection Before Streaming

For media requested through `read_media`, unsupported modalities SHALL be represented as text. If the gateway or provider rejects marked attachments before the first streamed chunk, the backend SHALL retry the model request once with locator-bearing text in their place. Authentication, quota, missing-model and infrastructure failures SHALL NOT trigger this fallback. Errors after streaming starts SHALL propagate without this retry.

#### Scenario: The model rejects an attachment after emitting a chunk

- **GIVEN** a model request includes an attachment produced by `read_media`
- **WHEN** the provider returns an error after sending its first streamed chunk
- **THEN** the failure propagates without restarting the model request in text-only form

### Requirement: Return Handled Tool Failures to the Model

The backend SHALL expose configured plugin and core tools to the model and execute calls with their prepared configuration. For these tools, handled argument validation and tool client failures SHALL produce model-visible error observations rather than automatically fail the run. A failed tool observation SHALL NOT by itself become the final output.

#### Scenario: Continue after a plugin tool client reports an error

- **WHEN** a configured plugin tool is invoked and its client reports a handled invocation error
- **THEN** the model receives a tool error observation and can continue the run

### Requirement: Limit Dispatch Per Tool Operation

A configured plugin or core tool limit SHALL apply to the underlying operation within a run, not each alias. Calls rejected by local validation before dispatch SHALL NOT consume allowance; dispatched calls SHALL consume allowance even on failure. The backend SHALL deny over-limit calls without dispatching them, including calls generated in one batch. Exhausted operations SHALL remain visible and return structured nonexecution feedback.

#### Scenario: Two aliases compete for the final call

- **GIVEN** two aliases target the same limited operation and one call remains
- **WHEN** the model requests valid calls through both aliases in the same batch
- **THEN** at most one is dispatched, and the denied call does not prevent the model from using other available tools or producing a final result

### Requirement: Supply Eager Retrieval as User Context

For standard knowledge retrieval, user-query sets SHALL supply results as user context before model invocation. The backend SHALL reuse restored eager results when set IDs, queries, dataset selections, retrieval options and metadata filters are unchanged, except for results with run-scoped images. It SHALL refresh results when those inputs change.

#### Scenario: Change the query while reusing a session snapshot

- **GIVEN** the snapshot contains eager results for a standard knowledge set
- **WHEN** a new run restores that snapshot but supplies a different query for the set
- **THEN** it retrieves with the new query and supplies the current result as user context, not the cached result for the old query

#### Scenario: Restore an illustrated eager result

- **GIVEN** a new run restores both an illustrated result and a text-only result for unchanged sets
- **WHEN** the Agent App assembles user context
- **THEN** it refreshes the illustrated set for the current run, even if grants were temporarily unavailable, and reuses the text-only set

### Requirement: Expose Retrieved Images In Agent Apps

For standard eager and on-demand knowledge retrieval the Agent App SHALL associate each authorized image with its hit using a short-lived opaque reference. It SHALL preserve text-only observations and keep file locators and image bytes out of the image references. Display and visual analysis SHALL be independent.

#### Scenario: Retrieve images with distinct hits

- **GIVEN** two hits contain different images and a third contains only text
- **WHEN** the model receives the retrieval observation
- **THEN** each image reference and its available label appear only under its own hit and the third hit retains its existing text

#### Scenario: Show a selected knowledge image

- **WHEN** the model includes a valid image marker on a standalone line of the final answer
- **THEN** the Agent App displays the selected image inline with its available caption and page, without requiring visual analysis

#### Scenario: Inspect a retrieved image

- **WHEN** the model requests visual analysis of a valid knowledge reference with `read_media`
- **THEN** the referenced image is delivered as multimodal input to a vision-capable model, not just as a preview link

#### Scenario: Reject an unavailable knowledge image

- **WHEN** a reference expires, belongs to another caller, conversation or run, or no longer grants access to the image
- **THEN** it supplies neither a preview nor model pixels and the original retrieved text remains usable

### Requirement: Search Generated Queries On Demand

For standard knowledge retrieval, the backend SHALL search a model-generated query set only when the model invokes the knowledge tool for that set. An unknown set or blank query SHALL yield a validation observation without retrieval.

#### Scenario: Search with a blank query

- **WHEN** the model requests a search on a configured set with a whitespace-only query
- **THEN** the model receives a validation observation and the backend does not call retrieval

### Requirement: Distinguish Retryable Knowledge Failures

Retryable standard retrieval failures SHALL become temporary-unavailability observations in user context for eager retrieval or tool context for generated queries. Non-retryable retrieval failures SHALL fail the run.

#### Scenario: Generated-query retrieval is temporarily unavailable

- **WHEN** the model searches a configured set and retrieval returns a retryable failure
- **THEN** the model receives a temporary-unavailability observation rather than the run failing on that retrieval error

### Requirement: Validate Structured Results Before Success

Without a structured output contract, the run SHALL use text output. With a structured output contract, the backend SHALL validate the model's submitted object against that contract. While output retry budget remains, the backend SHALL give the model validation feedback and allow it to correct an invalid candidate. The run SHALL fail rather than publish an invalid candidate as a successful final result if it cannot obtain a valid result within the retry budget.

#### Scenario: The model corrects an invalid output

- **GIVEN** the output contract requires a string field and the first candidate supplies a number for it
- **WHEN** the model receives validation feedback and supplies a conforming object on retry
- **THEN** the successful result contains the corrected object, not the first candidate

### Requirement: Explicitly Continue Tool Reservations

An explicitly supplied reservation summary SHALL carry its original limit and committed call reservations into the new run. The backend SHALL reject invalid summaries and incompatible limits rather than reset or increase the allowance. A terminal summary SHALL retain inherited reservations even when no additional calls are made. Without an explicit summary, restoring session history SHALL NOT inherit reservations.

#### Scenario: Continue an exhausted operation explicitly

- **GIVEN** the caller supplies three committed reservations for an operation limited to three calls
- **WHEN** the model requests another call
- **THEN** the operation remains visible but is not dispatched, and the feedback reports three of three calls used

#### Scenario: No additional dispatch

- **WHEN** a run inherits two of three calls and produces an output without using that tool
- **THEN** its terminal summary still reports two of three calls used

#### Scenario: Independent run restores history

- **WHEN** a run restores session history without an explicit reservation summary
- **THEN** its configured tool allowance starts unused

#### Scenario: Reject an incompatible inherited limit

- **GIVEN** a reservation summary records two of three allowed calls to a configured operation
- **WHEN** a new run supplies that summary with a different limit for the same operation
- **THEN** the run fails validation without invoking the model or dispatching the tool

## Verification References

- [Module tests](../../../dify-agent/tests/local/dify_agent/runtime/test_modules.py) and [runner tests](../../../dify-agent/tests/local/dify_agent/runtime/test_runner.py) for composition validation, input and structured output.
- [Model adapter tests](../../../dify-agent/tests/local/dify_agent/adapters/llm/test_model.py) for media fallback; [per-run tool limit tests](../../../dify-agent/tests/local/dify_agent/runtime/test_run_tool_limits.py) and the [plugin tool guide](../../../dify-agent/docs/dify-agent/user-manual/plugin-tool-layer/index.md) for tool dispatch and observations.
- [Knowledge layer tests](../../../dify-agent/tests/local/dify_agent/layers/knowledge/test_layer.py) for eager result reuse, generated-query tools and retrieval failures.
