# Testing and CI

Scope: how a change anywhere in the repository is verified — backend tests under `api/tests`,
web tests under `web/**/__tests__`, the static gates in `.github/workflows/style.yml`, the guard
scripts in `scripts/`, and what may be committed.

`web/docs/test.md` is the single source of truth for web test policy, `api/README.md` › Testing
and `api/AGENTS.md` for backend tests and commands, `packages/tooling/README.md` for JS/TS static
checks. The rules below are the parts that history shows get broken.

## Rules

### DIFY-TEST-01 — Run every gate locally before pushing, not only the first one that fails

**Rule.** Before pushing, run all gates that apply to the files changed and fix every failure; a
gate listed after a failing one has not been checked yet.

- Backend: `make lint` (ruff format and check, response contract lint, six guards, import
  linter), the guards `make lint` does not run — `scripts/check_no_new_getattr.py`,
  `scripts/check_no_new_controller_sqlalchemy.py`, `scripts/check_no_new_session_mock.py`,
  `scripts/check_no_new_test_doubles.py` (each `uv run --project api python <script>`; without
  `--base-rev` they compare against the merge base with main) — then `make type-check` and
  `make test TARGET_TESTS=<path>`.
- Web and packages: `vp run -w check` from the root, `pnpm -C web type-check`,
  `pnpm -C web i18n:check`, `pnpm -C web lint:browser-spec-policy`, `pnpm -C web lint:tss`,
  `pnpm knip`, `pnpm knip:cycles`, `pnpm knip:production`, then the affected specs with
  `vp test run --project unit|browser <path>`.
- Generated artefacts: DIFY-EXT-05.

**Why.** The Python style job runs its steps in sequence and stops at the first failure: fixing
that one and pushing reveals the next. A formatter-only difference fails CI like a bug does, and
on a branch that deploys it blocks the deploy for everyone.

**Evidence.**

- `33fe3ac7ac3` fix(knowledge-fs): satisfy the repository style guards and cover the agent-access
  backend — "CI's Python Style job stopped at the first guard; the rest were failing behind it."
- `cec42af64f3` fix(knowledge-fs): repair Tidy CI contract checks — pushed without the contract
  comparison having been run.
- `1e46e3ed898` fix(api): pass lint, type check and unit tests on the new dev dependencies
  (#45308).
- `.github/workflows/style.yml` (steps "Run Import Linter" … "Run No New Test Doubles Guard");
  `Makefile` target `lint`.

**Test case.** The CI jobs "Python Style", "Web Static Checks", "TS Common". Gap: no single local
command runs every `scripts/check_no_*.py` guard and reports all failures; `make lint` runs six of
the ten and stops at the first failure. Proposed: a `make guards` target that runs all ten with
`--keep-going` semantics.

### DIFY-TEST-02 — Python tests use real classes and typed fakes that keep the real semantics

**Rule.** New Python tests and code MUST NOT construct `Mock`, `MagicMock` or `SimpleNamespace`,
assign a mock to a session variable, or use spec-based mocks. Use the real model or service
class, an in-memory database session, or a typed fake that implements the port's Protocol and
lives under `api/tests/helpers/`. When the code under test relies on a specific behaviour of the
real system (set-if-absent, key expiry, `after_commit` ordering, a row lock), the fake MUST
implement that behaviour and have its own test asserting it.

**Why.** A mock accepts any call: tests pass while exercising attribute names and call shapes the
real classes do not have, so they cannot catch an authorisation bypass or a race. A fake that
always succeeds lets a concurrency or expiry fix "pass" with the bug still present.

**Evidence.**

- `api/README.md` › Testing — "Test real production behavior with real objects. Do not use mocks,
  `SimpleNamespace`, or other shortcuts that bypass real testing."
- `33fe3ac7ac3` — "Tests use real classes instead of Mock, SimpleNamespace, cast or constructor
  bypasses"; `api/tests/helpers/unit/knowledge_agent.py` gained about 200 lines of typed fakes.
- `e7e8dde32fb` fix(knowledge-fs): group Tidy findings across pages and harden client registration
  limits — the fake Redis gained real expiry bookkeeping together with the fix that depends on it.
- `9dbb3edf631` test(api): verify segment ownership rejection with unbound session (#45148).

**Test case.** `scripts/check_no_new_test_doubles.py`, `scripts/check_no_new_session_mock.py`,
`scripts/check_no_spec_mock.py` (CI "Run No New Test Doubles Guard", "Run No New Session Mock
Guard", "Run No Spec Mock Guard");
`api/tests/unit_tests/services/authorization_server/test_edges.py` ›
`test_the_fake_redis_keeps_nx_and_expiry_semantics`.

### DIFY-TEST-03 — New code and bug fixes arrive with behaviour-level tests, in the mirrored location

**Rule.** A new service, controller or repository arrives with tests whose titles state what a
caller observes (status, refusal, what is and is not written), including the refusals. A bug fix
adds the test that fails without it. Tests written only to execute lines are not accepted.
Backend unit tests mirror the production path (`api/libs/x.py` →
`api/tests/unit_tests/libs/test_x.py`); web component specs live in a sibling `__tests__/`
directory. Every route of a controller is enumerated by a table test so a new route cannot ship
uncovered.

**Why.** Code merged with thin tests is where review later finds the security and concurrency
bugs, and a coverage gate then fails the pull request after the fact. A fix without a
reproducing test comes back.

**Evidence.**

- `api/README.md` › Testing (mirrored layout); `web/docs/test.md` › Testing Mindset, Workflow
  ("For a behavior change or bug fix, establish the failing case first when practical").
- `33fe3ac7ac3` — more than 3 000 lines of behaviour-level tests added in one commit after review
  found a scope bypass, a replay race and a cache-ordering bug in thinly tested code.
- `ed959f8ea50` refactor(api): log console knowledge rate limits through the service session
  (#48554) — moving the quota message to the service preserved the HTTP response but broke the
  Web catalog test, which only read the controller. The test checks both message sources, and
  both the CI path filter and Vitest's changed-file runs track them as inputs.
- `codecov.yml` (per-flag project status, 1 % threshold);
  `.github/workflows/knowledge-fs-ci.yml` › "Enforce Dify KnowledgeFS focused coverage" — an
  example of a per-area coverage gate.

**Test case.** `api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_the_endpoint_table_covers_every_tidy_route`;
`api/tests/unit_tests/controllers/console/workspace/test_network_access_group.py` ›
`test_all_network_access_group_routes_declare_rbac_permission`. Gap: nothing checks that a new
file under `api/services` or `api/repositories` has a test module at the mirrored path.

### DIFY-TEST-04 — Test the interleaving and the refusal, not only the happy path

**Rule.** A fix for a race, a replay or a stale read MUST add a test that interleaves the two
actors at the point of the bug (a hook between the read and the write, a second presentation
before the first commits, two real concurrent callers) and a test of each refusal's observable
result (status, code, what was not written). Cost budgets that protect a guarantee (statements
per request, permission lookups per call, queries per page) are asserted, so an optimisation
cannot remove a check unnoticed.

**Why.** Sequential tests of "do it, then do it again" pass while two simultaneous attempts both
succeed.

**Evidence.**

- `aeb882288dd`, `56b627899eb`, `e7e8dde32fb` — each fix arrives with an interleaving test, now in
  `api/tests/unit_tests/services/authorization_server/test_edges.py`.
- `d7e47538d87` fix: consume OAuth proxy contexts atomically (#46001) — a concurrent-consumption
  test against real Redis.
- `c6a3bdb00d9` fix(workflow): serialize concurrent draft initialization (#47178) — competing
  first saves in a container test.
- `a709c29669e` perf(api): batch segment list child chunks and attachments (#45050) — the query
  count is asserted.
- `fcd2f4eb18` fix(agent): keep replayed tool call IDs stable (#43796) — distinct IDs alone
  left repeated names sharing the last input and result. Replay tests must check each pairing.
- `98d9b11f7b3` chore(agent-v2): sync changes (#38513) let a later thought update replace
  resolved tool attachments with file IDs. `ed5da3d11a9` (#44274) then assumed those entries
  were objects during rendering. Replay both event types in order to verify the attachment survives.
- A Linux reproduction for #47434 showed that resolving an E2E subprocess on `exit` could
  discard its output before the pipes closed. The runner could then poll an empty container ID
  until the middleware readiness deadline. Exercise process exit and pipe closure separately.

**Test case.** `api/tests/e2e_tests/containers/services/plugin/test_oauth_proxy_context.py` ›
`test_oauth_context_can_only_be_consumed_once_concurrently`;
`api/tests/e2e_tests/containers/services/test_workflow_service.py` ›
`test_competing_first_saves_create_one_draft`;
`api/tests/unit_tests/services/authorization_server/test_edges.py` ›
`test_a_concurrent_second_redemption_cannot_slip_between_the_code_and_its_marker`;
`api/tests/unit_tests/repositories/knowledge/test_segment_repository.py` ›
`test_list_segments_query_count_is_bounded_for_hierarchical_documents`;
`api/tests/unit_tests/core/agent/test_fc_agent_runner.py` ›
`test_interleaved_calls_survive_persistence_and_history_replay`.

### DIFY-TEST-05 — Tests are deterministic: no real sleeps, clocks or network

**Rule.** A test MUST NOT wait on wall-clock time: retry delays and sleeps are injected or
patched at the module that owns them, production debounces and polling intervals are driven with
fake timers, and asynchronous UI is awaited through its visible result (`findBy*`,
`expect.element`), never through a fixed sleep, a longer timeout or a broad retry. Tests make no
real network requests and control time zone, locale and randomness.

**Why.** A real sleep makes a suite slow and a timing assumption makes it flaky; flaky tests get
skipped, and a skipped test hides the next real defect (DIFY-TEST-07).

**Evidence.**

- `web/docs/test.md` › Async, Time, and Isolation.
- `9e75f341ab9` fix(api): isolate workflow archive retry sleep in tests (#47339) — the retry
  helper's `sleep` became patchable so tests no longer wait for real delays.
- `8a386378f6b` fix(web): wait for plugin subscription log editors in tests (#47676);
  `9e4cdb3fd3b` fix(web): wait for the workflow detail editor in tests (#47643);
  `05ff2b1913d` fix(web): stabilize lazy CodeEditor and DatasetCard prefetch tests (#47618) —
  synchronous assertions on lazily loaded widgets.

**Test case.** Lint rule `dify/no-module-scope-clock` (`packages/tooling/lint.config.ts`); the
browser project fails a test that logs `console.error` or reaches the real network
(`web/vitest.browser.setup.ts`). Gap: no backend check rejects `time.sleep` in `api/tests`.

### DIFY-TEST-06 — Browser specs get their data from the contract-validated fake API

**Rule.** A `*.browser.spec.tsx` MUST serve API data with `setupFakeApi({ console: { … } })` from
`web/test/fake-api.ts`, so requests run through the real generated client and are validated
against the contract. It MUST NOT `vi.mock('@/service/…')`, stub `fetch`/`XMLHttpRequest`, use
`it.fails` with the fake, or exceed 500 lines. Any other retained mock of an owned path carries
`// boundary: <reason>`, and interactive Dify UI primitives are never mocked.

**Why.** A spec that mocks the service layer tests the component against whatever shape the mock
returns: it keeps passing after the request and response shapes changed.

**Evidence.**

- `web/docs/test.md` › Mock at Real Boundaries, API Data in Browser Specs.
- `854931071ff` test(web): serve browser spec service calls from a contract-validated fake API
  (#46695); `edf20bad2a2` chore(web): guard browser spec ownership policy (#46007).
- `33fe3ac7ac3` — a browser spec that mocked the console service was rejected by the policy check
  in CI and rewritten on the fake API.
- `db206174068` test(web): stub knowledge space detail prefetch in new-rag list browser specs
  (#47640) — the fake fails a test on any request without a handler.

**Test case.** `pnpm -C web lint:browser-spec-policy` (CI "Check Browser spec policy";
`web/scripts/check-browser-spec-policy.ts`).

### DIFY-TEST-07 — A skipped test is temporary: it names its reason and is re-enabled by the fix

**Rule.** A test may be skipped only for an intermittent CI failure that cannot be made
deterministic, with a comment directly above it stating the observed failure, how often it
occurred and the condition for re-enabling. A known product bug stays as `it.fails` (or an
inverted assertion with a `TODO` and issue link when the fake API is used). The change that fixes
the cause re-enables the test in the same commit. A flaky test that reflects a real race in the
product is a product bug to fix, not a test to delete.

**Why.** Behind one of three specs skipped in a single week was a real defect — polling that
never stopped — which the skip would have hidden.

**Evidence.**

- `web/docs/test.md` › Workflow (the `it.skip` / `it.fails` policy).
- `8017daa9f68` test(web): skip browser specs that flake in CI (#46982).
- `cd529ffd1cf` test(web): skip the overview activity retry spec that times out in CI (#47021) →
  `52bdf139649` test(web): re-enable the overview activity retry browser spec (#47104).
- `36d8d26a3b9` test(web): skip flaky knowledge settings save-lock test (#47151) → `9da4a8f3049`
  test(web): restore knowledge settings save lock coverage (#47440).
- `30d7fbbf4cc` fix(web): stop overview snapshot polling once tasks finish and re-enable skipped
  specs (#47127) — the product fix and the re-enabling in one commit.

**Test case.** Gap: Given a spec that contains `it.skip`, `describe.skip` or `it.todo` without a
comment directly above it, Then a lint check fails — extend
`web/scripts/check-browser-spec-policy.ts` or add a rule next to
`dify/require-disable-directive-description`.

### DIFY-TEST-08 — Fix what a check reports; a suppression carries a reason and is temporary

**Rule.** A lint, type or guard finding is fixed in the code. New inline disables, `@ts-expect-error`
and guard ignores are allowed only with a written reason on the same line
(`// eslint-disable-next-line <rule> -- <reason>`, `# guard-ignore: <rule> -- <reason>`);
file-wide disables are not allowed. The suppression baselines (`oxlint-suppressions.json`, the
Git baselines of the `scripts/check_no_new_*.py` guards, the legacy import-linter exceptions)
only shrink: a change MUST NOT add an entry, and removes the entries of the code it touches.

**Why.** A suppression without a reason is never revisited: the baseline grew to hundreds of
entries for rules about stale effects, unreachable controls and state copied in effects, and
each had to be worked off file by file.

**Evidence.**

- `c5bb93173b4` fix(web): eliminate unnecessary inline lint and TS suppressions (#47680);
  `419d41eac2d` fix(web): eliminate all react-hooks/exhaustive-deps suppressions (#47668);
  `5613273ee01` fix(web): eliminate all eslint-react/set-state-in-effect suppressions (#47675);
  `e4f5153090f` fix(web): eliminate all jsx-a11y oxlint suppressions (#47670).
- `docs/BACKEND_ARCHITECTURE.md` › Boundary contracts ("The legacy layering baseline only
  shrinks: never add an exception").
- `scripts/ast_grep_guard.py` (reasoned `guard-ignore`).

**Test case.** Lint rules `dify/require-disable-directive-description` and
`dify/no-file-wide-disable` (`packages/tooling/lint.config.ts`, both `error`); the guards accept
`guard-ignore` only with a reason. Gap: no check fails when `oxlint-suppressions.json` grows.

### DIFY-TEST-09 — Stage files by name; never commit local tool output

**Rule.** Stage with explicit paths, or review `git status` and `git diff --cached --stat` before
committing; `git add -A` / `git add .` is not used. Output of local runs (coverage databases,
target manifests, screenshots, `web/.vitest-browser/`) is never committed; a tool that writes
into the repository root gets its output path moved or ignored first.

**Why.** A 9 MB coverage database and a CI target manifest were committed with a translation
change and had to be removed by a follow-up commit; they remain in that branch's history.

**Evidence.**

- `c00770708c1` feat(tidy): call the feature 内容体检 in Chinese… — the stat shows `cov | Bin 0 ->
  9351168 bytes` and `glue-files | Bin 0 -> 1380 bytes` next to the locale files.
- `617738bc4db` chore: remove local coverage output committed by mistake.

**Test case.** Gap: `.gitignore` ignores `.coverage*`, `htmlcov/` and `coverage.json` but nothing
rejects a new large binary; proposed: a pre-commit or CI check that fails on a new non-text file
over 1 MB outside the asset directories.

### DIFY-TEST-10 — A branch that deploys is gated like main, and is fed from main

**Rule.** Every workflow gate that runs on pull requests to `main` also runs on pushes to a
branch that deploys an environment. A change reaches such a branch by merging `main` after its
pull request passed; a commit made directly on it MUST pass the same local gates
(DIFY-TEST-01) first. Branch names in workflow triggers are checked against the names the deploy
workflows use, and deployment-gate logic is itself tested.

**Why.** A commit that failed only lint on a deployment branch stopped the deploy for everyone
sharing that environment; a trigger that names a branch nobody pushes to silently runs no gate.

**Evidence.**

- `f8763c9580` ci: tag public E2B builds with the Git release and commit — the release
  workflow checked for a tag but did not verify that its commit had reached main.
- `.github/workflows/knowledge-fs-ci.yml` — triggers on `main` and on a deployment branch; its
  coverage step notes "Mainline syncs are already gated on main; cover deployment-branch changes
  made after the newest sync instead of the merged diff."
- Review finding on PR #45514: a lint-only failure on a deployment branch blocked a deploy (no
  dedicated commit).

**Test case.** `.github/scripts/tests/test_e2b_release.py` checks main ancestry and comparison
failures before template publishing. `node --test .github/scripts/knowledge-deploy-gates.test.cjs` (job step "Test
deployment revision gates"). Gap: the deployment branch is spelled `deploy/konwledge` in the
workflow triggers; a correctly spelled branch would run no gate. Proposed: a test that compares
the branch names in `on.push.branches` with those in the `deploy-*.yml` workflows.

### DIFY-TEST-11 — A test names the behaviour it verifies; a document never names a test

**Rule.** The link between a specified scenario and its test MUST be written in the test, as a
`spec: <capability>/<scenario-slug>` comment directly above it, and MUST be checked by a gate.
A specification, README or review note MUST NOT list test files or test titles as the proof of a
behaviour. What is knowingly unverified is listed explicitly, with a reason, in the capability's
`coverage-gaps.md`; a generated report is produced on demand and is not committed.

**Why.** A hand-written table of "scenario → test" is correct only on the day it is written.
Tests are renamed, merged into table-driven cases or deleted, the table still says "covered", and
a reader trusts a guarantee that no longer exists.

**Evidence.**

- The first version of the knowledge-base specs kept a hand-written `verification.md` per
  capability. When the references were converted to `spec:` comments, 25 of the tests it cited
  could not be found in the repository: several had been folded into the table-driven
  `test_route_behaves_as_recorded` in `api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py`,
  others did not exist under the cited name. Nothing had reported it.
- `scripts/check_openspec_coverage.py` and `openspec/README.md` › "How a scenario is verified".

**Test case.** `python scripts/check_openspec_coverage.py` (workflow `openspec-coverage.yml`);
`api/tests/e2e_tests/contracts/commands/test_check_openspec_coverage.py` ›
`test_a_reference_to_a_renamed_scenario_fails`,
`test_a_scenario_without_a_test_or_a_gap_entry_fails`,
`test_a_stale_or_invalid_gap_entry_fails`. Gap: the check proves that a test claims a scenario,
not that its assertions cover it.
