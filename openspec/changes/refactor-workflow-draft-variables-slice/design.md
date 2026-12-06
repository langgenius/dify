# Design

## Context

Row API-124 of langgenius/dify#39993, based on `main`. Three console controllers (App, Snippet, Knowledge Pipeline) expose the same draft-variable inspector. On `main` they stack decorators, open sessions, and share the console half of `WorkflowDraftVariableService`, which also serves the workflow runtime.

## Goals

- One owner-neutral capability, one use case per owner, each called only by its owner's controller.
- Controllers do admission, parsing, one use-case call, and serialization.
- Behavior preserved except the corrections listed in `proposal.md`.

## Decisions

| Decision                                                                                      | Reason                                                                                                                                                                                                                                                    |
| --------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Capability in `services/workflow/draft_variables/`                                            | It knows no owner kind. Owners pass a `DraftVariableScope` (workspace, owner id, member, hidden groups).                                                                                                                                                  |
| `OwnerDraftVariables` base, subclassed per owner                                              | The ten operations are identical; an owner adds only its own rule (App: conversation defaults; Snippet: hidden groups).                                                                                                                                   |
| Owner lookup behind `DraftOwnerReader` (in the capability contracts)                          | Each owner's repository applies its own workspace and kind rules and raises its own not-found error. The App lookup is a method of the existing `ConsoleAppRepository`.                                                                                   |
| One store port, `DraftVariableStore`                                                          | All operations read and write the same tables. The store owns sessions, row locks, value decoding, post-commit file removal, and filling conversation defaults through the runtime's batch upsert.                                                        |
| `DraftVariableGroup` enum in `domain/workflow/`                                               | The reserved node identifiers are business vocabulary; the enum member carries its reserved node id.                                                                                                                                                      |
| Shared transport module `controllers/console/draft_variable_transport.py`                     | Request models, the admission factory, and error translation are identical for the three owners (decision A6).                                                                                                                                            |
| Storage removal passed in as a callable from the composition root                             | "Log and succeed" (decision A5) is a deployment concern; the store only reports keys after its transaction commits.                                                                                                                                       |
| Runtime half of `WorkflowDraftVariableService` kept                                           | Out of scope: saving and loading during a run. The console methods, list class, and error classes are deleted.                                                                                                                                            |
| Definition edits get their own App use case, `AppDraftDefinitions`                            | The two POST operations edit definitions on the draft workflow, a different capability from the member's draft values. They stay on their routes in the App controller and call `services/app/draft_definitions.py` over `SQLAlchemyAppDraftDefinitions`. |
| `merge_environment_variable_patch` moved to `services/workflow/environment_variable_patch.py` | The console repository and the workflow service (OpenAPI surface) share one merge rule without the repository importing the workflow service.                                                                                                             |

## Layout

| Layer            | Module                                                                                                                                                        |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Domain           | `domain/workflow/draft_variables.py`                                                                                                                          |
| Capability       | `services/workflow/draft_variables/{contracts,errors,editing,owner_use_cases}.py`                                                                             |
| Owner use cases  | `services/app/draft_variables.py`, `services/snippet/draft_variables.py`, `services/rag_pipeline/draft_variables.py`                                          |
| Persistence      | `repositories/workflow/draft_variable_repository.py`; owner lookup on `ConsoleAppRepository`, `SQLAlchemyPipelineDraftOwners`, `SQLAlchemySnippetDraftOwners` |
| Composition root | `extensions/application_services/draft_variables.py`, field `draft_variables` of the application services                                                     |
| Definition edits | `services/app/draft_definition_contracts.py`, `services/app/draft_definitions.py`, `repositories/app/draft_definition_repository.py`                          |
| Transport        | the three controllers and `controllers/console/draft_variable_transport.py`                                                                                   |

## Error mapping

| Capability error                                                                                                    | HTTP answer                                 |
| ------------------------------------------------------------------------------------------------------------------- | ------------------------------------------- |
| `DraftVariableNotFoundError`, owner not found                                                                       | 404 `not_found`                             |
| `DraftVariableNotEditableError`, `InvalidDraftVariableValueError`, `ReservedNodeIdError`, `DraftVariableResetError` | 400 `invalid_param`                         |
| `DraftVariableTypeChangedError`                                                                                     | 409 `conflict`                              |
| `SecretDraftVariableResetError`                                                                                     | 409 `secret_variable_reset_unsupported`     |
| `DraftDefinitionRejectedError` (missing draft, malformed definition, rejected patch)                                | 400 `invalid_param`                         |
| `DraftWorkflowMissingError`                                                                                         | `draft_workflow_not_exist`, or 404 on reset |

## Import contracts

`draft-variable-application-boundary` keeps the domain, capability, and owner use cases free of frameworks, persistence, `core`, and `graphon`. `console-draft-variable-controller-boundary` keeps the controllers away from `domain`, repositories, ORM, the capability internals, and the old service. Three owner contracts forbid each controller from importing another owner's use case. `app-draft-definition-boundary` keeps the definition use case free of frameworks and persistence. `draft-variable-persistence-boundary` keeps the slice's repositories on contracts and errors, away from use-case modules.

## Risks

- Other open PRs rewrite the same controllers. Decided: resolve at merge time.
- Row locks and upload-file locks are exercised on SQLite in unit tests only; the container suite could not run in the cloud session.
