# Architecture and code-convention rules

This directory is the standing rule book for the **whole repository**: the Python backend in
`api/`, the web application in `web/`, the shared packages in `packages/`, and the CI that gates
them. A rule applies to anyone changing any module; the feature named in a rule's evidence is
only where the lesson was learned.

It is not a changelog and not generic best practice. Rules come from two sources:

1. **Fixes and optimisations in the git history.** Every bug fix implies a rule that would have
   prevented the bug. A rule cites the commits that show what happens without it.
2. **Conventions the repository already documents or enforces.** `AGENTS.md`, `api/AGENTS.md`,
   `web/AGENTS.md`, `docs/BACKEND_*.md`, `web/docs/`, `api/.importlinter`, the guard scripts in
   `scripts/`, the lint configuration in `packages/tooling/` and the workflows in
   `.github/workflows/`. A rule names the document, lint rule or guard that states or enforces it.

Those documents remain the owners of their mechanisms; a rule here does not restate them in full,
it states the part a reviewer checks in a diff and links the evidence. Product behaviour (what a
feature does for a user) lives in `openspec/specs/`.

## Rule format

```
### <ID> — <Rule stated as one imperative sentence>

**Rule.** MUST / MUST NOT statement, precise enough to review a diff against, naming the allowed
alternative.

**Why.** The failure this prevents, as a user, operator or the bill would see it.

**Evidence.** Commits (short hash + subject + what was wrong and what the fix did) and/or the
convention source (document, lint rule, guard script, configuration).

**Test case.** An existing test (file › test title), a CI guard or lint rule (command), or
"Gap:" followed by the concrete check that should exist.
```

- IDs are `DIFY-<TOPIC>-<NN>` and are permanent. A retired rule keeps its number and is marked
  "Retired by <change>"; numbers are never reused.
- The title, **Rule** and **Why** are written without feature vocabulary, so that they can be
  applied to a different module. Feature names, paths and commits appear under **Evidence** and
  **Test case** only.
- Evidence is real: every cited commit exists in this repository (`git cat-file -e <hash>`), on
  `origin/main` or — for the granular commits behind the squash `d80a16f715c`, PR #45514 — on
  `origin/codex/tidy-v1`; every cited file and test exists in the tree.
- A rule whose test case starts with or contains "Gap:" is itself a finding: the next change in
  that area should close it.

## Index

| File                                                                     | Prefix      | Rules | Governs                                                                                                                                                                                                                                                |
| ------------------------------------------------------------------------ | ----------- | ----- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| [backend-layering-and-typing.md](backend-layering-and-typing.md)         | `DIFY-ARCH` | 10    | Import direction, where errors become HTTP, module cohesion, enums and type-checker escapes, `None` versus falsy, boundary validation, UTC time, feature availability, models and sessions                                                             |
| [data-access-and-concurrency.md](data-access-and-concurrency.md)         | `DIFY-DATA` | 14    | Owner scoping, transaction ownership, no slow work inside transactions or locks, effects after commit, atomic check-and-write, first-time creation, pagination, statement counts, database portability, sweeps, background tasks, shared process state |
| [security-and-authorization.md](security-and-authorization.md)           | `DIFY-SEC`  | 11    | Permission per operation, authorising validated input, no cached decisions, credential lifecycle and audience, Host header, rate limits, SSRF-safe and bounded I/O, enumeration, safe messages and logs, escaping caller input                         |
| [external-services-and-contracts.md](external-services-and-contracts.md) | `DIFY-EXT`  | 7     | Typed registered clients, ownership of work across services, relayed failures and stable codes, schemas derived from models, generated and pinned artefacts, optional dependencies, deadlines and connection reuse                                     |
| [web-data-and-state.md](web-data-and-state.md)                           | `DIFY-WEB`  | 13    | Generated clients, one request per action, complete groups, derived state, polling, cache policies, error ownership, server-side search, URL state, counts, save-then-close, client timers, secure-context APIs                                        |
| [web-components-and-i18n.md](web-components-and-i18n.md)                 | `DIFY-UI`   | 12    | Confirmations, dialog lifecycle, focus, draft dialogs and forms, component structure, typed registries, translations, semantic controls and primitives, exports and cycles, lazy loading, responsive layout                                            |
| [testing-and-ci.md](testing-and-ci.md)                                   | `DIFY-TEST` | 11    | Spec-to-test links, local gates, real objects and faithful fakes, behaviour-level tests, interleaving tests, determinism, browser spec data, skipped tests, suppressions, staging, deployment branches                                                 |

## Workflow obligations

1. **A change cites the rules it relies on.** A design (an OpenSpec change under
   `openspec/changes/`, or the pull request description when there is no change document) lists
   the rule IDs it depends on or constrains, for example "new token endpoint: DIFY-SEC-01,
   DIFY-SEC-05, DIFY-DATA-05". A reviewer checks the diff against exactly those rules; a rule
   that had to be bent is named with the reason.
2. **A bug fix teaches something.** A fix either adds an evidence line (hash, subject, what was
   wrong) to the rule it broke, or adds a new rule with the next free number in the topic. A fix
   that does neither says why in its description ("typo, no rule applies"). A fix that closes a
   "Gap:" replaces the gap with the check it added.

## Known gaps

General gaps that no rule's check covers yet; each is referenced from the rule it weakens.

- **No guard for owner scoping.** Nothing finds a statement on a tenant-owned model that lacks
  the tenant predicate (DIFY-DATA-01), an unescaped `LIKE` pattern (DIFY-SEC-11), a `value or
  default` over a legal zero (DIFY-ARCH-06) or a new global `db.session` use (DIFY-ARCH-10).
  The `scripts/check_no_new_*.py` mechanism (ast-grep plus a Git baseline) fits all four.
- **No size or cohesion guard** for Python modules or React components (DIFY-ARCH-03,
  DIFY-UI-06); only browser specs have a line cap.
- **`repositories` → `services` imports** are forbidden per slice in `api/.importlinter`, not by
  one generic contract (DIFY-ARCH-01).
- **Generated contract drift is repaired, not blocked.** `autofix.yml` pushes regenerated
  OpenAPI markdown and contract files; no job fails when the committed output is stale
  (DIFY-EXT-05), and no test ties backend error codes to the web's `requestErrors` catalogue
  (DIFY-EXT-03).
- **No single local command runs every backend guard**; `make lint` runs six of ten and stops at
  the first failure (DIFY-TEST-01).
- **Suppression baselines can grow unnoticed** and skipped tests need no reason to pass CI
  (DIFY-TEST-07, DIFY-TEST-08).
- **Hard-coded UI strings are not linted**; only namespace use and locale completeness are
  (DIFY-UI-08).
- **No audit rule for delegated access in general.** Per-call audit records exist for one
  delegated surface only; other token types have no equivalent assertion (see DIFY-SEC-05).
- **Large binaries can be committed**; nothing rejects a new non-text file over a size limit
  (DIFY-TEST-09).
- **Workflow branch triggers are not checked** against the branches the deploy workflows use
  (DIFY-TEST-10).

## Related rule books

The KnowledgeFS backend service keeps its own rule book in the knowledge-fs repository under
`openspec/architecture/` (IDs `KFS-…`). A change here that depends on that service's behaviour
cites the `KFS-…` rule next to the `DIFY-…` one.
