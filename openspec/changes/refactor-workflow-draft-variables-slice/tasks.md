# Tasks

## 1. Capability

- [x] 1.1 Add `DraftVariableGroup` to `domain/workflow/draft_variables.py`
- [x] 1.2 Add contracts, errors, `DraftVariableEditing`, and `OwnerDraftVariables` under `services/workflow/draft_variables/`
- [x] 1.3 Add `SQLAlchemyDraftVariableStore` with row locks, value parsing, and post-commit file removal

## 2. Owners

- [x] 2.1 App: owner reader, `AppDraftVariables`, conversation-defaults adapter
- [x] 2.2 Snippet: owner reader, `SnippetDraftVariables` with hidden groups
- [x] 2.3 Pipeline: owner reader, `PipelineDraftVariables`
- [x] 2.4 Wire all three in `extensions/application_services/draft_variables.py`

## 3. Transport

- [x] 3.1 Shared request models, admission factory, and error translation
- [x] 3.2 Rewrite the three controllers
- [x] 3.4 Refactor the two App definition-editing operations onto `AppDraftDefinitions`
- [x] 3.3 Move response models to `fields/workflow_draft_variable_fields.py` and document real errors

## 4. Removal

- [x] 4.1 Delete the console methods, list class, and error classes of `WorkflowDraftVariableService`
- [x] 4.3 Delete the two replaced definition methods of `WorkflowService`
- [x] 4.2 Delete the tests of the removed code

## 5. Verification

- [x] 5.1 Store, endpoint, fields, domain, contracts, and wiring tests
- [x] 5.2 Import contracts; `lint-imports --no-cache`
- [x] 5.3 Regenerate OpenAPI Markdown and TypeScript contracts
- [x] 5.4 Ruff, type check, guard scripts, unit suite
- [ ] 5.5 Container tests in CI
