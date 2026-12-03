---
name: dify-openspec
description: Use when proposing, implementing, or verifying observable behavior changes in Dify capabilities covered by OpenSpec, or when editing OpenSpec artifacts. Do not require an OpenSpec change for implementation-only refactors.
---

# Dify OpenSpec

- Follow `openspec/config.yaml` and the nearest `AGENTS.md`. Use English for artifacts. Read the relevant canonical requirements in `openspec/specs/` before planning.
- Record proposed behavior changes in `openspec/changes/<id>/`; use `openspec new change <id>`, `openspec status --change <id>`, and `openspec instructions <artifact> --change <id>` to follow the repository's configured workflow. Use upstream OpenSpec skills when available; this repository guide also works without globally installed skills.
- Specify **component behavior**, not implementation details: describe observable inputs, outputs, state transitions, invariants, defaults, limits, failures, and compatibility rules—not URLs, route paths, HTTP verbs/status codes, class/function/table/queue names, storage backends, or internal timing/batching constants. Only specs whose explicit purpose is a caller-facing wire or CLI protocol (such as `openapi-*` or `cli-*`) document concrete transport interfaces; keep architectural choices and migration details in `design.md`.
- Review the behavior delta and acceptance scenarios before implementing. Write observable outcomes, including meaningful failures and compatibility cases. Product reviews behavior; affected owners review technical and compatibility decisions.
- Prefix Markdown scenarios that specify Enterprise Edition (EE)-only behavior (such as Enterprise Web App authentication, SSO, Enterprise per-app permissions, or RBAC-gated features) with `EE - ` (for example, `#### Scenario: EE - Permission check denies unauthorized users on restricted Web Apps`) so Community and Enterprise behavior stay clearly separated.
- For acceptance scenarios, follow `e2e/AGENTS.md` and the nearest feature guide. Author fenced `gherkin` blocks inside `openspec/specs/` or proposed deltas as appropriate; never edit or commit generated feature files.
- Organize each `gherkin` block under `#### Executable Scenario` (or `#### Executable Scenarios`) inside the exact `### Requirement:` it verifies, with a complete `Feature` and its tags. Split a `Feature` or add a separate requirement when scenarios verify distinct behaviors—OpenSpec archives at the requirement-block boundary, so bundling unrelated scenarios under one requirement lets `REMOVED` drop them, and omitting existing `gherkin` blocks in `MODIFIED` overwrites them. Use a longer fence (such as four backticks) if Gherkin doc strings contain ```` ``` ````, and do not duplicate executable steps as Markdown `#### Scenario:` bullets.
- Cucumber automatically extracts Gherkin only from canonical specs under `openspec/specs/<capability>/spec.md`, so verify proposed delta scenarios explicitly before treating a change as accepted.
- For Agent V2 acceptance scenarios, also follow `e2e/features/agent-v2/AGENTS.md`.
- Run `openspec validate <id> --strict` and targeted behavioral checks. A CLI validation pass is not acceptance evidence. Archive completed changes only after verification; keep canonical specs aligned with implemented behavior. A correction documenting existing verified behavior can update the canonical spec directly.
