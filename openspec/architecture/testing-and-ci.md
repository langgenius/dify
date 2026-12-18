# Backend testing and CI

Scope: how backend (`api/`) changes and OpenSpec-covered capabilities are verified — backend tests
under `api/tests`, backend static gates in `.github/workflows/style.yml`, the guard scripts in
`scripts/`, deployment branch gates, and OpenSpec scenario links.

`api/README.md` › Testing and `api/AGENTS.md` own backend test commands and conventions. Web and
Dify UI testing and static-check policies are owned by `web/docs/test.md`, `web/docs/lint.md`,
`packages/dify-ui/AGENTS.md`, and `packages/tooling/README.md` and are intentionally excluded from
this file.

## Rules

### DIFY-TEST-01 — Run every backend gate locally before pushing, not only the first one that fails

**Rule.** Before pushing backend changes, run all applicable gates and fix every failure; a gate
listed after a failing one has not been checked yet.

- Backend: `make lint` (ruff format and check, response contract lint, six guards, import
  linter), the guards `make lint` does not run — `scripts/check_no_new_getattr.py`,
  `scripts/check_no_new_controller_sqlalchemy.py`, `scripts/check_no_new_session_mock.py`,
  `scripts/check_no_new_test_doubles.py` (each `uv run --project api python <script>`; without
  `--base-rev` they compare against the merge base with main) — then `make type-check` and
  `make test TARGET_TESTS=<path>`.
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

**Test case.** The CI job "Python Style". Gap: no single local command runs every
`scripts/check_no_*.py` guard and reports all failures; `make lint` runs six of the ten and stops
at the first failure. Proposed: a `make guards` target that runs all ten with `--keep-going`
semantics.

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
`api/tests/unit_tests/libs/test_x.py`). Every route of a controller is enumerated by a table test
so a new route cannot ship uncovered.

**Why.** Code merged with thin tests is where review later finds the security and concurrency
bugs, and a coverage gate then fails the pull request after the fact. A fix without a
reproducing test comes back.

**Evidence.**

- `api/README.md` › Testing (mirrored layout).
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

**Rule.** A backend test MUST NOT wait on wall-clock time: retry delays and sleeps are injected or
patched at the module that owns them, never waited on with real sleeps. Tests make no real
network requests and control time zone, locale and randomness.

**Why.** A real sleep makes a suite slow and a timing assumption makes it flaky; flaky tests get
skipped, and a skipped test hides the next real defect.

**Evidence.**

- `9e75f341ab9` fix(api): isolate workflow archive retry sleep in tests (#47339) — the retry
  helper's `sleep` became patchable so tests no longer wait for real delays.

**Test case.** Gap: no backend check rejects `time.sleep` in `api/tests`.

### DIFY-TEST-08 — Fix what a guard reports; a suppression carries a reason and is temporary

**Rule.** A backend lint, type or guard finding is fixed in the code. New guard ignores are
allowed only with a written reason on the same line (`# guard-ignore: <rule> -- <reason>`). The
suppression baselines (the Git baselines of the `scripts/check_no_new_*.py` guards, the legacy
import-linter exceptions) only shrink: a change MUST NOT add an entry, and removes the entries of
the code it touches.

**Why.** A suppression without a reason is never revisited, letting the legacy baseline grow until
guards stop protecting new code.

**Evidence.**

- `docs/BACKEND_ARCHITECTURE.md` › Boundary contracts ("The legacy layering baseline only
  shrinks: never add an exception").
- `scripts/ast_grep_guard.py` (reasoned `guard-ignore`).

**Test case.** The guards in `scripts/check_no_new_*.py` accept `guard-ignore` only with a reason.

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
