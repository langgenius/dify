# Testing and continuous integration

Use these rules to decide what a test proves, which checks must run and which revision can ship.

## Rules

<a name="dify-test-01"></a>

### DIFY-TEST-01 — Run every applicable check and preserve each failure

**Rule.** Changes MUST pass the checks for every affected module. Run the applicable local
checks before pushing and verify the remaining checks in CI. A wrapper must report a failed
step even if a later step succeeds. Rerun the full affected set after fixing an early failure.

**Why.** A script can stop before reaching a checker or return the status of its last command.
Both can leave an entire module unchecked.

**Evidence.** [4cc3f6045b7] added dependency checks to the local lint target. [ae6319f7576]
extended type checking across packages that a single application check missed.

**Check.** Introduce independent violations in two modules. Fix the first one and confirm the
second still fails the normal entry point. Verify the clean run covers both modules.

<a name="dify-test-02"></a>

### DIFY-TEST-02 — Make test doubles preserve the behaviour under test

**Rule.** Tests MUST exercise the real implementation of the decision they claim to verify.
Use real value objects and validators. At an external boundary, use a fake that implements
the interface and preserves relevant ordering, errors and state transitions. Confirm that
the fixture works with a valid input before testing a rejection.

**Why.** An incomplete fixture can fail validation for every input. A test expecting any
validation error will then pass even after the intended check disappears.

**Evidence.** [0682a1b68bc] supplied a missing mandatory field so the test could isolate
the invalid value. [8197cb65038] corrected a rejection invented by a mock.

**Check.** Run a valid request, then change only the field under test. Assert the specific
reason for rejection and verify that the downstream operation never ran.

<a name="dify-test-03"></a>

### DIFY-TEST-03 — Test the observable outcome at the boundary that owns it

**Rule.** New behaviour MUST have tests for success and meaningful refusals. A bug fix must
include a case that fails on the original defect. Exercise routing, validation and encoding
through the registered interface when they affect the result. Verify durable effects by
reading the affected resource again.

**Why.** Calling a handler directly bypasses routing. A success notification can also appear
before a write fails or after a different record changed.

**Evidence.** [d956b919a07] exposed invalid paths by running requests through the router.
[06482af260b] paired visible state with a separate read of the saved setting.

**Check.** Change one of two similar records, reload both and compare their values. Repeat
without permission and assert the refusal and the unchanged state of both records.

<a name="dify-test-04"></a>

### DIFY-TEST-04 — Reproduce the failure and check the guarantees a change must preserve

**Rule.** A regression test MUST make the failure condition observable. For a race, control
the order of the competing events and check both outcomes. For an optimisation, measure
the work saved and compare the complete result, including order and identity.

**Why.** Serial calls can hide a race. A smaller query count can hide an omitted record
or a reversed page.

**Evidence.** [284707c3a82] removed a count query by reading one extra row. [126202648f5]
restored the output order while keeping the cheaper query.

**Check.** Compare ordered results and statement counts for an empty page, an exact page and
one extra row. For a concurrent update, pause two callers after the same read. Allow one to
commit and verify the loser cannot overwrite it.

<a name="dify-test-05"></a>

### DIFY-TEST-05 — Control time and wait for the event that proves completion

**Rule.** Time-sensitive tests MUST use one controllable clock for setup and execution.
Control retry delays and external responses in isolated tests. When exercising real
asynchronous work, wait for an observable condition with a deadline and report the last
observed state on timeout.

**Why.** Fixed sleeps assume a particular machine speed. Two independent clocks can place
the same fixture on opposite sides of an expiry boundary.

**Evidence.** [7958d72f891] derived expiry from the shared fixture clock. [2a1211baa5d]
fixed an archive timestamp so identical inputs produced identical bytes.

**Check.** Run immediately before, at and after expiry by advancing the clock. Delay a
response until the assertion is ready and verify that only the response unblocks the test.

<a name="dify-test-06"></a>

### DIFY-TEST-06 — Validate browser test traffic against the service contract

**Rule.** Isolated browser tests MUST exercise the production request builder and response
decoder. Substitute the service at the network boundary, validate requests and responses
against the contract and fail on unexpected traffic. Match concurrent requests by their
distinguishing inputs.

**Why.** Replacing a client method can hide an invalid request or let the browser consume a
response the service could never send. A catch-all handler can also hide duplicate writes.

**Evidence.** [854931071ff] introduced contract validation for browser fixtures.
[db206174068] made an additional background read explicit in the test setup.

**Check.** Hold a write pending and submit again. Count requests before releasing the reply.
Change a required response field to an invalid type and confirm the fixture rejects it.

<a name="dify-test-07"></a>

### DIFY-TEST-07 — Give every skipped test a reason and a condition for restoring it

**Rule.** A temporary skip MUST identify the failure, the work needed to restore coverage
and who will follow it up. Preserve the assertion. Re-enable the test with the fix and
confirm that the normal runner executes it.

**Why.** An empty test can report success indefinitely. A timing failure can reveal that
one test leaves background work running when the next starts.

**Evidence.** [7df36fe9f53] left a passing case with its operation and assertion commented
out. [626bc98a6f7] restored skipped tests after coordinating worker startup and shutdown.

**Check.** Compare collected, executed and skipped cases. Repeat the restored case with its
neighbours. Break the expected result deliberately and verify the case fails.

<a name="dify-test-08"></a>

### DIFY-TEST-08 — Fix the finding or narrow the exception to its cause

**Rule.** A suppression MUST identify the specific check, the smallest affected scope and
why a code change cannot resolve it. Give temporary exceptions a removal condition.
Review changes in checker coverage separately from changes in the number of findings.

**Why.** Removing a rule can make hundreds of findings disappear while the underlying
defects remain. A directory-wide exemption can hide later violations.

**Evidence.** [b3902374ac6] reduced reported findings by disabling checks. [2b28de9171f]
confined exceptions to particular elements and test directories.

**Check.** Exercise the justified exception, a nearby violation of the same rule and an
unrelated violation in the same file. Only the justified case should pass.

<a name="dify-test-09"></a>

### DIFY-TEST-09 — Review the exact files and dependency versions being committed

**Rule.** A commit MUST contain only intended source changes and required generated files.
Inspect the staged paths and diff after automatic repairs. Exclude local reports and caches.
For dependency changes, check the resolved versions used by each affected consumer and
reproduce the install from a clean checkout.

**Why.** A broad staging command can include local output. A successful install can reproduce
an unintended downgrade or depend on an untracked lockfile.

**Evidence.** [715bc7cd95e] limited automatic repairs to staged files. [e2037cf22be]
restored a deleted lockfile still required by the build.

**Check.** Run the normal hooks with an unrelated local edit and a generated report present.
Inspect the staged result, then run a frozen install using only committed files.

<a name="dify-test-10"></a>

### DIFY-TEST-10 — Require explicit check results on every path to deployment

**Rule.** Every revision eligible for deployment MUST satisfy the applicable checks,
including direct pushes and combined changes. An aggregate result must depend on all
required jobs. Allow a skip only when a successful classification proves the job does
not apply. Keep the required status visible even when the work can be skipped.

**Why.** An absent status can stall a safe change. Treating cancellation or a failed change
detector as a successful skip can release an unchecked revision.

**Evidence.** [1f96da5e6d7] kept required status reporting active on skipped work.
[c389d67c284] prevented a cancelled run from reaching finalisation.

**Check.** Try an unaffected change, a failed classifier and a cancelled required job on
each deployment path. Only the first may pass without running the affected suite.

<a name="dify-test-11"></a>

### DIFY-TEST-11 — Link each specified outcome to the test that demonstrates it

**Rule.** A test that verifies a specified scenario MUST reference its stable identifier.
Generate coverage from those references, check that the runner executes the cases and
record uncovered outcomes with a reason. Keep partial coverage visible when a scenario
promises more than one effect.

**Why.** A hand-maintained list of test names becomes stale after a rename or deletion.
A valid reference alone cannot prove that the assertion checks every promised effect.

**Evidence.** [fa34054254e] moved references beside tests and added a check for missing
scenarios and uncovered cases.

**Check.** Specify a state change and a notification. Verify only the state change and
record the missing assertion. Rename the scenario and confirm that the stale link is detected.

<a name="dify-test-12"></a>

### DIFY-TEST-12 — Isolate mutable fixtures and stop their users before teardown

**Rule.** Each test MUST own its mutable state or use an isolated namespace. Register
cleanup when acquiring resources, including during setup. Stop consumers and await their
completion before resetting shared state or releasing dependencies. Restore prior values
on every exit.

**Why.** Work left running can write into the next case. Clearing a fake's call history can
leave its configured response active, changing the result of an unrelated test.

**Evidence.** [cdd87661f70] installed an exit observer before signalling a child process and
closed remaining connections during teardown.

**Check.** Run two cases in both orders. Fail the first during setup with a callback pending.
Verify that the second sees fresh state, no outstanding connections and no late callbacks.

<a name="dify-test-13"></a>

### DIFY-TEST-13 — Preserve test coverage when selecting and splitting CI work

**Rule.** Test selection MUST account for changes on the proposed merged tree, including
renames, deletions and inputs read outside the import graph. Fall back to the affected suite
when dependencies are uncertain. For each configuration, partition one selection so that every
intended case runs once across the workers.

**Why.** A file read directly at runtime can change a result without changing an import.
Independent filtering by each worker can silently drop tests.

**Evidence.** [1a6d7d4b63c] added file inputs to both the CI trigger and the test runner.
[bf189daea9b] assigned new cases even when past runtimes were unavailable.

**Check.** Change only a file read at runtime and add a test without past timings. Require
both the dependent case and the new case by name. Compare the combined case IDs and their
multiplicities across shards with the intended selection before splitting.

<a name="dify-test-14"></a>

### DIFY-TEST-14 — Trace each release to the reviewed source and tested revision

**Rule.** A release MUST identify the source revision, the successful build and the exact
artefact being promoted. Verify the source of each backport against approved history.
Check the triggering revision again before deployment if a newer change can supersede it.

**Why.** A moving tag can point to a different build by the time a job runs. A merge can
introduce changes that a check of only the first parent will miss.

**Evidence.** [75d7fc05269] checked backport references against source history.
[fd2db631842] tied deployment to CI for the triggering revision and rechecked the branch tip.

**Check.** Hold a build for approval and advance the target branch. Confirm that the
superseded build stays blocked. Offer a successful build for a different revision and verify
the release rejects that substitution too.

[4cc3f6045b7]: https://github.com/langgenius/dify/commit/4cc3f6045b7cb49b2360f608bd4141cbd4695ca8 '2025-09-19'
[ae6319f7576]: https://github.com/langgenius/dify/commit/ae6319f7576bba3d4bc0cf8d1f593ec9099e8529 '2026-10-23'
[0682a1b68bc]: https://github.com/langgenius/dify/commit/0682a1b68bc2546b47bf09827a60396ccbc3e7d9 '2026-10-12'
[8197cb65038]: https://github.com/langgenius/dify/commit/8197cb65038a5a101e93ba34f7b7f9b06cf6bd74 '2026-10-20'
[d956b919a07]: https://github.com/langgenius/dify/commit/d956b919a0797fbd3d1a59300de2e712462b2e02 '2026-03-23'
[06482af260b]: https://github.com/langgenius/dify/commit/06482af260b5a1247c042c2fbdd793fa9f96d564 '2026-08-26'
[284707c3a82]: https://github.com/langgenius/dify/commit/284707c3a821bf466ca5127fec3e578dc2a2a715 '2025-02-15'
[126202648f5]: https://github.com/langgenius/dify/commit/126202648f5d1fa57d83b798036a486a983669fd '2025-03-07'
[7958d72f891]: https://github.com/langgenius/dify/commit/7958d72f891c2c35b023c68e15d0b48c8c66e722 '2026-12-03'
[2a1211baa5d]: https://github.com/langgenius/dify/commit/2a1211baa5d8854bc795b52d474de3b712b2e12e '2026-09-29'
[854931071ff]: https://github.com/langgenius/dify/commit/854931071ff49180255b6a4daa4971ec6d44b311 '2026-11-23'
[db206174068]: https://github.com/langgenius/dify/commit/db2061740689d9f7fd7a004c7fa077a333038ec9 '2026-12-02'
[7df36fe9f53]: https://github.com/langgenius/dify/commit/7df36fe9f53578f5f6957eaaa62ef09c939fff98 '2025-03-31'
[626bc98a6f7]: https://github.com/langgenius/dify/commit/626bc98a6f7ede00d32435ce7d18e6e5e20b538d '2026-11-24'
[b3902374ac6]: https://github.com/langgenius/dify/commit/b3902374ac6dfd038b65c506e878ec8123450c1c '2026-01-19'
[2b28de9171f]: https://github.com/langgenius/dify/commit/2b28de9171f14e7d1756dce7a6f8c7a67e4d44c5 '2026-12-03'
[715bc7cd95e]: https://github.com/langgenius/dify/commit/715bc7cd95e37ea86446dc42335c3eaf67151a03 '2026-09-07'
[e2037cf22be]: https://github.com/langgenius/dify/commit/e2037cf22bec1256fa20417cadd5523242a934d4 '2024-06-28'
[1f96da5e6d7]: https://github.com/langgenius/dify/commit/1f96da5e6d78dfc2afe9923994ebe0e509a732dd '2026-08-13'
[c389d67c284]: https://github.com/langgenius/dify/commit/c389d67c284286fd7ac09f68012e34169b6df84c '2026-11-25'
[fa34054254e]: https://github.com/langgenius/dify/commit/fa34054254ecdc030656487b5f5e67b43feb18e8 '2026-12-13'
[cdd87661f70]: https://github.com/langgenius/dify/commit/cdd87661f7021873d83b13d04af3978f7b548bed '2026-11-19'
[1a6d7d4b63c]: https://github.com/langgenius/dify/commit/1a6d7d4b63c6115c70e1983165d8077b60538bef '2026-12-15'
[bf189daea9b]: https://github.com/langgenius/dify/commit/bf189daea9b632ba37a43ce06cd3f7d46c768e3a '2026-09-20'
[75d7fc05269]: https://github.com/langgenius/dify/commit/75d7fc05269b48fff6929035b01d24422923f2e2 '2026-05-18'
[fd2db631842]: https://github.com/langgenius/dify/commit/fd2db6318425a8c63a7e5c7252c97b4e3fc8ea75 '2026-10-23'
