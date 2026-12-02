# Agent Knowledge Base — architecture and code-convention rules

This directory is the standing rule book for the **Agent Knowledge Base** feature in Dify: the
KnowledgeFS proxy (`api/services/knowledge_fs`, `api/controllers/console/knowledge_fs`,
`api/controllers/inner_api/knowledge_fs`), agent connections over MCP
(`api/services/knowledge_agent`, `api/controllers/mcp/knowledge_agent.py`,
`api/controllers/well_known.py`), the pinned contract (`api/knowledge-fs-contract`) and the web
feature (`web/features/new-rag`, `web/service/console/policies/knowledge-fs.ts`,
`web/service/knowledge-fs`).

It is not a changelog and not generic best practice. Every rule exists because a bug fix, review
fix or refactor in this repository showed what happens without it; the rule cites that evidence
and names the test or guard that fails when it is broken again. Rules for unrelated Dify areas do
not belong here. Product behaviour (what the feature does for a user) lives in `openspec/specs/`.

Rules for the KnowledgeFS backend service itself (ingestion, Tidy scanning, publication,
migrations, paid model calls) live in the **knowledge-fs repository** under
`openspec/architecture/`, with the prefix `KFS`. When a Dify change depends on upstream behaviour,
cite the `KFS-…` rule next to the `DKB-…` one.

## Rule format

```
### <ID> — <Rule stated as one imperative sentence>

**Rule.** MUST / MUST NOT statement, precise enough to review a diff against, naming the allowed
alternative.

**Why.** The failure this prevents, as a user, operator or the bill would see it.

**Evidence.** Commits (short hash + subject + what was wrong and what the fix did), review
findings, and the file that now embodies the rule.

**Test case.** An existing test (file › test title), a CI guard or lint rule (command), or
"Gap:" followed by the concrete test that should be written.
```

- IDs are `DKB-<TOPIC>-<NN>` and are permanent. A retired rule keeps its number and is marked
  "Retired by <change>"; numbers are never reused.
- Inside a file, rules are ordered by how much damage breaking them causes.
- Evidence is real: only commits that exist in this repository's history (granular commits of the
  Tidy + agent-connection work are on `origin/codex/tidy-v1`; `main` holds them as the squash
  `d80a16f715c`, PR #45514) and only tests that exist under the cited path.
- A rule whose test case starts with "Gap:" is itself a finding: the next change in that area
  should close it.

## Index

| File | Prefix | Governs |
| --- | --- | --- |
| [proxy-and-contract.md](proxy-and-contract.md) | `DKB-PROXY` | Dify as a strict proxy of KnowledgeFS: registered product operations and capabilities, the pinned contract and lock, DTO strictness, relayed failures, enum and schema single source, generated contracts |
| [agent-access-security.md](agent-access-security.md) | `DKB-SEC` | The OAuth authorization server and the knowledge MCP endpoint: grant scope, per-request permission checks, tokens and rotation, caches, rate limits, Host/Origin, body caps, audit and exposure |
| [backend-structure.md](backend-structure.md) | `DKB-API` | Layering and import direction, service cohesion, controller error mapping, transactions, locks and races, the repository style guards |
| [web-data-and-state.md](web-data-and-state.md) | `DKB-WEB` | Query policies and invalidation, error ownership (`meta.errorToast`), polling, pagination and group actions, derived state, URL state, one request per user action |
| [web-components-and-i18n.md](web-components-and-i18n.md) | `DKB-UI` | Confirmations, dialog lifecycles, focus, component size, typed registries, translations in all locales, unused exports |
| [testing-and-ci.md](testing-and-ci.md) | `DKB-TEST` | The local gate versus CI jobs, Python test doubles, browser spec policy, coverage, contract and i18n checks, repository hygiene, the deploy branch |

## Workflow obligations

1. **A change cites the rules it relies on.** A design (an OpenSpec change under
   `openspec/changes/`, or the PR description when there is no change document) that touches one
   of the areas above lists the rule IDs it depends on or constrains, for example
   "MCP tool `summarise`: DKB-SEC-01, DKB-SEC-02, DKB-PROXY-06". A reviewer checks the diff
   against exactly those rules; a rule that had to be bent is named with the reason.
2. **A bug fix teaches something.** A fix either adds an evidence line (hash, subject, what was
   wrong) to the rule it broke, or adds a new rule with the next free number in the topic. A fix
   that does neither says why in its description ("typo, no rule applies"). A fix that closes a
   "Gap:" replaces the gap with the test it added.

## Known hazards without a rule owner yet

These were visible in history or in the current tree while the rules were written; each is
referenced from the rule it threatens.

- `services/knowledge_agent/**` and `controllers/mcp/knowledge_agent.py` are outside the path
  filter and the coverage targets of `.github/workflows/knowledge-fs-ci.yml` (which select
  `*knowledge_fs*`), so the 90 % focused-coverage gate does not see the agent-access backend
  (DKB-TEST-04).
- `cov` and `glue-files`, the local outputs that were committed by mistake, are still not in
  `.gitignore` (DKB-TEST-07).
- Files far past the sizes that triggered earlier splits: `controllers/console/knowledge_fs/resources.py`
  (about 4 300 lines), `services/knowledge_fs/product_dto.py` (about 4 000),
  `data_facade.py` and `cutover.py` (about 2 900 each); on the web side
  `agent-access/personal-token-dialogs.tsx` (632) and `mcp-connector-panel.tsx` (513)
  (DKB-API-06, DKB-UI-07).
- Nothing forbids `repositories/*` importing `services/*` in `api/.importlinter`
  (DKB-API-05).
- The deployment branch is spelled `deploy/konwledge` in workflow triggers; a correctly spelled
  branch would silently run no KnowledgeFS gate (DKB-TEST-09).
