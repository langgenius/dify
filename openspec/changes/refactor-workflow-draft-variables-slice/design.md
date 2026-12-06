# Design

## Context

Row API-124 of langgenius/dify#39993, based on `main`. Three console controllers (App, Snippet, Knowledge Pipeline) expose the same draft-variable inspector. On `main` they stack decorators, open sessions, and share the console half of `WorkflowDraftVariableService`, which also serves the workflow runtime.

## Goals

- One owner-neutral capability, one use case per owner, each called only by its owner's controller.
- Controllers do admission, parsing, one use-case call, and serialization.
- Behavior preserved except the corrections listed in `proposal.md`.

## Decisions

| Decision                                                                  | Reason                                                                                                                           |
| ------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| Capability in `services/workflow/draft_variables/`                        | It knows no owner kind. Owners pass a `DraftVariableScope` (workspace, owner id, member, hidden groups).                         |
| `OwnerDraftVariables` base, subclassed per owner                          | The ten operations are identical; an owner adds only its own rule (App: conversation defaults; Snippet: hidden groups).          |
| Owner lookup behind `DraftOwnerReader`, one repository per owner          | Each owner's repository applies its own workspace and kind rules and raises its own not-found error.                             |
| One store port, `DraftVariableStore`                                      | All operations read and write the same tables. The store owns sessions, row locks, value decoding, and post-commit file removal. |
| `DraftVariableGroup` enum in `domain/workflow/`                           | The reserved node identifiers are business vocabulary; the enum member carries its reserved node id.                             |
| Shared transport module `controllers/console/draft_variable_transport.py` | Request models, the admission factory, and error translation are identical for the three owners (decision A6).                   |
| Storage removal passed in as a callable from the composition root         | "Log and succeed" (decision A5) is a deployment concern; the store only reports keys after its transaction commits.              |
| Runtime half of `WorkflowDraftVariableService` kept                       | Out of scope: saving and loading during a run. The console methods, list class, and error classes are deleted.                   |
| App route classes with GET and POST moved whole to `workflow.py`          | flask-restx documents only the last class registered on a route, so a split would drop operations from OpenAPI (decision Q6).    |

## Layout

| Layer            | Module                                                                                                               |
| ---------------- | -------------------------------------------------------------------------------------------------------------------- |
| Domain           | `domain/workflow/draft_variables.py`                                                                                 |
| Capability       | `services/workflow/draft_variables/{contracts,errors,editing,owner_use_cases}.py`                                    |
| Owner use cases  | `services/app/draft_variables.py`, `services/snippet_draft_variables.py`, `services/rag_pipeline/draft_variables.py` |
| Persistence      | `repositories/workflow/draft_variable_repository.py`, one `draft_owner` reader per owner                             |
| Adapter          | `services/app/conversation_defaults_adapter.py` (calls the runtime service's prefill)                                |
| Composition root | `extensions/application_services/draft_variables.py`, field `draft_variables` of the application services            |
| Transport        | the three controllers and `controllers/console/draft_variable_transport.py`                                          |

## Error mapping

| Capability error                                                                                                    | HTTP answer                                 |
| ------------------------------------------------------------------------------------------------------------------- | ------------------------------------------- |
| `DraftVariableNotFoundError`, owner not found                                                                       | 404 `not_found`                             |
| `DraftVariableNotEditableError`, `InvalidDraftVariableValueError`, `ReservedNodeIdError`, `DraftVariableResetError` | 400 `invalid_param`                         |
| `DraftVariableTypeChangedError`                                                                                     | 409 `conflict`                              |
| `SecretDraftVariableResetError`                                                                                     | 409 `secret_variable_reset_unsupported`     |
| `DraftWorkflowMissingError`                                                                                         | `draft_workflow_not_exist`, or 404 on reset |

## Import contracts

`draft-variable-application-boundary` keeps the domain, capability, and owner use cases free of frameworks, persistence, `core`, and `graphon`. `console-draft-variable-controller-boundary` keeps the controllers away from `domain`, repositories, ORM, the capability internals, and the old service. Three owner contracts forbid each controller from importing another owner's use case.

## Risks

- Other open PRs rewrite the same controllers. Decided: resolve at merge time.
- Row locks and upload-file locks are exercised on SQLite in unit tests only; the container suite could not run in the cloud session.
