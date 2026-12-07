# Design

## Context

Row API-124 of langgenius/dify#39993, based on `main`. Three console controllers (App, Snippet, Knowledge Pipeline) expose the same draft-variable inspector. On `main` they stack decorators, open sessions, and share the console half of `WorkflowDraftVariableService`, which also serves the workflow runtime.

## Goals

- One owner-neutral capability, one service instance per owner kind, each called only by its owner's controller.
- Controllers do admission, parsing, one use-case call, and serialization.
- Behavior preserved except the corrections listed in `proposal.md`.

## Decisions

| Decision                                                                                      | Reason                                                                                                                                                                                                                                                                                                    |
| --------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Capability in `services/workflow/draft_variables/`                                            | The service resolves the owner, then passes the store a `DraftVariableScope` (workspace, owner id, member, hidden groups).                                                                                                                                                                                |
| One `DraftVariableService`, built once per owner kind                                         | The ten operations are identical. What differs arrives at construction: the owner reader and a `DraftOwnerKind`, whose members carry the owner's facts (a snippet hides system and conversation variables; an app lists defined conversation variables). No service is subclassed.                        |
| Owner lookup behind `DraftOwnerReader` (in the capability contracts)                          | Each owner's repository applies its own workspace and kind rules and raises its own not-found error. The port takes explicit identifiers and has two methods, so only the operations that need the draft workflow pay for that lookup. The App lookup is on the existing `ConsoleAppRepository`.          |
| One store port, `DraftVariableStore`                                                          | All operations read and write the same tables. The store owns sessions, row locks, value decoding, post-commit file removal, and filling conversation defaults through the runtime's batch upsert.                                                                                                        |
| `DraftVariableGroup` and `DraftOwnerKind` enums in `domain/workflow/`                         | The reserved node identifiers and the owner kinds are business vocabulary; each enum member carries its own facts.                                                                                                                                                                                        |
| Shared admission module `controllers/console/draft_variable_admission.py`                     | Request models, the editor roles, and error translation are identical for the three owners (decision A6).                                                                                                                                                                                                 |
| Stored files are removed by the repository after its transaction commits                      | "Log and succeed" (decision A5): the variable is already deleted, so a storage failure is logged and does not fail the request. The composition root passes only the storage client.                                                                                                                      |
| Runtime half of `WorkflowDraftVariableService` kept                                           | Out of scope: saving and loading during a run. The console methods, list class, and error classes are deleted.                                                                                                                                                                                            |
| Definition edits get their own App service, `AppDraftDefinitionService`                       | The two POST operations edit definitions on the draft workflow, a different capability from the member's draft values. They stay on their routes in the App controller. The `DraftDefinitionApps` port answers which app holds conversation or environment variables, so the service imports no app mode. |
| `merge_environment_variable_patch` moved to `services/workflow/environment_variable_patch.py` | The console repository and the workflow service (OpenAPI surface) share one merge rule without the repository importing the workflow service.                                                                                                                                                             |

## Layout

| Layer            | Module                                                                                                                                                                                                                 |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Domain           | `domain/workflow/draft_variables.py`                                                                                                                                                                                   |
| Capability       | `services/workflow/draft_variables/{contracts,errors,service}.py`                                                                                                                                                      |
| Persistence      | `SQLAlchemyDraftVariableRepository` in `repositories/workflow/draft_variable_repository.py`; owner lookup on `ConsoleAppRepository`, `SQLAlchemyPipelineDraftOwnerRepository`, `SQLAlchemySnippetDraftOwnerRepository` |
| Composition root | `extensions/application_services/draft_variables.py`, field `draft_variables` of the application services                                                                                                              |
| Definition edits | `services/app/draft_definition_{contracts,errors,service}.py`, `SQLAlchemyAppDraftDefinitionRepository` in `repositories/app/draft_definition_repository.py`                                                           |
| Transport        | the three controllers and `controllers/console/draft_variable_admission.py`                                                                                                                                            |

## Error mapping

| Capability error                                                                                                                                    | HTTP answer                                 |
| --------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------- |
| `DraftVariableNotFoundError`, owner not found                                                                                                       | 404 `not_found`                             |
| `DraftVariableNotEditableError`, `InvalidDraftVariableValueError`, `ReservedNodeIdError`, `DraftVariableResetError`, `UnreadableDraftVariableError` | 400 `invalid_param`                         |
| `DraftVariableTypeChangedError` (shared `ConflictError`)                                                                                            | 409 `conflict`                              |
| `SecretDraftVariableResetError`                                                                                                                     | 409 `secret_variable_reset_unsupported`     |
| `DraftDefinitionRejectedError` (missing draft, malformed definition, rejected patch)                                                                | 400 `invalid_param`                         |
| `DraftWorkflowMissingError`                                                                                                                         | `draft_workflow_not_exist`, or 404 on reset |

## Import contracts

`draft-variable-service-boundary` keeps the capability free of frameworks, persistence, `core`, and `graphon`. `console-draft-variable-controller-boundary` keeps the controllers away from `domain`, repositories, ORM, and the old service. `app-draft-definition-service-boundary` keeps the definition service free of frameworks, persistence, `models`, and `core`. Domain code is covered by the global `domain-boundary` contract.

## Risks

- Other open PRs rewrite the same controllers. Decided: resolve at merge time.
- Row locks and upload-file locks are exercised on SQLite in unit tests only; the container suite could not run in the cloud session.
