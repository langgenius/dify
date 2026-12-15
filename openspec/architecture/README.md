# Architecture and code-convention rules

This rule book covers the backend, agent runtime, web application, shared packages, CLI,
SDKs, deployment and CI. Choose rules by the boundary a change crosses. A feature named in
the evidence is one place the rule has mattered.

## How a lesson becomes a rule

1. **Follow the change through to the current implementation.** For a fix, identify the
   failure and the condition that would have prevented it. For an optimisation, identify
   what work was removed and what result must stay equivalent. For a feature, identify the
   invariant that a second implementation would have to preserve.
2. **Check the outcome.** Read the patch and its tests, then look for follow-up fixes,
   reversions and the convention in force today. An open or declined proposal can raise a
   question. Only adopted code or an existing repository convention establishes the answer.
   If a later fix preserves a speedup but restores an invariant, cite the pair together.
   Name the part that survived and the behaviour that had to be restored. A backport and
   its original change count as one example.
3. **Keep one owner.** Add evidence to an existing rule when the same review check would
   catch both cases. Add an ID only for a distinct check that transfers across features.
   Cite the source of the mechanism, such as a scoped `AGENTS.md`, a guide in `docs/` or
   `web/docs/`, an import contract, a lint rule, a guard in `scripts/` or a CI workflow.
   Product behaviour belongs in [the capability specs](../specs/).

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
- Verify the hash and subject with `git show -s --format='%h %s' <hash>`, include the PR
  number when available and check the named test or guard in the current tree. Use the
  integrated commit on `origin/main`. The granular commits behind `d80a16f715c` (#45514)
  are on `origin/codex/tidy-v1`.
- A rule whose test case starts with or contains "Gap:" is itself a finding: the next change in
  that area should close it.

## Index

| Topic                                                                 | Prefix      | Rules | What to check                                                                                                                   |
| --------------------------------------------------------------------- | ----------- | ----: | ------------------------------------------------------------------------------------------------------------------------------- |
| [Backend layering and typing](backend-layering-and-typing.md)         | `DIFY-ARCH` |    12 | Import direction, domain decisions, transaction boundaries between layers, types, time and persisted formats                    |
| [Data access and concurrency](data-access-and-concurrency.md)         | `DIFY-DATA` |    21 | Ownership, transactions, paging and query cost, migrations, caches, cleanup, leases, delivery and resumption                    |
| [Security and authorisation](security-and-authorization.md)           | `DIFY-SEC`  |    16 | Access checks, identity, credentials, callbacks, file grants, input and output safety, delegated audit records                  |
| [External services and contracts](external-services-and-contracts.md) | `DIFY-EXT`  |    12 | Typed clients, failures, generated schemas, deadlines, streams, retries, compatibility, batch identity and portable references  |
| [Deployment and runtime](deployment-and-runtime.md)                   | `DIFY-OPS`  |     9 | Effective configuration, readiness, storage, workers, shutdown, quotas, usage, tracing and memory                               |
| [Web data and state](web-data-and-state.md)                           | `DIFY-WEB`  |    19 | Requests, cache policy, derived state, polling, navigation, late responses, prefetch, streaming, replay and graph references    |
| [Web components and internationalisation](web-components-and-i18n.md) | `DIFY-UI`   |    17 | Forms, focus, composition, translations, layout, keyboard events, resource cleanup, hydration, rendering cost and mixed content |
| [Testing and CI](testing-and-ci.md)                                   | `DIFY-TEST` |    14 | Coverage, behavioural checks, isolation, deterministic execution, test selection, suppressions and release provenance           |

### Changes that cross topics

- **A retry after a lost response.** Check whether the remote action can be replayed
  (DIFY-EXT-09), whether this attempt still owns the result (DIFY-DATA-18) and which
  reservations and charges survive it (DIFY-OPS-06, DIFY-OPS-07).
- **A cached list.** Check the owner predicate (DIFY-DATA-01), cache identity and invalidation
  (DIFY-DATA-15), the effect of a late response on a different view (DIFY-WEB-14) and which
  selections survive a page change (DIFY-WEB-04).
- **A faster query.** Check which records qualify (DIFY-DATA-01), which page and order
  the caller receives (DIFY-DATA-08), and what is loaded (DIFY-DATA-09). Test the result
  and the amount of work separately (DIFY-TEST-04).
- **A replacement parser.** Check the input budget and the information available to the
  reader (DIFY-OPS-09). Compare output and metadata on inputs that the new reader might
  coerce or skip (DIFY-TEST-04).
- **A new process or image.** Verify which build inputs survive into the final artefact
  and which settings select each service (DIFY-OPS-01). Check what the process can read
  after the original writer exits (DIFY-OPS-03).
- **A scheduled batch.** Check when a claim can be retried (DIFY-DATA-04), how publication
  consumes worker resources (DIFY-OPS-04) and what limits simultaneous execution
  (DIFY-DATA-19). If a shared lookup fails, check whether fallback multiplies requests to
  the same unavailable dependency (DIFY-EXT-06).
- **A format change.** Separate compatibility on the wire (DIFY-EXT-10), the meaning of a
  saved value (DIFY-ARCH-12) and restart behaviour during conversion (DIFY-DATA-16).

## Workflow obligations

1. **A change cites the rules it relies on.** List the applicable IDs in the design section
   of the pull request description (see [Workflow](../README.md#workflow)). For example, a
   new token endpoint might depend on DIFY-SEC-01, DIFY-SEC-05 and DIFY-DATA-05. The reviewer
   checks the diff against those rules. Name any exception and explain the reason.
2. **A bug fix teaches something.** A fix either adds an evidence line (hash, subject, what was
   wrong) to the rule it broke, or adds a new rule with the next free number in the topic. A fix
   that does neither says why in its description ("typo, no rule applies"). A fix that closes a
   "Gap:" replaces the gap with the check it added.

## Known gaps

Selected gaps in the current checks. Each rule lists its own remaining cases.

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
- **Cancellation can arrive between buffered events.** The CLI stream reader can deliver a second
  event after cancellation when both arrive in the same read (DIFY-EXT-08).
- **A rolled-back claim can be delivered again.** The scheduler covers rejected publication.
  Add the case where publication succeeds and the database commit fails (DIFY-DATA-04).
- **Startup checks need failure cases.** Exercise an unsuccessful authenticated probe
  (DIFY-OPS-02) and a partially initialised set of volumes (DIFY-OPS-03).
- **Selective web CI needs a regression test** for inputs outside the import graph and
  coverage uploads on partial runs (DIFY-TEST-13).
- **Shared test doubles can retain behaviour.** After resetting a method, check both its
  call history and the result seen by the next case in the same process (DIFY-TEST-12).
- **Large binaries can be committed**; nothing rejects a new non-text file over a size limit
  (DIFY-TEST-09).
- **Deployment trigger coverage is partial.** Compare CI push triggers with deployment
  branches and test a failed change detector on the skip path (DIFY-TEST-10).

## Related rule books

The KnowledgeFS backend service keeps its own rule book in the knowledge-fs repository under
`openspec/architecture/` (IDs `KFS-…`). A change here that depends on that service's behaviour
cites the `KFS-…` rule next to the `DIFY-…` one.
