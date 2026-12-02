# Testing and CI

Scope: how changes to the Agent Knowledge Base feature are verified — tests under
`api/tests/unit_tests/{services,controllers}/…/knowledge_fs`, `…/knowledge_agent`,
`api/tests/helpers/unit/knowledge_agent.py`, `web/features/new-rag/**/__tests__`, and the gates in
`.github/workflows/style.yml`, `.github/workflows/knowledge-fs-ci.yml`, `scripts/check_no_*.py`,
`web/scripts/check-browser-spec-policy.ts` and `codecov.yml`.

`web/docs/test.md` is the single source of truth for web test policy and `api/AGENTS.md` for
backend commands; the rules here are the ones this feature has broken.

## Rules

### DKB-TEST-01 — Run every gate locally before pushing, not only the first one that fails

**Rule.** Before a push that touches this feature, run all of the following and fix every
failure; a gate listed after a failing one has not been checked yet.

- Python style job, in CI order: `uv run --directory api --dev lint-imports`;
  `uv run --project api --dev python api/dev/lint_response_contracts.py --fail-on-mismatch`;
  the guards `scripts/check_no_new_getattr.py`, `check_no_new_controller_sqlalchemy.py`,
  `check_no_new_session_mock.py`, `check_no_spec_mock.py`, `check_no_new_base_model.py`,
  `check_no_new_cast.py`, `check_no_new_deployment_edition.py`,
  `check_no_new_constructor_bypass.py`, `check_no_new_multi_string_literal.py`,
  `check_no_new_test_doubles.py` (each `uv run --project api python scripts/<name>`; without
  `--base-rev` they compare against the merge base with main); `make type-check-core`.
- `make lint` (ruff format and check) — a formatter-only difference fails CI like a bug does.
- KnowledgeFS job: `uv run --project api python api/dev/generate_knowledge_fs_contract.py --check`
  and the feature's unit tests.
- Web static checks: `pnpm -C web i18n:check`, `pnpm -C web lint:browser-spec-policy`,
  `pnpm -C web lint:tss`, `pnpm -C web type-check`, and `pnpm knip`, `pnpm knip:cycles`,
  `pnpm knip:production` from the repository root; then the affected specs with
  `vp test run --project unit|browser <path>`.

**Why.** The Python style job runs its steps in sequence and stops at the first failure. Fixing
that one and pushing revealed the next; the feature needed a whole commit to clear guards that
had been failing behind the first, after review had finished.

**Evidence.**
- `33fe3ac7ac3` fix(knowledge-fs): satisfy the repository style guards and cover the agent-access
  backend — "CI's Python Style job stopped at the first guard; the rest were failing behind it."
- `cec42af64f3` fix(knowledge-fs): repair Tidy CI contract checks — the first Tidy commit was
  pushed without the contract comparison having been run.
- Review finding (PR #45514): a lint-only failure on the deployment branch blocked a deploy
  (see DKB-TEST-09); no separate commit records it.
- `.github/workflows/style.yml` (steps "Run Import Linter" … "Run No New Test Doubles Guard").

**Test case.** The CI jobs themselves ("Python Style", "Web Static Checks", "Run KnowledgeFS
quality and contract gates"). Gap: there is no single local command that runs every guard and
reports all failures — add a `make` target that runs the `scripts/check_no_*.py` guards without
stopping at the first failure.

### DKB-TEST-02 — Python tests use real classes and typed fakes, not Mock, MagicMock or SimpleNamespace

**Rule.** New Python tests and code MUST NOT construct `Mock`, `MagicMock` or `SimpleNamespace`,
MUST NOT assign a mock to a session variable, and MUST NOT use spec-based mocks. Use the real
model or service class, an in-memory database session, or a typed fake that implements the port's
Protocol and lives in `api/tests/helpers/unit/` (`knowledge_agent.py` holds the fake Redis, the
space port and the recording facade). A fake is shared when two test modules need it.

**Why.** A mock accepts any call: tests of the agent-access service passed while exercising
attribute names and call shapes the real classes do not have, so they could not catch the scope
bypass or the rotation race. The guards reject such code regardless.

**Evidence.**
- `33fe3ac7ac3` — "Tests use real classes instead of Mock, SimpleNamespace, cast or constructor
  bypasses"; `api/tests/helpers/unit/knowledge_agent.py` grew by about 200 lines of typed fakes.

**Test case.** `uv run --project api python scripts/check_no_new_test_doubles.py`,
`scripts/check_no_new_session_mock.py`, `scripts/check_no_spec_mock.py` (CI: "Run No New Test
Doubles Guard", "Run No New Session Mock Guard", "Run No Spec Mock Guard").

### DKB-TEST-03 — A fake is tested for the semantics the code under test relies on

**Rule.** When production code depends on a specific behaviour of an external system (Redis
`SET NX EX`, TTL of a key, `after_commit` ordering, a row lock), the fake that stands in for it
MUST implement that behaviour and MUST have its own test asserting it. A fake that always
succeeds does not count as evidence for a concurrency or expiry fix.

**Why.** The rate-limit fix depends on "the counter is created with its expiry atomically" and
the replay fix on "set-if-absent": a fake Redis whose `set` ignored `nx` or `ex` would have let
both tests pass with the bug still present.

**Evidence.**
- `e7e8dde32fb` fix(knowledge-fs): group Tidy findings across pages and harden client registration
  limits — the fake Redis in `helpers/unit/knowledge_agent.py` gained Redis's expiry bookkeeping
  together with the fix ("a key that is deleted loses its expiry, `INCR` on a missing key creates
  it without one, and `EXPIRE` only applies to keys that exist").

**Test case.** `api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_the_fake_redis_keeps_nx_and_expiry_semantics`,
`test_a_concurrent_second_redemption_cannot_slip_between_the_code_and_its_marker`.

### DKB-TEST-04 — New backend code ships with behaviour-level tests, and coverage is a gate

**Rule.** A new service, controller or repository of this feature MUST arrive with tests that
state behaviour in their titles (what a caller observes: status, refusal, what is and is not
written), including the refusals. Tests written only to execute lines are not accepted. The
KnowledgeFS job enforces 90 % statement-and-branch coverage on the feature's modules and 90 %
changed-line coverage on the listed glue files (`api/dev/check_knowledge_fs_coverage.py
--minimum 90 --glue-minimum 90`); codecov reports per-flag project coverage (`api`, `web`) with a
1 % threshold. Every route is enumerated by a table test so a new route cannot ship uncovered.

**Why.** The agent-access backend and the Tidy controller were merged into the branch with thin
tests; review found a scope bypass, a replay race and a cache-ordering bug in exactly that code,
and the coverage gate then failed the PR.

**Evidence.**
- `33fe3ac7ac3` — "The agent-access services and controllers and the Tidy console controller are
  covered by behaviour-level tests" (more than 3 000 lines of tests in one commit, after the
  fact).
- `.github/workflows/knowledge-fs-ci.yml` › "Enforce Dify KnowledgeFS focused coverage".

**Test case.** `api/dev/check_knowledge_fs_coverage.py` in the KnowledgeFS job;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_the_endpoint_table_covers_every_tidy_route`. Gap (hazard): the job selects production and
test files by the substring `knowledge_fs` and its path filter has no `knowledge_agent` entry, so
`api/services/knowledge_agent/**`, `api/controllers/mcp/knowledge_agent.py` and their tests are
outside the focused gate — add those paths to the filter, the production targets and the test
targets.

### DKB-TEST-05 — Browser specs get their data from the fake API

**Rule.** A `*.browser.spec.tsx` MUST serve API data with `setupFakeApi({ console: { … } })` from
`web/test/fake-api.ts`, so requests run through the real generated client and are validated
against the contract. It MUST NOT `vi.mock('@/service/…')`, stub `fetch`/`XMLHttpRequest`, use
`it.fails` with the fake, or exceed 500 lines. Any other retained mock of an owned path carries
`// boundary: <reason>`.

**Why.** A spec that mocks the console service tests the component against whatever shape the
mock returns: the Tidy browser spec kept passing while the request and response shapes it assumed
had changed, and the policy check rejected it in CI.

**Evidence.**
- `33fe3ac7ac3` — "The Tidy browser spec serves data through the fake API instead of mocking the
  console service" (`tidy/__tests__/page.browser.spec.tsx`).
- `854931071ff` test(web): serve browser spec service calls from a contract-validated fake API
  (#46695) — the migration of the feature's existing browser specs and the policy text in
  `web/docs/test.md`.
- `db206174068` test(web): stub knowledge space detail prefetch in new-rag list browser specs
  (#47640) — a new prefetch broke specs whose fake did not answer it: the fake fails a test on
  any request without a handler.

**Test case.** `pnpm -C web lint:browser-spec-policy` (CI: "Check Browser spec policy";
`web/scripts/check-browser-spec-policy.ts` reports `service-mock`, `raw-network-stub`,
`oversized-spec`, `expected-failure-with-fake-api`, `missing-boundary-comment`).

### DKB-TEST-06 — The contract pin, the generated contracts and the generated i18n types are checked, so regenerate them

**Rule.** A change that touches DTOs, the upstream pin or locale files MUST leave these checks
green: `generate_knowledge_fs_contract.py --check` (DKB-PROXY-04), the console contract
generation (DKB-PROXY-09), and `pnpm -C web i18n:check` with a regenerated
`web/i18n/resources.generated.d.ts` (DKB-UI-09). Generated files are produced by their
generator, in the same commit as their input.

**Why.** Each of the three has failed this feature's CI after the code was otherwise ready: a
stale type-difference file, a lock that lagged the upstream commit, locale keys without generated
types.

**Evidence.**
- `cec42af64f3` fix(knowledge-fs): repair Tidy CI contract checks.
- `1e3f770acea` chore(knowledge-fs): pin the KnowledgeFS contract to e4a4b36 — a commit that
  exists only to bring the pin back in step.
- `c00770708c1`, `e7e8dde32fb` — `resources.generated.d.ts` changes in every commit that changes
  copy.

**Test case.** KnowledgeFS job "Verify pinned KnowledgeFS contract"; Web Static Checks "Check
generated i18n types"; `api/tests/unit_tests/dev/test_generate_knowledge_fs_contract.py` ›
`test_contract_cli_updates_checks_and_detects_openapi_drift`.

### DKB-TEST-07 — Stage files by name; never commit local tool output

**Rule.** Stage with explicit paths (or review `git status` and `git diff --cached --stat`
before committing). `git add -A` / `git add .` is not used in this repository's feature work.
Output of local runs (coverage databases, target manifests, screenshots, `web/.vitest-browser/`)
is never committed; a tool that writes into the repository root gets its output path moved or
ignored first.

**Why.** A 9 MB coverage database (`cov`) and a CI target manifest (`glue-files`) were committed
with a translation change and had to be removed by a follow-up commit; they remain in the
branch's history.

**Evidence.**
- `c00770708c1` feat(tidy): call the feature 内容体检 in Chinese… — stat shows `cov | Bin 0 ->
  9351168 bytes` and `glue-files | Bin 0 -> 1380 bytes` next to the locale files.
- `617738bc4db` chore: remove local coverage output committed by mistake.

**Test case.** Gap (hazard): `.gitignore` ignores `.coverage*`, `htmlcov/` and `coverage.json`
but not `cov` or `glue-files`, the names the local reproduction of the KnowledgeFS coverage step
writes — add them, or run that step with `COVERAGE_FILE` and the manifest directory outside the
repository as CI does (`${RUNNER_TEMP}`). A pre-commit size check (reject new binary files over
1 MB) would catch the general case.

### DKB-TEST-08 — A skipped test is temporary: it names its reason and is re-enabled by the fix

**Rule.** A test may be skipped only for flakiness that blocks unrelated work, with a comment
naming the cause or issue. The change that fixes the cause re-enables it in the same commit. A
flaky test that reflects a real race in the product (polling that never stops, a save lock) is a
product bug to fix, not a test to delete.

**Why.** Three specs of this feature were skipped in one week; behind one of them was a real
defect — the overview kept polling after tasks finished — that the skip would have hidden.

**Evidence.**
- `8017daa9f68` test(web): skip browser specs that flake in CI (#46982) (sources
  `edit-metadata.browser.spec.tsx`).
- `cd529ffd1cf` test(web): skip the overview activity retry spec that times out in CI (#47021) →
  `52bdf139649` test(web): re-enable the overview activity retry browser spec (#47104).
- `36d8d26a3b9` test(web): skip flaky knowledge settings save-lock test (#47151) → `9da4a8f3049`
  test(web): restore knowledge settings save lock coverage (#47440).
- `30d7fbbf4cc` fix(web): stop overview snapshot polling once tasks finish and re-enable skipped
  specs (#47127) — the product fix and the re-enabling in one commit.

**Test case.** Gap: Given `web/features/new-rag/**/__tests__`, When a spec contains `it.skip`,
`describe.skip` or `it.todo` without an adjacent comment that links an issue, Then a lint check
fails.

### DKB-TEST-09 — The deployment branch is gated like main, and is fed from main

**Rule.** The KnowledgeFS job runs on pull requests and pushes to `main` and on pushes to the
deployment branch (`deploy/konwledge`, spelled as in the workflow). A change reaches the
deployment branch by merging `main` after its PR passed; a commit made directly on the
deployment branch MUST pass the same local gate (DKB-TEST-01) first, because there its coverage
is measured against the newest mainline merge and nothing has reviewed it. Deployment-gate logic
is itself tested (`.github/scripts/knowledge-deploy-gates.test.cjs`).

**Why.** A commit that failed only lint on the deployment branch stopped the deploy for everyone
sharing that environment; the same change would have been caught by the PR checks on main.

**Evidence.**
- Review finding (PR #45514): "a lint-only failure broke a deploy" — no dedicated commit.
- `.github/workflows/knowledge-fs-ci.yml` — triggers `push: branches: ['main',
  'deploy/konwledge']`; the coverage step's comment: "Mainline syncs are already gated on main;
  cover deployment-branch changes made after the newest sync instead of the merged diff."

**Test case.** `node --test .github/scripts/knowledge-deploy-gates.test.cjs` (KnowledgeFS job:
"Test deployment revision gates"). Gap (hazard): the branch name is a typo kept for
compatibility; a branch named `deploy/knowledge` would run no KnowledgeFS gate. Add a test or a
comment in the workflow that pins the spelling to the name the deploy workflow actually uses.

### DKB-TEST-10 — Test the concurrency and the refusal, not only the happy path

**Rule.** A fix for a race, a replay or a stale read MUST add a test that interleaves the two
actors at the point of the bug (a hook between the read and the write, a second presentation
before the first commits) and a test of each refusal's observable result (status, code, what was
not written). Security-relevant cost budgets are asserted too (statements and permission lookups
per tool call), so an optimisation cannot remove a check unnoticed and a new check cannot be
"fixed" by caching.

**Why.** Sequential tests of "redeem, then redeem again" passed while two simultaneous
redemptions both succeeded; the same was true of the rotation and the grant-update races.

**Evidence.**
- `aeb882288dd`, `56b627899eb`, `e7e8dde32fb` — each fix arrives with an interleaving test in
  `test_access_edges.py`.

**Test case.** `test_access_edges.py` ›
`test_a_concurrent_second_redemption_cannot_slip_between_the_code_and_its_marker`,
`test_a_connection_revoked_while_its_bases_are_being_checked_is_not_written_to`,
`test_the_old_bearer_leaves_the_cache_only_after_the_rotation_is_committed`;
`api/tests/unit_tests/controllers/mcp/test_knowledge_agent.py` ›
`test_a_tool_call_costs_two_statements_and_two_permission_lookups`;
`api/tests/unit_tests/services/knowledge_agent/test_access_refusals.py` (one test per refusal).
