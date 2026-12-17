# Architecture and code-convention rules

These rules apply across the backend, web application, shared packages and CI. They describe
what reviewers should check in a change and why it matters. Each topic links to the documents
that explain the relevant conventions. Product behaviour lives in [the capability specs](../specs/).

## Rule format

```
### <ID> — <Rule stated as one imperative sentence>

**Rule.** MUST / MUST NOT statement, precise enough to review a diff against, naming the allowed
alternative.

**Why.** The failure this prevents, as a user, operator or the bill would see it.

**Test case.** An existing test (file › test title), a CI guard or lint rule (command), or
"Gap:" followed by the concrete check that should exist.
```

- IDs are `DIFY-<TOPIC>-<NN>` and are permanent. A retired rule keeps its number and is marked
  "Retired by <change>"; numbers are never reused.
- Write the title, **Rule** and **Why** so the rule applies across modules. Keep specific test
  names and commands in **Test case**.
- Link to the relevant guide or section in the topic introduction. Check that the document and
  any named test exist in the repository.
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

1. **A change cites the rules it relies on.** The design section of the pull request
   description (see `openspec/README.md` › Workflow) lists the rule IDs it depends on or constrains, for example "new token endpoint: DIFY-SEC-01,
   DIFY-SEC-05, DIFY-DATA-05". A reviewer checks the diff against exactly those rules; a rule
   that had to be bent is named with the reason.
2. **Keep rules and checks current.** When a fix exposes a missing constraint, clarify the
   relevant rule or add a rule with the next free number in the topic. When a fix closes a
   "Gap:", replace the gap with the check that covers it.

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
