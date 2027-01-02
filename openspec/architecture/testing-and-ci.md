# Backend testing and CI

Scope: how backend (`api/`) changes and OpenSpec-covered capabilities are verified — backend tests
under `api/tests`, backend static gates in `.github/workflows/style.yml`, the guard scripts in
`scripts/`, deployment branch gates, and OpenSpec scenario links.

See [backend testing](../../api/README.md#testing),
[backend commands](../../api/AGENTS.md#commands),
[import boundaries](../../docs/BACKEND_ARCHITECTURE.md#boundary-contracts) and
[scenario verification](../README.md#how-a-scenario-is-verified).

## Rules

### DIFY-TEST-01 — Run every backend gate locally before pushing, not only the first one that fails

**Rule.** Before pushing backend changes, run all applicable gates and fix every failure; a gate
listed after a failing one has not been checked yet.

- Backend: `make lint` (ruff format and check, response contract lint, six guards, import
  linter), `make guards` (all 12 `scripts/check_no_*.py` guards in one pass, reporting every
  failure; this includes the six `make lint` skips — `check_no_new_getattr.py`,
  `check_no_new_controller_sqlalchemy.py`, `check_no_new_session_mock.py`,
  `check_no_new_global_db_session.py`, `check_no_new_in_function_type_adapter.py`, and
  `check_no_new_test_doubles.py`), then `make type-check` and
  `make test TARGET_TESTS=<path>`.
- `make guards` checks committed changes against `GUARD_BASE_REV` or the merge base with
  `upstream/main`, `origin/main`, or `main`; set `STAGED=1` to inspect staged changes instead.
- Generated artefacts: DIFY-EXT-05.

**Why.** The Python style job runs its steps in sequence and stops at the first failure: fixing
that one and pushing reveals the next. A formatter-only difference fails CI like a bug does, and
on a branch that deploys it blocks the deploy for everyone.

**Test case.** The CI job "Python Style" runs every guard separately. `make guards` and its
runner are covered by `api/tests/e2e_tests/contracts/commands/test_run_guards.py`, which also
keeps the runner's guard list aligned with that job.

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

**Test case.** Gap: no backend check rejects `time.sleep` in `api/tests`.

### DIFY-TEST-08 — Fix what a guard reports; a suppression carries a reason and is temporary

**Rule.** A backend lint, type or guard finding is fixed in the code. New guard ignores are
allowed only with a written reason on the same line (`# guard-ignore: <rule> -- <reason>`). The
suppression baselines (the Git baselines of the `scripts/check_no_new_*.py` guards, the legacy
import-linter exceptions) only shrink: a change MUST NOT add an entry, and removes the entries of
the code it touches.

**Why.** A suppression without a reason is never revisited, letting the legacy baseline grow until
guards stop protecting new code.

**Test case.** The guards in `scripts/check_no_new_*.py` accept `guard-ignore` only with a reason.

### DIFY-TEST-10 — A branch that deploys is gated like main, and is fed from main

**Rule.** Every workflow gate that runs on pull requests to `main` also runs on pushes to a
branch that deploys an environment. A change reaches such a branch by merging `main` after its
pull request passed; a commit made directly on it MUST pass the same local gates
(DIFY-TEST-01) first. Branch names in workflow triggers are checked against the names the deploy
workflows use, and deployment-gate logic is itself tested.

**Why.** A commit that failed only lint on a deployment branch stopped the deploy for everyone
sharing that environment; a trigger that names a branch nobody pushes to silently runs no gate.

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

**Test case.** `python scripts/check_openspec_coverage.py` (workflow `openspec-coverage.yml`);
`api/tests/e2e_tests/contracts/commands/test_check_openspec_coverage.py` ›
`test_a_reference_to_a_renamed_scenario_fails`,
`test_a_scenario_without_a_test_or_a_gap_entry_fails`,
`test_a_stale_or_invalid_gap_entry_fails`. Gap: the check proves that a test claims a scenario,
not that its assertions cover it.
