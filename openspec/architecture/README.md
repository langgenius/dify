# Backend and cross-service architecture rules

This directory records durable invariants for the **Python backend in `api/`**, its cross-service
contracts, and the backend/OpenSpec CI gates that check them. Each topic links to the
relevant guides. Product behaviour lives in [the capability specs](../specs/).

**Out of scope (SSOT boundaries).** Frontend (`web/`) and design-system (`packages/dify-ui/`)
conventions are NOT governed here. Their single sources of truth live in `web/AGENTS.md`,
`web/docs/`, `web/service/console/README.md`, `packages/dify-ui/AGENTS.md`,
`packages/dify-ui-docs/content/`, their scoped skills under `.agents/skills/`, and their linters
under `packages/tooling/`. Do not restate or mirror package-owned contracts in this directory.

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
| [external-services-and-contracts.md](external-services-and-contracts.md) | `DIFY-EXT`  | 8     | Typed registered clients, ownership of work across services, relayed failures and stable codes, schemas derived from models, generated and pinned artefacts, optional dependencies, deadlines and connection reuse, proxied app-invocation entry points |
| [testing-and-ci.md](testing-and-ci.md)                                   | `DIFY-TEST` | 8     | Spec-to-test links, local backend gates, real objects and faithful fakes, behaviour-level tests, interleaving tests, determinism, backend suppressions, deployment branches                                                                            |

## Maintenance and boundaries

1. **Keep rules current.** Edit this directory when a durable backend or cross-service
   invariant changes or a new one is introduced. Keep routine bug-fix notes in the pull request.
2. **Respect package SSOT.** Never duplicate conventions owned by `web/`, `packages/dify-ui/`,
   scoped `AGENTS.md` files, or `.agents/skills/`. Prefer encoding repeatable checks as linters,
   ast-grep guards, or tests rather than prose rules.
3. **Optional citations when helpful.** When a backend or cross-service change relies on or
   intentionally bends an invariant here, citing the rule ID in the pull request description can
   help reviewers, but routine PRs are not required to cite rule IDs.

## Known gaps

General backend gaps that no rule's check covers yet; each is referenced from the rule it weakens.

- **No guard for owner scoping.** Nothing finds a statement on a tenant-owned model that lacks
  the tenant predicate (DIFY-DATA-01), an unescaped `LIKE` pattern (DIFY-SEC-11), a `value or
  default` over a legal zero (DIFY-ARCH-06) or a new global `db.session` use (DIFY-ARCH-10).
  The `scripts/check_no_new_*.py` mechanism (ast-grep plus a Git baseline) fits all four.
- **No size or cohesion guard** for Python modules (DIFY-ARCH-03).
- **`repositories` → `services` imports** are forbidden per slice in `api/.importlinter`, not by
  one generic contract (DIFY-ARCH-01).
- **Generated contract drift is repaired, not blocked.** `autofix.yml` pushes regenerated
  OpenAPI markdown and contract files; no job fails when the committed output is stale
  (DIFY-EXT-05).
- **No route-inventory guard for proxied app-invocation entry points.** Adding, renaming, or
  changing a backend app-invocation route, OpenAPI MCP run operation, or its attribution contract
  is not automatically checked for coordinated updates to the SaaS proxy (DIFY-EXT-08).
- **No single local command runs every backend guard**; `make lint` runs six of ten and stops at
  the first failure (DIFY-TEST-01).
- **No audit rule for delegated access in general.** Per-call audit records exist for one
  delegated surface only; other token types have no equivalent assertion (see DIFY-SEC-05).
- **Workflow branch triggers are not checked** against the branches the deploy workflows use
  (DIFY-TEST-10).

## Related rule books

The KnowledgeFS backend service keeps its own rule book in the knowledge-fs repository under
`openspec/architecture/` (IDs `KFS-…`). A change here that depends on that service's behaviour
cites the `KFS-…` rule next to the `DIFY-…` one.
