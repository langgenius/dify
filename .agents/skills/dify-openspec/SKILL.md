---
name: dify-openspec
description: Use when proposing, implementing, or verifying observable behavior changes in Dify capabilities covered by OpenSpec, or when editing OpenSpec artifacts. Do not require an OpenSpec change for implementation-only refactors.
---

# Dify OpenSpec

- Follow `openspec/config.yaml` and the nearest `AGENTS.md`. Use English for artifacts. Read the relevant canonical requirements in `openspec/specs/` before planning.
- Record proposed behavior changes in `openspec/changes/<id>/`; use `openspec new change <id>`, `openspec status --change <id>`, and `openspec instructions <artifact> --change <id>` to follow the repository's configured workflow. Use upstream OpenSpec skills when available; this repository guide also works without globally installed skills.
- Review the behavior delta and acceptance scenarios before implementing. Write observable outcomes, including meaningful failures and compatibility cases. Keep architectural choices and migration details in the design; document concrete interface details only where callers must rely on them. Product reviews behavior; affected owners review technical and compatibility decisions.
- For acceptance scenarios, follow `e2e/AGENTS.md` and the nearest feature guide. Author Gherkin in the canonical spec or proposed delta as appropriate; never edit or commit generated feature files. Cucumber automatically extracts Gherkin only from canonical specs, so verify proposed scenarios explicitly before treating the change as accepted.
- For Agent V2 acceptance scenarios, also follow `e2e/features/agent-v2/AGENTS.md`.
- Run `openspec validate <id> --strict` and targeted behavioral checks. A CLI validation pass is not acceptance evidence. Archive completed changes only after verification; keep canonical specs aligned with implemented behavior. A correction documenting existing verified behavior can update the canonical spec directly.
