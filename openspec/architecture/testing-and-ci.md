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
  `scripts/check_no_new_test_doubles.py`. Run each with
  `uv run --project api python <script> --base-rev <revision>` for committed changes
  or `--staged` for the index (DIFY-TEST-08). Then run `make type-check` and
  `make test TARGET_TESTS=<path>`.
- Web and packages: `vp run -w check` from the root, `vp run -r type-check`,
  `pnpm -C web i18n:check`, `pnpm -C web lint:browser-spec-policy`, `pnpm -C web lint:tss`,
  `pnpm knip`, `pnpm knip:cycles`, `pnpm knip:production`, then the affected specs with
  `vp test run --project unit|browser <path>`.
- Generated artefacts: DIFY-EXT-05.

When one edit changes a family of configuration files, parse every affected
file and check the fields its consumer needs. Report all failing paths.
Rerun the same set after a repair, including files that parsed on the first run.

When changing a static check, verify the command and its scope together.
Introduce one known violation in the newly covered package and check that
the CI command names the affected file and fails. Remove the violation
and verify a clean run. A configuration error is a separate failure.
Exercise each entry point, including quiet mode, with an error owned
by that checker. Verify which command ran. Silence can also mean a
file was ignored or an earlier command stopped the script.
If a check reuses a previous result, change the file contents while
preserving size and modification time. The cached and uncached runs
MUST report the same violations.

Run repository scripts from outside the checkout as well as from the
root. Resolve internal paths from the script location. Preserve an
earlier failure when a wrapper runs several checks.
When a check can target specific files, preserve each path as one
argument through every wrapper. Resolve it relative to the checker's
working directory. If an optional tool for detecting CPU count is
unavailable, omit the option or supply a valid fallback. A file path
must never take the place of an option's missing value.

**Why.** The Python style job runs its steps in sequence and stops at the first failure: fixing
that one and pushing reveals the next. A formatter-only difference fails CI like a bug does, and
on a branch that deploys it blocks the deploy for everyone.

**Evidence.**

- `8de24bc16e9` chore: enhance dev script robustness by determining
  the script directory (#19209) fixed the working directory for ten
  launchers. The aggregate script could still succeed after a failed suite.
- `017a75aa444` chore: enhance basedpyright-check script to support
  path arguments (#25108) quoted one target path. `f6ede6f1c1f` Add
  threading option to basedpyright checks (#27203) put the result of
  `nproc` before it. Without that utility the path followed `--threads`
  directly. The platform check in #28058 then split paths on spaces.
- `4cc3f6045b7` Run import-linter within make lint (#25933) made an
  import violation fail the local lint target as well.
- `1b401063e8d` chore: pnpx deprecation (#24868) switched the regular
  lint script to `npx oxlint` but the quiet script to `npm oxlint`.
  Only the regular script ran in the style job. The quiet script exited
  before either checker started until #24929 corrected the command.
- `e95f0fcceb2` chore: enable eslint cache (#16570) enabled the default
  metadata strategy. Replacing clean code with a same-size violation
  and restoring the timestamp gave a clean result with the old scripts.
  Content comparison detected the change.
- `4c639961f5b` add self checks to issues and discussions templates (#1742)
  omitted the checkbox `options` key in two issue forms. The help form
  already had text outside a quoted scalar. The feature form was repaired
  first. The documentation and help forms still failed to parse until
  the follow-up that introduced the style job fixed both.
- `33fe3ac7ac3` fix(knowledge-fs): satisfy the repository style guards and cover the agent-access
  backend — "CI's Python Style job stopped at the first guard; the rest were failing behind it."
- `ae6319f7576` ci: run tsrs type checks across the workspace (#44610)
  added the root type check and recursive invocation. Web's type check
  alone still succeeds on a CLI-only type error.
- `eaa192aa212` chore(tooling): enforce zero circular dependencies for web
  in knip:cycles CI (#47541) included the web workspace in the command.
  The previous package selection accepted a two-module cycle in web.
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

Gap: run each normal and quiet lint script in `package.json` on a
clean file and one with a known error. Use a debugger statement in
TypeScript for Oxlint and reversed top-level keys in a TypeScript
configuration for ESLint. Both modes should report the file and rule.
ESLint intentionally ignores the first file and hides that warning in
quiet mode.
Repeat with the timestamp restored after each edit and again after
removing the error. Check both the file-level command and any task
runner that caches the whole result.

Gap: invoke `dev/sync-uv` by absolute path from a sibling directory.
Use a recording substitute for uv and a checkout path with spaces.
Verify the target project and propagate a nonzero exit.

Gap: compare the argument list at the checker for a single file named
`api/some dir/sample.py`. Calling `dev/pyrefly-check-local` directly
preserves the path. Passing the same value as `PATH_TO_CHECK` to
either `make type-check` or `make type-check-core` yields two paths.

Gap: load all issue and discussion forms. Exclude the issue chooser
configuration from form checks. Break the YAML of one form and remove
the options from a checkbox in a second, syntactically valid form.
Require both paths in the failures, then repair one at a time.

Gap: run both commands from the root in a prepared workspace. Assign a
string to a number in `cli/src` and expect `vp run -r type-check` to report
that file. In a separate run, add a two-way import reachable from the
standalone Marketplace client. Expect `vp run knip:cycles` to report both
modules. Break one edge and expect the check to pass.

### DIFY-TEST-02 — Python tests use real classes and typed fakes that keep the real semantics

**Rule.** New Python tests and code MUST NOT construct `Mock`, `MagicMock` or `SimpleNamespace`,
assign a mock to a session variable, or use spec-based mocks. Use the real model or service
class, an in-memory database session, or a typed fake that implements the port's Protocol and
lives under `api/tests/helpers/`. When the code under test relies on a specific behaviour of the
real system (set-if-absent, key expiry, `after_commit` ordering, a row lock), the fake MUST
implement that behaviour and have its own test asserting it.
For an operation with several outcomes, reproduce the fields the producer
sets in each state. A valid response model may accept a combination the
service never returns. In particular, distinguish an operation ID, an
existing target ID and the ID of a newly committed result.
For a filter, assert which candidates reached the dependency. Its fake
MUST select only from those inputs. Returning expected IDs unconditionally
can restore records the real query missed.
When a lookup gains a selector, exercise a nonmatching value with all
other inputs unchanged. A fake accepting the new argument MUST enforce it.
When the caller generates a batch key, derive the reply from the submitted
body and make the cache read observe the preceding write. Reverse two
replies and expire one key. A prepared response and an independently
seeded cache can agree even when the caller sent neither key.
Where a method creates a new runtime, observe the context used
by the next operation. Reuse one source with two different callers
and verify that the source keeps its original context. A real class
can still return identical data from the wrong instance.
Construct substitute nodes through the factory that supplies their
dependencies. Compare every output the next node reads, including
operation success flags on a successfully executed node.
Use the production driver's type adapters when testing persistence. A test-only adapter
can silently perform a conversion that the application must supply. Check the value at
the driver boundary, especially when the test database uses a different dialect.
If the producer promises specific field types, assert the raw output or use a
strict decoder. A test helper can coerce strings back to the expected values.
Check the exact type when distinct wire values compare equal in the test
language, as `True`, `1` and `1.0` do in Python.
For persisted documents, compare a hand-built fixture with a record saved
by the production writer. Verify which branch consumed it, even when both
branches return the same result from a fake.
Reload ORM fixtures in a fresh session and run the production read path for
computed or related fields. A committed Python object can still carry extra
attributes that were never mapped or populated by the query.
For a randomized representation, verify the reloaded value through its
consumer. A fresh encoding of the old input can also change every stored
byte. When replacing a value invalidates the old input, check both outcomes.
Keep tests for an already loaded object separate from database lookups.
A modified mapped value can pass `Session.get()` without running a query,
even when the column would reject it on both write and read.
Preserve the write path a regression test exercises. Where a model
supports both ORM construction and Core inserts, omit the field in both
paths. A constructor default can hide a missing insert default. Exercise
a direct SQL insert separately if the schema promises a server default
(DIFY-DATA-16).
When a driver rejects further statements after an error, model that state on
the connection that produced the cursor. Prove that the next statement would
fail without recovery. Observe rollback, subsequent work and return to the
pool on that same connection.
When a write must be atomic across related records, fail the dependent write
after the first one has run. Read both records in a fresh session and retry
the same request. Exercise creation and update separately, even when they
share a validator. See DIFY-DATA-02.
When the service owns the commit, close the writer without a test-side
commit and read the result in a new session. Expiring the identity map
still allows the same transaction to read its own uncommitted writes.
For a failure reported by `commit()`, inject the same exception before
and after the database commit. Check durable state and each notification
in both cases (DIFY-DATA-04).
For an ORM rollback test, flush the change and establish that the
transaction can read it before injecting the failure. Verify recovery
before test teardown. Refreshing an unflushed attribute can discard the
change even when the code under test never rolls back.
For lifecycle tests, acquire the resource through the public entry point. Supply a small
real input or inject the external dependency there. Setting private fields on an
uninitialised instance skips the ownership decisions the test needs to exercise.

Exercise a queue guard through the publisher. Inspect the value handed
to the queue, including nested fields. Serialising a copy for validation
can erase the type that the guard is supposed to reject.

Check the state that reaches the consumer. A cleanup test needs an open
resource on entry and a check after the operation, before fixture teardown.
If the client already closed a buffered response, use an open stream on
a path that accepts one. For a reader that reopens a path, finish writing
and close the fixture first. Check that the reader sees the intended bytes.

For a path that must reject before I/O, make unexpected I/O fail on every route it can use.
Preserve the scope of a no-call assertion when replacing a mock. If the
whole dependency must remain unused, make every operation fail on use
or check one log shared by all its methods. An empty log for one read
cannot rule out writes through the same dependency.
For example, leave both the injected session and the fallback session factory unbound, or use a
real HTTP client with a transport that rejects unexpected requests. Assert ownership on both
paths: a client opened by the callee closes on failure and a borrowed client remains usable.
If the contract forbids a specific action, observe that action directly. An empty commit can
fire `after_commit` and still leave no pending objects or active transaction.
When proving a read finished before dispatch, identify the session and
transaction that performed that read. An event from another session on
the same engine cannot establish the ordering.
Check transaction state before any read by the test. An ORM lookup can
start a new transaction. To check that the caller still controls a write,
roll back at the caller and verify the result in a separate session.
When the order of calls across dependencies matters, record them in one sequence.
Check where it stops on refusal. Independent call counts cannot establish ordering.
When exercising several input values against the same dependency, check
the arguments it received for each case, including zero and empty values.
For a post-commit notification, read the exact rows for that event
through an independent transaction at dispatch time. Seed earlier
events for the same recipient. A positive table count can come entirely
from an earlier event.
For scoped reads, seed both allowed and excluded records and assert the complete
returned collection. Do not reapply the production filter in the assertion.
To prove there are no bindings, examine every binding row for the target.
A projection that drops nulls can hide a different kind of binding stored
in the same table.
Vary one scope key at a time. If a query returns only the latest match,
make each excluded row newer than the expected one so that removing
its predicate changes the result.

For an exclusion test, give the excluded record everything it would need
to produce the same side effect as an eligible one. Check the identities
sent to the next service. A missing child record can prevent the effect
even if the filter under test is missing.

Exercise the real client's request builder and sender when changing an HTTP adapter.
Include options that the sender alone accepts. For a refusal, supply the minimum valid
failure response, omitting success-only fields. Check a malformed response separately.
Reusing the success fixture can hide a decoder that requires success data before it can
recognise the refusal.

When several failures return the same sentinel, arrange for just one
failure at a time. For a header-based refusal, attach the request to the
response and observe whether the body was read. Use a separate stream
with no declared length to test the limit during consumption.

Check the encoded request body, including when the contract requires no body.
An immutable mapping accepted by the function's type annotation may fail during
JSON encoding before a request reaches the transport.
For a batched request, send one more valid item than the receiver allows per
call. Pass the encoded requests through the receiving route and check the
forwarded identities. A mock that counts items can accept every invalid batch.

For an exception translation, check the public error and its underlying cause
separately. Exercise the real framework method when it can raise its own control
signal. Assert which failure is retained on retry and which one escapes when
the budget runs out.

When a library finalises a record, capture it at the library's output boundary.
Assert the fields after finalisation. Calls to setters alone cannot establish
which values the library kept or whether it emitted a record at all.

For diagnostic logs, inspect the captured record. Check the logger,
severity and any required exception type on that same record. Keep the
rendered output free of sensitive values (DIFY-SEC-10). Count matching
records where duplication matters. A capture level does not restrict
the capture to one logger. Two fragments found in the combined text
can belong to unrelated records.
When checking the application's message, assert `record.getMessage()`.
Even a single rendered record can contain the expected text only in
the exception traceback.

If disabling a logger must avoid work, measure the work before the
logging call with the level disabled. The logger itself can discard the
result. When testing an identity reset on failure, seed a different
identity first and inspect the context before teardown (DIFY-OPS-08).

When testing how an adapter handles malformed records, change the raw response and
keep the production decoder and model constructor. Distinguish an omitted field,
an explicit null and an empty value. A substitute that creates an otherwise impossible
object can reach a defensive branch without exercising the actual failure.

When a test promises a default, call the function without the argument.
Passing the current default only tests the explicit override. Keep separate
cases for the omitted value and overrides. Check the returned fields and
the work that the default should avoid.

For a streaming reader, make the fixture cross the adapter's read boundary.
Compare the entire payload through exhaustion. Put a distinct byte in a short
last read so a reader that stops after one full buffer cannot pass.
For a structured stream, exercise both repeated snapshots and partial
updates when the protocol permits them. Interleave two operations with
the same name and different IDs. Compare the reconstructed fields for
each ID, including one completed only in the last frame. Check that the
terminal event arrived before asserting its contents. An assertion
inside a loop can pass when the producer returns nothing.
For a lazy stream, exercise failure when obtaining the iterator and
again when consuming it. Keep the metadata row and remove only the
stored object. At an HTTP boundary, record when the application offers
the status to the server and whether the body completes. A successful
service call can return a generator that has yet to open its source.

For a dispatch test, let each implementation return a distinct result
and preserve those differences through later test doubles. If the old
fixture also tested order or multiplicity, keep a multi-item case.
Switching the implementation and dropping the second item should each
break an assertion.

Construct valid service arguments outside the expected exception block.
If a model constructor must reject the input, test the request boundary
with raw data. To exercise a service refusal, use a well-formed value
that violates a rule the service owns. Start from a request that succeeds
and change one input. For fields that share a validator, assert the failing
field as well as the reason.

For a composite operation, exercise the public boundary with the real
components that determine acceptance. A size limit on an internal value
may never apply to the caller's input. Replace external key storage if
needed, then test a valid round trip and a rejection with one change.

When tightening types, preserve negative cases that can arise from
untyped data. If a typed helper cannot accept the invalid input, replay
it through the decoder or caller that receives raw data. Check which
layer reports the failure.
For a required field, omit just that field and assert the location and
kind of the validation error. An invalid value in a supplied field
cannot detect a newly introduced default.

**Why.** A mock accepts any call: tests pass while exercising attribute names and call shapes the
real classes do not have, so they cannot catch an authorisation bypass or a race. A fake that
always succeeds lets a concurrency or expiry fix "pass" with the bug still present.

**Evidence.**

- `403e2d58b96` Introduce Plugins (#13836) carried the fixture from
  `cb8debee3ef` Plugins/fix backend ci errors (#12615) on `plugins/beta`
  into main. Every frame supplied the entire first tool call. Reading
  only the first frame retained the expected arguments. The adapter
  also merged different calls by function name. #17781 separated IDs
  and #32766 consumed the remaining frames.
- `0682a1b68bc` refactor(api): enable strict typing for agent backend
  client tests (#43928) supplied the binding that #39480 made mandatory.
  The previous blank prompt case raised a validation error even with
  a valid prompt.
- `ee98137e7d2` test(api): add unit tests for metadata filtering entities
  (#45262) compared a converted boolean with `1`. That assertion also
  accepts an unchanged boolean.
- `8197cb65038` refactor(api): enable strict typing for core helper tests
  (#44390) reversed a mocked rejection of a 300-byte token introduced by
  `881a151d30e` test: add comprehensive unit tests for encrypter module
  (#22102). Only the session key goes through RSA.
  The full token round-trips. Changing one ciphertext byte fails
  authentication.
- `636e0f0ace0` test: persist account password and profile fixtures (#43183)
  reloaded the stored digest and salt and verified the new input through
  the production hasher. A rejected change preserved the original pair.
- `cba5e5503aa` test: replace tool transformation spec mocks with
  concrete fixtures (#43170) restored real runtime forks. The fixture
  still returns the same parameters in the original and forked runtimes.
- `976ea248742` test(api): annotate six service and tool test modules
  for strict pyrefly (#45472) replaced the provider manager with a
  recording fake. The credential test now checks one method’s calls
  where it previously checked every interaction.
- `api/README.md` › Testing — "Test real production behavior with real objects. Do not use mocks,
  `SimpleNamespace`, or other shortcuts that bypass real testing."
- `33fe3ac7ac3` — "Tests use real classes instead of Mock, SimpleNamespace, cast or constructor
  bypasses"; `api/tests/helpers/unit/knowledge_agent.py` gained about 200 lines of typed fakes.
- `e7e8dde32fb` fix(knowledge-fs): group Tidy findings across pages and harden client registration
  limits — the fake Redis gained real expiry bookkeeping together with the fix that depends on it.
- `9fa50774b43` test: migrate duplicate and vector index task integration
  tests to SQLAlchemy 2.0 APIs (#35292) reads both document states after
  indexing. Only the eligible document has a segment. Removing the enabled
  or archived predicate can leave both states and the call count unchanged.
- `ca1782b1053` test: use sqlite3 session in test_workflow_execute_task
  (#38704) checked the resumed message against another run in the same
  conversation. Removing the conversation filter still selected the
  expected message.
- `e74becd7db6` test(api): bring the form, endpoint and file delivery tests
  under strict pyrefly (#46451) added a form ID argument to a parallel
  resume fixture. Each repository still returned its form for any ID.
- `a57478e03d7` test(api): bring node specs, mock nodes and file service tests
  under strict pyrefly (#46458) returned node results directly. The
  parameter extractor substitute returns only the configured values.
- `c797b8e99ef` test: deliver real uploaded and tool files from local storage (#43208)
  read back the bytes from OpenDAL. The error cases still raise at the
  call to `load_stream`, before the real generator would check the key.
- `9f17e1ca954` test: move RAG pipeline import coverage to unit tests (#38938)
  preserved a pending response with a dataset ID. At that revision the service
  left it unset until confirmation, even when overwriting an existing pipeline.
- `97c0aaa005f` test: remove duplicate node output integration coverage
  (#40717) left a SQLite retry case with newer executions from another
  tenant and another run. Changing both the tenant and the app together
  in the removed access check could never isolate the app predicate.
- `30aa6fd15b5` test(api): bring three service test modules under strict
  pyrefly (#45699) changed the snapshot test to pass both flag values
  explicitly. Changing the default now leaves both cases green.
- `e5a94164383` test(api): annotate plugin entity and sensitive word tests
  for strict pyrefly (#45731) dropped the missing-description case.
  The remaining parameter and feature errors also occur with a default description.
- `7e7e621e2a6` test(api): add Pyrefly-clean unit tests for index entities
  (#45997) omitted one embedding field at a time. The outer model test
  omitted both settings together. Either missing setting could hide a
  default introduced for the other.
- `d1e859ddea8` test(e2e): annotate ten container test modules for strict
  pyrefly (#45459) discarded null dataset IDs. A binding to a control
  space then looked like an empty set of bindings.
- `3e4e040ae00` test(api): bring the human input adapter tests under
  strict pyrefly (#45819) made recipient variants explicit but removed
  three checks for non-mapping arguments. A container can still receive
  untyped nodes from a decoded graph.
- `f2033a4fc99` ci: enable Ruff B006 (#44099) replaced an empty dictionary
  with a read-only mapping, including one passed to the HTTP JSON encoder.
  `6af924cd9fe` fix: resolve Notion page listing and document import failures
  (#45053) omitted the body and checked the actual page and database requests.
- `1cde846bcf2` fix(dataset): integrate New RAG with KnowledgeFS (#39621)
  on `deploy/konwledge` tested a poll with a limit of 200. The generated and
  server schemas capped it at 100. The later exact lookup in #44165 splits
  requests at 100 but the short task ids in the Web fixture fail validation.
- `6f434baf931` ci: enable Ruff B904 (#44121) chained translated exceptions.
  In `raise self.retry(...) from exc`, Celery normally raises its retry signal
  before the outer raise runs. The signal carries the failure in `Retry.exc`.
- `09d621d3950` test(api): bring the base index processor tests under
  strict pyrefly (#45970) used responses without a request. Status
  checking raised before the length check. `12e97c38ce8` test(api): bring
  the index processor and message transformer tests under strict pyrefly
  (#46442) supplied the request. The oversized fixture still has an empty
  body, which the downloader rejects independently.
- `fbb5392dd3d` test(api): bring the core model tests under strict pyrefly
  (#45696) changed a Core batch insert into a call to `add_all`. The
  constructor supplies both IDs before SQLAlchemy builds the insert.
- `b462a96fa01` fix: serialize data_source_info with json.dumps in Notion sync task
  (#32747) removed a test-only dictionary adapter. It had supplied the missing JSON
  conversion before a write to a text column.
- `38a5efe36f7` refactor(api): enable strict typing for unstructured
  extractor tests (#44380) let each Word parser's text reach the assertion.
  The previous splitter returned the same two chunks for either parser.
  The replacement preserved the source but supplied only one chunk.
- `13d2ba0cc01` test: use concrete extractor element fixtures (#43542)
  and `783e7e1462c` test: use real Word extractor dependencies (#43546)
  checked HTTPX response closure on success and rejection. Both buffered
  responses were already closed when the extractor received them.
- `4fce99379ec` test(api): add a test for `detect_file_encodings` (#29778)
  ran detection while the text was still buffered. The test expected the
  result for an empty file. A later test flushed the writer and
  `702595c9eee` test(rag): close temp file before encoding detection in
  test_helpers (#39896) closed it before the detector reopened the path.
- `ff83f8311b4` test(api): construct WordExtractor through its public initializer (#47498)
  replaced manual path and ownership flags with a local document or an injected fetcher.
- `9885e928543` fix: validate first then save to db (#30107) moved validation
  ahead of persistence. Its failure test counted saved providers but left the
  assertion commented out. A later failure while saving labels can still leave
  a provider that blocks the next creation attempt.
- `7828508b307` refactor: remove all reqparser (#29289) moved
  parameter validation into the argument expression inside
  `pytest.raises`. The model rejects the input before the workflow
  tool service is called. The empty table cannot verify a rollback.
- `1419c7c6db` test: share unbound unit test sessions (#39690) — the fixture also guards
  production code that falls back to the module-level session factory.
- `32b2409fe08` test(api): bring the if-else and http request node tests under strict
  pyrefly (#46415) parsed HTTP defaults through a coercing model before asserting them.
- `8c4c1dc656f` test: use SQLite sessions in core llm_generator (#39070)
  retained an extra `graph` wrapper from the mock. With no previous run,
  the wrapper selects the code prompt. The same code node saved by
  `sync_draft_workflow` selects the generic prompt.
- `f7c89424754` test(api): replace TiDB service test mocks with recording
  fakes (#44853) verified the endpoint calls. The batch fake discards the
  POST body and reads a preset name from the cache. The success case
  passes when the request body is empty and the cache write uses a different key.
- `39ce9f68fc8` test(vdb): use real ORM models in provider tests (#40687)
  reloaded TiDB bindings in the writer's session. Changing the service
  to flush only still passes all three status tests.
- `ea0ee680dc0` test: migrate app service accounts and commit failures
  to real ORM (#40655) used a one-shot `before_commit` listener. In
  `AppService.delete_app`, raising in `after_commit` also skips cleanup
  dispatch, but the app is already gone. The deletion signal precedes both.
- `223998bd489` test: migrate residual ORM model stand-ins to real mappings
  (#40666) checked a `Tenant` directly. The workflow publisher checks
  `event.model_dump()`, where the tenant becomes a dictionary, then queues
  the original event with the mapped instance intact.
- `7162450e831` test: migrate app service sessions to SQLite (#40088) set
  `status` to `archived` after committing a normal app. The lookup returned
  that object from the identity map. `AppStatus` only declares `NORMAL`.
- `ccf4d25321b` test: migrate console workflow controller sessions and ORM models
  to SQLite (#40527) set `retry_index` and message identifiers directly on a
  `WorkflowRun`. A fresh query loses those attributes. The chat list service
  supplies the identifiers from a separate message lookup.
- `3c7ad816d91` test: use SQLite sessions in commands (#39080)
  observed transaction completion by engine. An unrelated session could
  satisfy the check. `9e95e1302e4` test: use SQLite sessions in commands
  (#39082) exercised the real candidate query, then supplied both paid
  tenants regardless of which IDs reached the filter.
- `f057a7d32f1` test: use SQLite sessions in app DSL service tests
  (#39803) reads the configuration before checking for an active
  transaction. With an early commit and an empty identity map, the
  lookup itself makes the transaction assertion pass.
- `9dbb3edf631` test(api): verify segment ownership rejection with unbound session (#45148).
- `fe0c6471fb` test(knowledge): use unbound_session in segment adapter ownership test (#45173)
  kept the final transaction check but removed the commit listener. The two checks cover
  different guarantees.
- `2d6babeeb49` test: add Baidu OBS storage unit tests (#34330) checked
  the upload length and digest but streamed only four bytes. Checking exhaustion
  with that payload still misses truncation at the first buffer.
- `f317db525f` test: migrate api key auth service tests to testcontainers (#34147)
  and `0c15a71cc4` test: move API key authentication coverage to unit tests (#38919)
  both filtered results by tenant inside the tests. An extra foreign row passed both.
- `d0cafb31be` test: implement API key auth fixture protocols (#43388) recorded
  validation, encryption and persistence in one list shared by three dependencies.
- `aea3a6f80c8` fix: when use forward proxy with httpx, httpx will overwrite the use …
  (#30029) forwarded redirect options to the HTTP request builder.
  `2f9d7189973` fix: fix use build_request lead unexpect param (#30095) restored
  the combined call. `fb81cacab02` test: use real HTTPX objects in SSRF proxy tests
  (#43416) recorded send options while still executing the real send.
- `bf3f1027c8e` fix: code execution node not display clear reasons when sandbox res
  error (#6830) checked the error code before requiring success data.
  `d9afe7328d1` test: exercise real code executor transport and transformer (#43392)
  used the real decoder but included a data object on refusal.
- `aa11e7a73a5` refactor(api): pilot an aggregate for workflow comments
  (#44307) checks mention visibility during dispatch. Moving just the reply
  notification before persistence still passes because the parent comment
  already has mentions.
- `9b2aa8b216e` test: use sqlite3 session in test_snippet_workflow (#38677)
  replaced a commit call check with a database refresh. The failing publisher
  changes a name but raises before the update reaches SQLite.
- `a183b2affbe` fix: rollback when AnalyticDB create zhparser failed (#24260)
  rolled back the cursor's connection before continuing after an existing text
  search configuration. A test that accepts every later statement passes even
  if that rollback is missing.
- `6f137fdb00b` test: unit test cases for rag.cleaner, rag.data_post_processor and
  rag.datasource (#32521) fixed a vector search that returned low-scoring hits without
  scores. A second case passed valid metadata to a substitute that discarded it. The
  real document requires a dictionary.
- `56dce935244` test: replace logger patch with caplog in test_telemetry_log
  (#37533) checked that INFO records disappear at WARNING. Removing the
  guard still passed while computing both correlation IDs for every call.
- `a0b917425ad` test: use caplog in ext login tests (#39542) checked
  empty identity after a lookup failure. The test cleared it before
  the login handler ran, so removing the handler's reset still passed.
- `8ca8b3d59ae` refactor: replace mock.patch logger with pytest caplog
  in tests (#37560) accepted any warning in the splitter test.
  `a66b1de4775` refactor: Use pytest caplog instead of logger patching
  in test_spec.py (#37997) checked the exception message in the combined log.
- `3aa937def43` test: use caplog for telemetry error logging (#39722)
  captured actual output. Matching the message alone lost the previous
  check for exception context.
- `f60aa36fa03` feat(sdk): enhance Python SDK with 27 new Service API endpoints
  (#26401) checked the first annotation request and the total count. All
  nine new tests still passed when a later threshold of zero was sent as 0.8.
- `677ab018066` refactor(tests): use caplog in workflow collaboration
  service tests (#37468) (#37991) checked the session named in the
  error record's own message.
- `fb9b97b26d0` test: use a real Phoenix tracer and in-memory exporter (#43151)
  checked the error status and exception event on the finished span. The old
  assertion saw only calls on the span under construction.
- `5bae0bb010` test: use real MCP request and transport fixtures (#43155) and `db317bf9a1`
  test: use real HTTP clients and creator responses (#43164) — exercise dispatch, cleanup on
  connection failure and replacement of closed pooled clients.

**Test case.** `scripts/check_no_new_test_doubles.py`, `scripts/check_no_new_session_mock.py`,
`scripts/check_no_spec_mock.py` (CI "Run No New Test Doubles Guard", "Run No New Session Mock
Guard", "Run No Spec Mock Guard");
`api/tests/unit_tests/services/tools/test_tools_transform_service.py` ›
`test_convert_tool_with_parameter_override`, `test_convert_tool_parameter_order_preserved`.
Gap: record the tenant at parameter lookup during two conversions.
Returning the original tool from `fork_tool_runtime` still passes
all six parameter tests. The lookup must see each destination tenant.
`api/tests/unit_tests/clients/agent_backend/test_request_builder.py` ›
`test_request_builder_rejects_blank_prompts`.
Gap: blank the job prompt and the user prompt separately. Require just the
corresponding error location. Both fields use the same error message.
`api/tests/unit_tests/core/rag/entities/test_metadata_entities.py` ›
`test_supported_value_types_are_kept`.
Gap: verify the decoded type and serialised value for the boolean case.
`api/tests/unit_tests/core/helper/test_encrypter.py` ›
`test_should_handle_rsa_size_limits`, `test_tampered_ciphertext_rejection`.
`sdks/nodejs-client/src/client/chat.test.ts` › “handles annotation APIs”.
Gap: send thresholds of 0.5 and zero in sequence and assert each body at
`fetch`. Replacing zero with the first value must fail the second check.
`api/tests/unit_tests/controllers/console/datasets/rag_pipeline/test_rag_pipeline_datasets.py`
› `test_dataset_operator_can_confirm_own_template`.
`api/tests/unit_tests/controllers/console/datasets/rag_pipeline/test_rag_pipeline_import.py`
› `test_private_dsl_is_checked_again_on_confirmation`.
Gap: send the same newer DSL through template creation, new import and overwrite.
The first returns 201 and the others 202. All three leave the dataset ID null.
Only the overwrite already has a pipeline ID. Verify no new dataset before
confirmation, then confirm twice and count the committed rows (DIFY-WEB-02).
`api/tests/e2e_tests/containers/tasks/test_deal_dataset_vector_index_task.py` ›
`test_deal_dataset_vector_index_task_with_disabled_documents`,
`test_deal_dataset_vector_index_task_with_archived_documents`.
Gap: give each document a distinct enabled segment. Assert the exact
document IDs in every load and verify that omitting either predicate
fails the corresponding case.
`api/tests/unit_tests/tasks/app_generate/test_workflow_execute_task.py` ›
`test_resume_app_execution_queries_message_by_conversation_and_workflow_run`.
Gap: add a newer message in another conversation with the same run ID.
Confirm that dropping either filter independently breaks the ID assertion.
`api/tests/e2e_tests/contracts/core/workflow/graph_engine/test_parallel_human_input_join_resume.py` ›
`test_parallel_human_input_join_completes_after_second_resume`.
Gap: use distinct execution IDs restored from the pause. Supply a
wrong ID to one branch. The fixture still completes, while the SQL
repository returns no matching form.
`api/tests/unit_tests/core/workflow/test_node_runtime.py` ›
`test_function_calling_parameter_extractor`.
Gap: create the same node through `MockNodeFactory`. Validation succeeds
but construction rejects `http_client`. Even after omitting that argument,
the substitute lacks `__is_success`. The real extractor can return zero
there with a successful execution status.
`api/tests/unit_tests/core/workflow/test_human_input_adapter.py` ›
`test_adapt_node_config_for_graph_preserves_raw_data` exercises a valid
outer mapping. Gap: supply a container with a non-mapping sibling in
`graph_config["nodes"]` to `load_additional_node_variables`. Check the
adapter's rejection before downstream model validation.
`api/tests/unit_tests/tasks/test_community_telemetry_task.py` ›
`test_send_community_telemetry_heartbeat_swallows_report_errors`.
Gap: omitting the exception still passes the text assertion.
`api/tests/unit_tests/services/test_workflow_event_snapshot_service.py` ›
`test_console_snapshot_replays_node_details_without_exposing_them_by_default`.
Gap: omit `include_node_details` with a populated execution. Check that the
detail repository receives no call and no input, output or execution metadata
is replayed. A failure from a missing method on another test's fake cannot
verify those fields.
`api/tests/unit_tests/services/workflow/test_node_output_inspector_service.py` ›
`test_keeps_latest_execution_per_node_by_index`.
Gap: change only the application. Check that another application's run
is absent. Separately, a higher-index execution for that application
with a matching run and node ID must not replace the visible output.
`api/tests/unit_tests/core/rag/index_processor/test_index_processor_base.py` ›
`test_download_image_validates_size_and_empty_content`. Gap: for an
excessive declared length, assert zero reads from a counting stream.
Check that removing the length check now fails the test.
`api/tests/unit_tests/models/test_model.py` › `test_site_core_bulk_insert_generates_ids`.
Gap: insert two mappings through `Site.__table__.insert()` without IDs and
check for two distinct UUIDs. Removing the column's insert default breaks
that case while the current test still passes.
`api/tests/unit_tests/core/llm_generator/test_llm_generator.py` ›
`test_instruction_modify_workflow_falls_back_without_last_run`. Gap: use a saved
code node and an empty graph. Assert the system prompt sent for each case.
The model substitute returns the same JSON for both.
`api/providers/vdb/vdb-tidb-on-qdrant/tests/unit_tests/src/dify_vdb_tidb_on_qdrant/test_tidb_service.py` ›
`test_batch_result_contains_qdrant_endpoint`.
Gap: use the two submitted names in reverse order, check each result
against its own cached value and expect no endpoint lookup for the
expired entry.
`test_sets_active_when_batch_response_contains_endpoint`.
Gap: close the writer, then check the account, endpoint and status by ID.
Repeat when the second request finds no endpoint. The account still changes.
`api/tests/unit_tests/services/test_app_service.py` ›
`test_delete_app_commit_failure_does_not_retire_workflow_agents_or_enqueue`.
Gap: observe the signal alongside the three cleanup calls. Read the app
and workspace after each failure and check how pending cleanup can resume.
`api/tests/unit_tests/services/test_app_service.py` ›
`test_get_app_by_id_is_plain_session_get`.
Gap: verify an API-disabled app in a fresh session alongside a missing ID.
The in-memory `archived` sentinel issues no SQL. Flushing it fails, as does
loading a row with that value inserted by raw SQL.
`api/tests/unit_tests/core/app/apps/test_base_app_queue_manager.py` ›
`test_check_for_sqlalchemy_models_raises`.
Gap: publish a workflow success event with a mapped object inside a list
in its outputs. Require rejection and an empty queue. Publish ordinary
data of the same shape as a positive control.
`api/tests/unit_tests/controllers/console/app/test_workflow_run.py` ›
`test_workflow_run_list_returns_frontend_history_contract`,
`test_advanced_chat_workflow_run_list_keeps_message_fields`.
Gap: query the committed run through both list services before and after adding
its message. The two ids should follow the message. Check whether the consumer
expects the current `null` retry index or the fixture's `0`.
`api/tests/unit_tests/controllers/console/snippets/test_snippet_workflow.py` ›
`test_published_workflow_post_returns_400_when_publish_fails`.
Gap: flush the renamed snippet before raising. Omitting rollback must now
fail the name check even if the response is still a 400.
`api/tests/unit_tests/services/test_workflow_tool_end_user_restriction.py` ›
`test_tool_writes_with_single_connection_pool` covers successful writes.
Gap: fail a label insert and check the provider and its labels after rollback
and retry for both operations.
`api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_the_fake_redis_keeps_nx_and_expiry_semantics`.
`api/providers/trace/trace-arize-phoenix/tests/unit_tests/src/dify_trace_arize_phoenix/test_provider.py`
› `test_workflow_spans_keep_hierarchy_errors_and_tool_fields` decodes the exported
message and checks parent IDs, statuses and attributes.
`api/tests/helpers/unit/oss/__mock/base.py` › `BaseStorageTest.test_load_stream`.
Gap: in `api/tests/helpers/unit/core/workflow/nodes/parameter_extractor/fixtures/plugin_model.py`,
the first frame and all 52 frames produce identical tool arguments.
Split one call around a second call and check both IDs and argument
objects. In `api/tests/unit_tests/core/workflow/test_node_runtime.py`,
`test_tool_variable_invoke` and `test_tool_mixed_invoke` both pass
with an empty iterator. Require one completion for each invocation.
Gap: run the Baidu reader with 4,095, 4,096 and 4,097 bytes. A version
that yields only the first buffer still passes the shared four-byte test.
`api/tests/unit_tests/core/rag/entities/test_index_entities.py` ›
`test_index_method_requires_all_fields`.
Gap: remove each of the three top-level keys in turn from a valid mapping.
Assert a single `missing` error at that key. Giving any one of the three
fields a default currently leaves all twelve tests passing.
Gap: in `api/tests/unit_tests/core/agent/test_plugin_entities.py`, validate
a raw strategy containing only a valid identity. Adding a default for
`description` currently passes the suite.
`api/tests/e2e_tests/containers/controllers/console/test_apikey.py` ›
`test_create_unbound_key` checks the dataset IDs.
Gap: compare the helper's result for an empty table with a single
control-space row for the same key. Both currently return an empty set.
`api/tests/unit_tests/services/test_tool_file_download_service.py` ›
`test_missing_file_is_reported_after_signature_validation` covers a missing row.
Gap: keep the row and remove the object for a tool download and an image
preview. Both response builders currently pass 200 to WSGI before the
first read raises `FileNotFoundError`. The workspace logo reads eagerly
and fails in the service.
`api/tests/unit_tests/core/rag/extractor/unstructured/test_unstructured_doc_extractor.py` ›
`test_word_extractor_doc_and_docx_paths` catches a parser forced to DOCX.
Gap: return two distinct chunks per parser and check both in order.
Keeping only the first chunk fails the original test but passes this one.
`api/tests/unit_tests/core/rag/extractor/test_word_extractor.py` ›
`test_close_is_idempotent` recreates the downloaded path between two closes.
Gap: in `test_init_rejects_invalid_url_status`, return an open 404 response
and verify closure after rejection. Removing the close still passes the
buffered case.
`api/tests/unit_tests/core/rag/extractor/test_helpers.py` ›
`test_detect_file_encodings_bounds_read` observes the number of bytes
actually read, including a file shorter than the sample limit.
`api/tests/unit_tests/core/mcp/test_utils.py` › `test_sse_connect_error_cleanup` and
`test_sse_connect_error_no_cleanup_with_provided_client` check ownership on the same failure.
`api/tests/unit_tests/core/helper/test_http_client_pooling.py` ›
`test_close_all_closes_pooled_clients_and_allows_recreate` checks the next acquisition.
`api/tests/unit_tests/core/rag/extractor/test_notion_extractor.py` ›
`test_last_edited_time_uses_resource_specific_url` stubs the HTTP entry point.
Gap: capture both GETs at the transport and assert an empty body. An empty
JSON object sends two bytes and a mapping proxy fails before dispatch.
`web/features/new-rag/documents/tasks/__tests__/recovery.spec.ts` ›
"splits exact lookups into batches of at most 100 IDs" and
`api/tests/unit_tests/controllers/console/knowledge_fs/test_documents.py` ›
`test_route_behaves_as_recorded` cover each end separately.
Gap: repeat the split with 101 UUIDs through the generated client and Console.
Verify the 100 and 1 ids forwarded as `taskIds`. The same split with the
fixture's `task-0` style ids yields two 400 responses.
`api/tests/unit_tests/tasks/test_refresh_billing_vector_space_task.py` ›
`test_refresh_failure_schedules_retry` substitutes the retry method.
Gap: in an eager task request verify the cause carried by each retry signal,
the requested delays and the original failure after the last attempt.
`api/tests/unit_tests/repositories/knowledge/test_document_repository.py` ›
`test_notion_source_version_is_staged_and_published_only_on_completion` checks the
stored value in SQLite. Gap: bind the same value with the production PostgreSQL driver
in a fresh process. Verify that a raw dictionary fails and the serialised value binds.
`api/tests/e2e_tests/contracts/core/workflow/nodes/http_request/test_http_request_node.py` ›
`test_get_default_config_without_filters_uses_literal_defaults`,
`test_get_default_config_uses_injected_http_request_config`. Gap: return `"false"`
instead of `false` or `"10"` instead of `10` in the corresponding defaults. The original
assertions caught these substitutions. Both tests now accept the converted values.
`api/tests/unit_tests/repositories/data_source/test_api_key_auth_repository.py` ›
`test_list_enabled_is_scoped_and_returns_detached_records` checks the whole result.
`api/tests/unit_tests/services/data_source/auth/test_api_key_service.py` ›
`test_create_binding_validates_before_encrypting_and_persisting`,
`test_create_binding_does_not_persist_rejected_credentials`.
`api/tests/unit_tests/services/test_account_password_service.py` ›
`test_change_verifies_current_password_and_updates_digest`,
`test_change_rejects_incorrect_current_password_without_hashing_or_update`.
Gap: also verify that the reloaded pair rejects the former input after success.
`api/tests/unit_tests/core/helper/test_ssrf_proxy.py` ›
`test_follow_redirects_passed_to_request`, `test_host_header_preservation_case_insensitive`.
`api/tests/unit_tests/core/helper/code_executor/test_code_executor.py` ›
`test_execute_code_raises_when_sandbox_returns_error_code`.
Gap: repeat without `data` and check the refusal code. Separately send a JSON array
and a success response without `data`. Neither is a valid refusal (DIFY-EXT-03).
`api/providers/vdb/vdb-analyticdb/tests/unit_tests/src/dify_vdb_analyticdb/test_analyticdb_vector_sql.py`
› `test_initialize_vector_database_handles_existing_database_and_search_config`,
`test_initialize_vector_database_raises_runtime_error_when_zhparser_fails`.
Gap: both tests give the cursor and the pool separate connection objects.
Use one connection. Refuse further statements until rollback after the duplicate,
then require the remaining setup to finish. A missing extension must stop setup.
`api/providers/vdb/vdb-huawei-cloud/tests/unit_tests/src/dify_vdb_huawei_cloud/test_huawei_cloud_vector.py`
› `test_search_by_vector_and_full_text`, `test_search_by_vector_skips_hits_without_metadata`.
Gap: provide empty metadata and scores below, at and above the cutoff. Check the exact
hits and their scores. With the real model, a missing key fails during lookup and a null
fails validation before filtering. Exercise both at the response boundary.
`api/tests/unit_tests/enterprise/telemetry/test_telemetry_log.py` ›
`test_no_log_when_info_disabled`. Gap: pass distinct IDs and check
that neither conversion runs while INFO is disabled.
`api/tests/unit_tests/services/test_workflow_collaboration_service.py` ›
`test_broadcast_leader_change_logs_emit_errors`. Fail only `sid-2` with
an exception whose text names the expected failure for `sid-1`. The
combined log matches `sid-1` but the single error message names `sid-2`.
`api/tests/unit_tests/extensions/test_ext_login.py` ›
`test_on_user_logged_in_logs_unsupported_user_type`. Gap: enter with
a previous tenant and account. No field from that identity may remain.
`api/tests/unit_tests/core/rag/splitter/test_text_splitter.py` ›
`test_merge_splits_logs_warning_for_oversized_total`,
`api/tests/unit_tests/services/test_schema_definition_service.py` ›
`test_list_returns_empty_tuple_when_source_query_fails`.
Gap: discard the target record. Both tests fail. An unrelated warning
makes the first pass. Splitting the message and exception text between
two other loggers makes the second pass without exception context.
`api/tests/unit_tests/repositories/app/test_workflow_comment_repository.py` ›
`test_create_comment_and_reply_enqueue_mention_emails_after_commit`.
Gap: observe the reply ID and recipient together from the delivery hook.
Move only the reply notification before its write. The check must fail
even when both messages mention the same member.
`api/tests/unit_tests/services/test_app_dsl_service.py` ›
`test_create_or_update_app_flushes_new_model_config_before_signal`.
Gap: after checking the flush and notification order, roll back the
caller's transaction. Verify that no new configuration is visible to
a fresh session, even if the original session has evicted the object.
`api/tests/e2e_tests/containers/services/tools/test_workflow_tools_manage_service.py`
› `test_create_workflow_tool_invalid_parameters_error`. Gap: with file
uploads disabled, supply a valid parameter naming a nonexistent workflow
variable. Check the service error and verify that no provider is stored.
`api/tests/unit_tests/commands/test_data_migration.py` ›
`test_dataset_permission_rbac_migration_uses_dataset_creator_as_operator`.
Gap: keep the dataset reader open and end an empty transaction on another
session before replacing the whitelist. The test still passes.
`api/tests/unit_tests/commands/test_retention.py` ›
`test_resolve_archive_tenant_ids_from_plan_uses_fresh_real_sessions`.
Gap: drop both paid IDs after the two real prefix queries. The plan still
contains them and all four IDs pass the current check.
Gap: include a negative control that commits an empty unbound session when testing a no-commit
guarantee. The listener must detect it even when `in_transaction()` is false.
`api/tests/unit_tests/services/model_provider/test_service.py` ›
`test_available_credentials_use_injected_query_for_admin_viewer`.
Gap: keep the injected credential query and its result unchanged.
Add a default-model read or write through the provider manager.
Both pass today. An extra configuration read fails.

### DIFY-TEST-03 — New code and bug fixes arrive with behaviour-level tests, in the mirrored location

**Rule.** A new service, controller or repository arrives with tests whose titles state what a
caller observes (status, refusal, what is and is not written), including the refusals. A bug fix
adds the test that fails without it. Tests written only to execute lines are not accepted.
Backend unit tests mirror the production path (`api/libs/x.py` →
`api/tests/unit_tests/libs/test_x.py`); web component specs live in a sibling `__tests__/`
directory. Every route of a controller is enumerated by a table test so a new route cannot ship
uncovered.

Exercise routing, authentication and response encoding through the
registered application when those behaviours matter. Calling a
controller inside a request context can succeed for a URL the router
would reject. Check path converters and the actual response headers.
Keep direct calls for the method's own decisions.

Keep assertions outside exception suppression. Limit an expected failure
to the operation and exception type under test. Check that setup reaches
the behaviour being verified. Deliberately change the observed value and
confirm the test fails at the intended assertion.
For precedence, supply distinct values from both sources in the same
operation. Exercise the output mode that selects the winner, then
remove each source in turn. A structured result can preserve both
values while the human-readable output selects the wrong one.

For a parser followed by a validator, start with a token the parser
recognises and a target that cannot resolve. Check the resulting error
through both stages. Keep a similar literal as a negative control.
Injecting the parsed value bypasses the distinction the test must make.

Exercise the production decision. A test that selects the expected role
from the input and then checks that selection can pass without calling
the upload service. Observe the role on the stored file.

When the exact exception message matters, compare it as a string.
`pytest.raises(match=...)` searches a regular expression. A literal dot
or parentheses can change what the assertion accepts. Check both a
missing exception and the right exception with the wrong message.

Give each operation a starting state that requires it to do work. Check the
resulting change as well as the return value. An earlier operation can make
the next one succeed without changing anything.

For a submission test, require the action to be available and perform it
unconditionally. Wait for an effect specific to this submission. A field
that was already present can satisfy a retrying assertion before any work
has started. As a control, omit the action and check that the test fails.
A synchronous `toThrow` assertion cannot observe a rejected promise.
Await the promise assertion or the visible failure state before checking
that no success callback ran.

For streamed answers, check successful completion and the final answer
separately. Apply replacement events the way the client does. Put the
expected text only in a retrieved passage, a tool observation or an
earlier answer that gets replaced. None should satisfy an answer check.

When a consumer should skip one bad item, follow it with a distinct
valid item. Derive the result from the item actually handled. Assert
both that item's identity and successful completion. A stub returning
success on its second call can hide processing the first item twice.

For a branch that emits text, verify the chosen branch's content in
both the reconstructed stream and the terminal output. Exclude text
from inactive branches in both. Repartition a valid response without
inserting delimiters of the test's own.
For concurrent producers, assert only the ordering the contract requires.
If a particular output must stream, identify it by execution and output
path. Require its chunks after that execution starts and before the run
finishes. A sibling can emit a chunk in the same interval.

For a copy or download, start with an absent destination outside the
source location. Check the bytes at the new path. Test overwriting an
existing destination separately, with different contents.

For a navigation fix, find the rendered link by its label in the region
where the reader starts. Resolve it relative to that page and check the
destination. A heading's own permalink can match the expected fragment
even when the source link renders as plain text. When moving a shared
asset, resolve references from every consuming document, including those
unchanged in the diff. Check the link label against its intended destination.
Two valid files can be linked in reverse. For a complete language switcher,
compare its destinations on each page with the published translations.
Following existing links alone cannot detect a missing choice.

For a one-time default, exercise the entire transition. Start with an
uninitialised resource, observe the first successful operation, override
one setting and repeat the operation. Reload both that setting and an
untouched sibling. A fresh copy has its own history.

Perform a user action once outside any retried assertion. Wait for the
required precondition, act, then wait only for the result. If the control
is usable while data is pending, also act during that interval. Settle
the outstanding requests in both orders and check the persisted inputs.

For server-rendered output, use the server environment both when loading
modules and when rendering. Follow request-specific values through the
forwarded request into the resulting HTML. Repeat with a second request
and check that the values agree within each response and differ across
requests when required.

Before asserting that a gated component stays absent, let its loading
and rendering finish. Verify a permitted case under the same conditions.
Run the refusal case alone with the gate removed. It should fail in that
case itself, even when no later test reuses the loaded module.

For a reversible setting that affects other users, exercise it from the
affected user's session. Establish access first, change the setting in a
separate owner session, then verify both the restriction and restoration
on the same resource using the original visitor's session.

When injecting a failure into a recorded exchange, identify the intended
operation and assert that the test double actually raised there. A list
of prepared replies can be longer than the exchange.

When reducing a suite, retain the inputs that distinguish the fix from the old behaviour.
Before replacing a boundary case with a more typical example, verify that the surviving
test would fail against the previous implementation. If a cheaper test replaces a remote
round trip, exercise the actual encoder and decoder with the same inputs and keep a
separate check across the service boundary. For an inferred default, omit the override
and assert the inferred value as well as the parsed input.
If a fix concerns editing restored content, reopen the saved document
and edit the restored item in a separate update. Verify the intended
item changed and its neighbours stayed intact. Reading the restored
text alone can skip the copy made on the first write.
For escaped input, include both the literal escape sequence and the
character it represents in the same sample. Compare what the consumer
does on creation and after saving an unchanged form. Two decoders can
each pass isolated tests while removing a layer of escaping per save.

When replacing test doubles with real controls, carry over cases where
a label cannot identify the selected item. Give two entries the same
visible name, select the second and assert the ID the caller receives.

For an export that encodes a message, read the saved bytes with an
independent decoder and compare the recovered message with the input.
Use two distinct inputs so a constant payload cannot pass both cases.
If the format requires a byte prefix, check the bytes before decoding.
A text decoder can consume a byte-order mark (BOM).

After moving tests between classes, functions or modules, compare the cases the
runner collects on both sides. Map moved cases by behaviour, parameters and marks.
Inspect duplicate definitions before deleting them. A later definition can hide
an earlier case from both runs, even when the case counts agree. A parameterised
test nested inside another test can disappear while its outer namesake still runs.

When fixing a package import, resolve the exact specifier against the
installed package without a mock. Check the export used by the application.
A file can exist on disk while the package's export map excludes its path.
A mock registered under the same path does not establish that it is public.
When a dependency also loads bundled assets, test the installed loader with
the shipped files under the deployment prefix. Exercise a worker operation
after mount. A path that resolves in the page can fail in a blob worker.

For a positive control, assert the specific next outcome. A status other than
the expected refusal can still be a validation error or an unavailable service.
Use a valid request and check the operation's result when claiming success.

When a task catches exceptions, prove its setup callback completed.
Observe the intended state change from a fresh session before relying on
a missing follow-up action. A callback with the wrong signature can enter
the error path before any business condition is evaluated.

For a promised retry, count calls at the operation boundary. Use a safe
test operation that fails once and then succeeds. Awaiting the same
settled promise again cannot start a new attempt. Decide whether the
operation can be replayed before adding a retry (DIFY-EXT-09).

When an endpoint accepts one item, exercise the real request parser with no
item, one item and two items. Send the pair under one repeated field name
and under two different names. Verify the documented response and that
a rejected request reaches no writer. Counting keys can miss repeated values.

For a structured output, distinguish invalid syntax from a valid value of the wrong
shape. Include a string containing the name of a required key. Replay the same
inputs through each supported consumer, including readers of stored history.
Observe the arguments the next component actually receives or the refusal before
dispatch. A direct decoder test cannot establish which decoder a node uses.

Include a valid response that explicitly proposes no action. Check its
reason, retry count and absence of writes separately from malformed
input. For a named reference, give the producer exactly one output
with a different name. Unless the contract defines an alias, verify
that the reference stays unresolved through normalisation and validation.

For exports that infer dependencies from a graph, send the same valid node
through every supported exporter. Check the identifiers passed to the resolver.
Include a local reference that resembles an installable dependency and document
any difference in what the formats can represent.

Pass stored inputs through the component responsible for converting them.
Test lower-level comparisons separately with values of the types they receive.
A string such as `"false"` in a saved workflow need not be a valid operand
for a Boolean comparison.

When moving a parser or adapter, carry its regression inputs and assertions across the
move. Vary the field that selects the behaviour independently of misleading text in
other fields. For an expected absence, test the parsed value directly. Every string
ends with the empty string.
For JSON embedded in text, put a closing delimiter inside a string and a
nested value before the last valid item. Check that decoding reaches the
end of the value before filtering items by type.

For a container format, make the physical order differ from the declared
reading order. Include an unreferenced entry. Check both the selected parser
and the content passed on under the application's actual chunking settings.

For an action embedded in rendered content, start with the source text.
Use the same parser, sanitisation and renderer as the application. Verify
that a supported action reaches its handler once and that a blocked action
cannot dispatch. A hand-built node can reach a handler the parser never calls.

When a response drives both a list and a detail view, open an item
from a nonempty response produced by the server. Checking its title
in the list alone leaves fields used only in the detail view untested.

For an event adapter, exercise the event emitted by the external source and assert the
translated notification separately. A fixture that only emits the application's internal
name can keep an invalid listener green. When a dependency changes its event model,
replay both retained events and newly emitted events through each supported consumer.
Check that the same attempt receives the same outcome and that feedback cannot
become successful output.

Test listener replacement separately from unmount. Dispatch on the old
event target itself or a child still attached to it, then on the new
target. A detached child no longer bubbles to the old listener even
when that listener is still active.

When moving a command that a dispatcher matches by object identity, exercise
the real sender and receiver together. Check that one user action reaches
one handler and stops reaching it after unmount. Two independently created
commands can have identical fields and still use separate registrations.

For a guard with independent conditions, start with an accepted case and change one
condition at a time. Each refusal test MUST reach the check it names. If another condition
would still reject the fixture after that check was removed, the test cannot detect its loss.
Use the field names the caller supplies at the validation boundary. Adding the
original environment keys to a mapped configuration tests a different input.
After moving parsing into a decorator, exercise the registered route. Check
the response and whether the handler reached its service. Calling the model
directly cannot detect a missing decorator.

For a command refusal, use the registered command and assert the specific
error from its handler. Read the active selection after the failure.
An unknown command can leave the same file untouched, and an inactive
entry in that file can still contain the previous identifier.

For an ordered filter, check the entire output, including its size.
A pairwise comparison that stops at the shorter input accepts an empty
result, a matching prefix and unexpected trailing items. Include an item
that must be excluded and a selector that resolves to no input.

For a controlled editor, drive consecutive edits through the component that owns
the state. Read the committed state after the second edit and check that the first
survives. Keep that sequence when splitting tests by field. A fresh mount
for each edit cannot exercise reuse of the last successful value.
If an edit can invalidate a reference, check both the source and a dependent
consumer after confirmation and cancellation.

When a translation determines which controls appear, render it with the real
catalogue and formatter. A test double that inserts every supplied component
can hide a missing message, an incorrect namespace or a missing placeholder.

For interactions in a portal, observe the enclosing React action as well as
dismissal. A DOM listener on the render container can miss the click entirely.
Check the action count against physical clicks, including a second interaction
while the popup stays open. Even inline, observe each required boundary
directly. A native listener added to the React root after mounting and
a React ancestor can receive different clicks.

When a popup competes with a card link, verify the inner change succeeds
and the link stays idle. Activate the link separately to prove the test
can detect navigation.

For a keyboard action, mount any editor or canvas that also handles the key,
including document listeners outside the control's ancestors. Reach the control
by Tab. In separate runs press Enter and Space and assert one effect on the
intended target for each supported key. A click bypasses shortcut handling.
For actions revealed on hover, park the pointer outside the row before
tabbing through it. Check that the action becomes visible and can be invoked.
A previous pointer interaction can keep it visible throughout a keyboard test.
Direct focus skips the check that the control is reachable.

For outside dismissal, prove the pointer lands outside the popup.
Press inside as a control and repeat the outside press with dismissal
enabled. Check the close request, any action behind the overlay and
Escape independently. A full-screen popup may cover its entire backdrop.

For a layout fix, verify the visible outcome in a browser. Avoid unit assertions
on incidental style classes. If clipping can hide an action, check the action
inside its container at the affected size, before focus or a test driver scrolls
it into view. For a scrollable region, reach the action by scrolling that region.
A dialog can fit the viewport while its primary button is entirely outside it.
Reproduce the application root's stacking context before judging pointer access
to a portal. A sticky header can cover it only in the test fixture.

If the change preserves distinct layouts, verify the placement of
the same content immediately below and at the breakpoint. A narrow
viewport alone cannot catch a layout that never switches to columns.

Before checking every text rectangle against its neighbours, assert that
the text is visible and that the range has at least one rectangle. Hidden
text can retain its geometry. An empty range skips every comparison.

When placement depends on reading direction, give the overlay room on both
sides. Verify its position relative to the trigger in each direction. Test
collision handling separately at an edge. Otherwise automatic repositioning
can make a hard-coded side appear correct.

In a browser journey, perform the action through the UI and assert its observable result
on the intended resource. Scope controls to their owning dialog, row or region. A toast
or the number of matching controls across the page cannot establish which item changed.
When persistence matters, check it through a fresh read of the same resource before the
next action. For copies, assert both what carries over and what must start afresh.

**Why.** Code merged with thin tests is where review later finds the security and concurrency
bugs, and a coverage gate then fails the pull request after the fact. A fix without a
reproducing test comes back.

**Evidence.**

- `api/README.md` › Testing (mirrored layout); `web/docs/test.md` › Testing Mindset, Workflow
  ("For a behavior change or bug fix, establish the failing case first when practical").
- `8809cc036d4` feat(workflow-generator): enhance the AI auto-creation
  flow end-to-end (#38175) included `6e1340a6e2f` test: add missing tests
  to achieve 100% coverage (#38205) from `feat/enhance-dsl-generation`.
  The reference test discarded the actual parser result and injected
  a missing reference for a literal. The terminal test discarded the
  error list. #47022 checked both errors through the real validators.
- `9d5300440c4` Restore coverage for skipped workflow tests (#27018)
  replaced one exact schedule and a word-based chunk count with checks
  on starts and completion. A single unrelated chunk after the LLM
  started still satisfied the restored assertion.
- `d956b919a07` ci: fix AttributeError: 'Flask' object has no
  attribute 'login_manager' FAILED #33891 (#33896) moved six console
  suites to the application client. Direct calls had accepted reversed
  callback and binding paths and a placeholder that failed the UUID
  converter. Dispatch also exposed the encoded redirect header.
- `9f24cff9dd4` chore(web): enhance frontend tests (#29859) split
  question and answer saves across two instances. The old sequence
  expected the original question on the second save. #44825 checks that
  the last successful value survives when editing the other field.
- `3cd57bfb60c` ci: add detailed test coverage report for web (#29803)
  wrapped two asynchronous edits in `not.toThrow()`. The assertion
  finished before the save. #29881 awaited the error and checked that
  the editor stayed open.
- `1813b65acba` chore: revert jsdom update (#31353) changed two retrieval
  assertions to wait for a text box. Both tests allowed a missing submit
  button. Both assertions pass without a submission on the current page.
- `da998d09d7c` new readme slogan (#3094) replaced the English cover and
  deleted the old image. Five translated guides still linked to it.
- `b4d2d635f71` docs: Update README.md (#3577) corrected two swapped
  language links in the English guide. Ten links in five other guides
  still led to the wrong file. Both destinations existed.
- `51c8dad7532` Docs: unify language switch links across root and localized
  README files (#34201) supplied 64 missing choices across 17 guides.
  Later, #42768 added another language to just two switchers.
- `c37b4844669` docs(ar-SA): fix broken quick-start anchor in README
  (#46048) corrected the fragment but kept escaped brackets around
  the label. GitHub renders the heading permalink and no link in the
  self-hosting instructions.
- `582c73bc3b4` test: migrate residual user ORM stand-ins to real models
  (#40625) gave the upload contract tests real identities. The tests
  still choose the creator role themselves. Forcing the writer to store
  the account role leaves them green and fails both end-user service cases.
- `8815511ccb8` chore: apply flake8-pytest-style linter rules (#8307)
  made the email tests fail if validation did not raise. Using the old
  message as a pattern also let changed punctuation pass.
- `e36b1a7016f` test(graph-engine-test): modify the assert condition
  (#19041) removed a comparison that added a newline per chunk. Its
  replacement excluded two strings only inside the success event.
  An empty event sequence then passed.
- `8071c2cbc6f` test: exercise real SSE connections and synchronized shutdown
  (#43423) supplied the endpoint event and inspected the outgoing request.
  Previously an empty stream skipped the timeout check. Even with an endpoint,
  `suppress(Exception)` swallowed a failing assertion.
- `9964cc202d8` Feature add test containers batch clean document (#25287)
  caught `Exception` around both cleanup and its assertion. The fallback
  accepted either database state for all three document forms.
- `802fe70423b` test(web): remove Base UI component mocks (#39877)
  exercised the real credential picker but dropped the case with
  duplicate labels. Selecting the first matching label passes the
  remaining distinct-name cases.
- `534dd50d148` fix(e2e): replace non-UUID workspace IDs in auth/use.e2e.ts
  and global-flags.e2e.ts (#37266) also changed two refusal cases to
  `auth use`. The dispatcher registered `use workspace`. One case only
  searched the configuration text for the previous workspace ID.
- `6f48af2610b` Refactor OpenSearch config to separate use_ssl and verify_certs
  flags (#20075) passed model fields from the factory while the joint
  validator looked up the environment names.
- `6411d6235cb` refactor(service_api): dep-inject query params with
  @model_validate (#41562) tested pagination on the model. All four
  rejection cases still passed with an undecorated method because two
  reads of the same Python bound method can return different objects.
- `5ebeb34feb5` fix(web): forward csp nonce to theme script (#35960)
  passed a request-specific value to the theme provider. Setting it on the
  forwarded headers too late can leave the response policy intact while
  the renderer receives no value.
- `1ef9a1ed378` fix(web): limit the pricing dialog to Cloud deployments
  (#46262) checked two other editions immediately after rendering.
  Both assertions passed in isolation with the gate removed. The full suite
  failed in a different case that expected the dialog to be loading.
- `9d920ce8bb1` refactor(web): read tool actions, code defaults and log
  rows from queries instead of copies (#47134) placed a language change
  inside `waitFor`. Repeating it after both defaults arrived hid the result
  of a single change while one request was pending.
- `04f90267246` fix(web): show unavailable state for disabled Web Apps
  (#39392) replaced an admin-only toggle check with a published workflow
  and a visitor reloading it after each change.
- `b466d8da92a` fix(web): resolve no-unused-vars lint warning in index.spec.ts
  (#29273) renamed an attempt counter the test never read. The test passed
  an already started promise and did not assert a second invocation.
- `80b34b5ab69` test: use real trace records and SDK span values
  (#43150) added a second node after a span build failed. The test
  caught an early exit. Its ordered stub still returned the expected
  span if the builder received the first node twice.
- `d28b99ef6d9` test: use real generation events and trace managers
  (#43175) preserved a legacy event with null outputs. The speech
  test checked that it triggered no synthesis. Both an early finish
  and an error terminal also met that condition.
- `980b0601c2e` test(web): exercise rich renderers and tool controls in
  Browser Mode (#46171) checked the dimensions and three finder pixels
  of each exported QR image. Both tests still passed when the encoded
  URL pointed to a different site.
- `d9d4b726695` fix(web): extract static React components and eliminate
  static-components suppressions (#47663) centralised CSV downloads and
  checked the optional UTF-8 BOM through `Blob.text()`.
- `5e1038ec360` fix(web): use the supported ECharts React core export
  (#47452) moved three consumers and their test doubles to a public subpath.
  Both files still exist in the installed package.
- `e45d5700ec2` Fix vs code and using min version after bump @remixicon/react and
  @monaco-editor/loader (#27008) switched to hashed worker assets.
  `4bb00b83d9f` fix: Downgrade @monaco-editor/loader to v1.5.0 (#27282)
  restored the directory layout with Monaco 0.52.2.
  `9fed2dc065f` fix: Code editor throws dozen of errors (#28500)
  added the origin to the editor's asset URL.
- `79ab6c2ecd5` test(cli/e2e): add ErrorBody contract tests for
  error.server structure (#37518) checked hint priority in JSON with no
  competing server hint. Reversing the text formatter's priority leaves
  the JSON hint unchanged. The separate formatter unit test exercised both.
- `14b9ae4dd3c` fix(agent)!: fail closed when DIFY_AGENT_API_TOKEN is
  unconfigured (#48005) checked the refusal across private routes. The positive
  controls with empty bodies also pass on a 422 or a downstream 503.
- `11883543d18` fix(api): include node plugins in DSL dependencies (#42816)
  collected direct and nested references in app, pipeline and snippet exports.
  Tool nodes still pass through exporter-specific handling.
- `194bc604295` fix: split dir for opendal tests (#11627) gave the file
  backend a separate root but chose the saved object's path as the
  download destination. Even a byte comparison there would pass without
  downloading anything.
- `d32fb3f57d1` fix(agent): allow scoped Landlock REFER for Local snapshots
  (#44880) checked the result of linking and moving separate files. In
  `5b63b2940e9` fix(agent): fall back to Landlock V1 when the kernel lacks ABI v2
  (#46739) the V2 helper links the paths first. Renaming one name to another
  name for the same file can return success and leave both in place.
- `33fe3ac7ac3` — more than 3 000 lines of behaviour-level tests added in one commit after review
  found a scope bypass, a replay race and a cache-ordering bug in thinly tested code.
- `2ab88fd274` refactor(api): rebuild console KnowledgeFS controllers as capability slices
  (#48014) — captured status, response, credential issuance and forwarded requests before the
  rewrite and compared each case with that baseline afterwards. The 336 async import
  cases targeting the sixth or seventh remote call made only two or four calls.
  All matched the corresponding baseline without an injected error.
- `ddf6192643` cleanup: remove temporary boolean test files from root
  directory (#24610) deleted probes that passed strings directly to the
  comparison functions. The enclosing processor converted these inputs
  before comparison, including each member of a list.
- `1e3cf51bdc5` refactor(rag): change epub parser (#44836) replaced the
  local converter download with an in-memory reader. Its fixture put the
  second chapter first in the archive and left navigation outside the spine.
- `7c343315797` fix(rag): strip URL query/fragment before deriving file suffix in
  load_from_url (#43338) separated the path from other URL components and compared
  exact suffixes. `04aee9d9065` fix(rag): identify DOCX images by relationship type
  (#44905) tested both a differently named image and metadata named like an image.
  `5d50d5fe8d9` refactor(api): isolate knowledge retrieval application boundaries
  (#44483) retained both routing decisions but lost those contrasting cases.
  It also moved a parameterised publish rollback test inside a test of the
  same name. Only the outer service failure runs. The authorisation case
  also checked how the controller translated the exception.
- `887245bda30` test(api): bring three indexing and timeout task tests under
  strict pyrefly (#45630) corrected a call inside a callback that still
  expected a session the task never passed. The task caught the error and
  the assertion that no summary was queued passed without deleting a dataset.
- `3505516e8e3` fix: missing i18n translation for Trans (#30353) supplied the
  namespace separately from the key. With a different namespace the rendered
  sentence loses both links, even though the component still supplies them.
- `fe3600f149d` fix(web): prevent dataset tag popup from triggering card
  navigation (#42269) stopped clicks inside the popup. Its tests observed
  document clicks without mounting the card.
- `9c5d76c2994` refactor(web): rely on QR panel containment (#40352) checked
  bubbling on the render container. The panel now opens in a portal.
  `c53bc6183cc` fix(web): remove unnecessary jsx-a11y inline disable directives
  (#47682) switched the retry test from a React ancestor to a native listener
  on the root. This changed which propagation guard the test exercises.
- `e4420227b5b` fix(web): make the scroll-to-node action a button (#40214)
  checked both keys with React Flow mocked. Mounting the canvas lets its pan
  shortcut cancel Space even when the focused button is outside the canvas.
  `05df9513739` fix: rag pipeline accessibility (#42589) mounted the pan
  listener and isolated both the trigger and the option in the portal.
- `3d8316333f3` fix: keep body background consistent on overscroll (#37909)
  directed visual changes to browser checks. `5253ee2f082` fix(web): keep dialogs
  within the viewport on narrow screens (#45668) removed local width caps.
  `ee250dcb94e` fix(web): keep every dialog within the viewport through its
  styling contract (#45686) checked allowed sizes at lint time. The code
  generator retained a fixed-width inner column behind a clipping surface.
- `53c998abd7b` fix(web): synchronize locale direction and support RTL primary pages
  (#44621) centred the menu trigger and compared the submenu bounds in both
  directions. The carousel tests also checked the selected slide's actual position.
- `e072b7dafab` Chore: remove unused variable pruned_memory (#23514)
  also moved the required field check ahead of file lookup in five handlers.
  The count still measures distinct field names. Two file parts named `file`
  reach the console and dataset parsers as a single key.
- `28185170b0d` test: split merged API test modules and remove F811 ignore (#35105)
  removed a repeated test class and a repeated method. Three definitions disappeared
  from the source. Their bodies were duplicates and both revisions collected 261 cases
  from the affected modules.
- `4f066454d06` fix(markdown): Ensure abbr: links render correctly in
  react-markdown v9+ (#20648) addressed link handling in the previous
  renderer. The current helper and link tests accept that scheme in isolation.
  The chat renderer shows the label with a blocked marker instead.
- `38e59524177` Fix/agent react output parser (#2689) accepted plain tool arguments.
  `d70bd4aaa44` fix tool_inputs parse error in message that in CoT(ReAct) agent
  mode (#2949) handled failure to decode them during replay. Valid JSON scalars
  can still reach a dictionary lookup.
- `4dccdf9478c` Ensure suggested questions parser returns typed sequence
  (#27104) filtered the decoded items but stopped at the first closing
  bracket. #44916 let the JSON decoder determine the array boundary.
- `67f7a5517a5` fix(api): anchor JSON extraction on brackets in parse_json_markdown
  (#41959) preserved backticks in values. `87ce88721d4` fix(libs): reject non-dict
  output in parse_and_check_json_markdown (#45225) stopped accepting a string just
  because it contained an expected key. The classifier uses a separate Graphon parser.
- `a7985343379` fix(web): fix unit promotion in formatNumberAbbreviated (#27918)
  checked rounding across two unit boundaries. `5fd06fafe0b` test(web): remove
  low-value unit tests (#39193) dropped those cases. The old formatter passes the
  remaining examples while still displaying `1000k` and `1000M` at those boundaries.
- `a11574be99` test(api): move Jinja2 special-character regression to unit tests (#46694)
  retained the multiline input and ran the generated scripts through the response parser.
  `bdbe2d0120` test(api): avoid redundant Sandbox calls in Jinja2 tests (#46851)
  checked exact output framing locally and retained one real template request.
- `b325597d29d` test(e2e): consume agent service API SSE incrementally
  (#38634) rejected an early close and retained the events alongside
  the assembled answer. The knowledge step searches both. A matching
  passage in the last event can therefore pass with an unrelated answer.
- `be18b103b7` fix: set method to POST when body exists (#14523) (#14524) only marked
  data present when a method was already supplied. A body alone still defaults to GET.
- `c9380bc12af` refactor(web): clear react/only-export-components and no-barrel-files
  suppressions (#47671) moved the prompt picker's insert commands out of React
  components. Both the picker and the Lexical plugin import the same instance.
- `8581a681746` refactor(web): drop headless-ui, migrate overlay to dify-ui
  (#35963) called a click on the preview dialog a backdrop click. The
  same click leaves the dialog open with outside dismissal enabled.
- `c25b439d8b6` fix: improve snippets list accessibility (#41579) measured
  reflow inside a narrow list. The fixture omits the page root's `isolate`.
- `47b92be2c68` fix(web): drop redundant cursor-pointer and turn click-only divs
  into buttons (SNP-1321) (#47478) converted Notion Preview to a button.
  `e4f5153090f` fix(web): eliminate all jsx-a11y oxlint suppressions (#47670)
  also made the row's disclosure a button. Preview still requires hover.
- `8fbbfbc243` fix(web): register audio listeners on real media events (#37841) changed the
  simulated browser input to `loadeddata` and preserved `loaded` as the application callback.
- `d5d4aa93a28` fix(agent): upgrade Pydantic AI to handle late tool call names
  (#47767) also changed the representation of retries. Both a legacy retry prompt
  and a retried tool return must close the original attempt as failed.
- `c7e3f5a324` fix(knowledge): only batch-enable segments whose indexing completed (#44017)
  added a regression case for incomplete indexing. The later enabled-state filter also
  rejects the same fixture, so it can now pass without checking completion.
- `e966317ea28` test(api): bring the list operator node tests under strict
  pyrefly (#46308) replaced an unconditional mock return with a real
  variable pool. A wrong source now fails, but the remaining comparison
  still accepts incomplete results.
- `3c031c7f1db` test(web): exercise workflow panel edits through real node owners
  (#44630) subscribed the panel to graph changes. After adding a condition and
  removing an older one, the new condition had to survive. Removing a referenced
  output also exercised the downstream selector.
- `4410f1f39f` test(e2e): assert agent duplicate result instead of removed toast (#43834)
  checked the named copy in the roster. `6f2e4d72d3` test(e2e): align duplicate Agent publish
  state (#40108) checked that the source was published and the copy was not.
- `eab9a8b4515` feat(builder): introduce Dify App Builder (#47022)
  integrated the separate outcomes for an empty proposal and invalid
  input from #44572. In #44575 a generated reference to an undeclared
  Code output had been silently redirected to the only declared output.
  The corrected selector remains intact for the validator to reject.
- `90d6046345a` fix: gate Agent access until first publish (#40105) enabled
  both surfaces on first publication. Republishing after the owner disabled
  one surface had to preserve that choice. Explicitly enabling it during
  test setup would have hidden a missing first-publication default.
- `06482af260` test(e2e): stabilize Agent access toggles (#41282) checked both the visible
  state and the corresponding persisted setting for each access surface.
- `ed959f8ea50` refactor(api): log console knowledge rate limits through the service session
  (#48554) — moving the quota message to the service preserved the HTTP response but broke the
  Web catalog test, which only read the controller. The test checks both message sources, and
  both the CI path filter and Vitest's changed-file runs track them as inputs.
- `codecov.yml` (per-flag project status, 1 % threshold);
  `.github/workflows/knowledge-fs-ci.yml` › "Enforce Dify KnowledgeFS focused coverage" — an
  example of a per-area coverage gate.

**Test case.** `web/app/components/base/audio-btn/__tests__/audio.spec.ts` ›
“should forward registered audio events to callback”.
`api/tests/unit_tests/services/workflow_generation/test_runner.py` ›
`test_collect_unresolved_refs`, `test_workflow_without_end_reports_missing_terminal`.
Check `{{#unknown.var#}}` alongside `{#unknown.var#}`. Only the first
should report an unknown node. Disabling reference collection or
returning an empty error list must fail the corresponding test.
`api/tests/unit_tests/controllers/console/auth/test_data_source_oauth.py` ›
`test_callback_parses_query_and_returns_flask_redirect` and
`api/tests/e2e_tests/containers/controllers/console/auth/test_data_source_oauth.py` ›
`test_oauth_callback_missing_code`.
Gap: send both path orders through the application client. Only the
registered callback should redirect. Check the encoded space in
`Location` and verify the rejected path never invokes the provider.
`web/app/components/datasets/hit-testing/__tests__/index.spec.tsx` ›
“saves retrieval settings, submits a query, refreshes history, and renders results”.
Removing the submit click fails at the request check. The selected retrieval
settings, returned document and chunk count are also asserted.
`api/providers/vdb/vdb-opensearch/tests/unit_tests/src/dify_vdb_opensearch/test_opensearch_vector.py` ›
`test_config_validation_for_aws_auth_and_https_fields` adds two environment
keys to a model dump. Gap: run the same rejection through `OpenSearchVectorFactory`
using only its `secure` and `verify_certs` fields. Stop before creating a client.
`api/tests/unit_tests/controllers/console/explore/test_saved_message.py` ›
`test_get_rejects_invalid_query` exercises another paginated route. With
`limit=0` it receives 422 and pagination never runs. Injecting a default
model without reading the query changes that to 200 and one call.
`web/app/components/datasets/create/step-two/__tests__/index.spec.tsx` ›
"serializes edited delimiters and cleaning rules, then restores server defaults on reset".
Gap: paste four backslashes followed by `t` as the delimiter. Include
a literal backslash followed by `t` and a real tab in the document.
The current splitter cuts at the former on creation and at the latter
after saving the unchanged settings. The chunk count stays the same.
Gap: render `docs/ar-SA/README.md` and follow the quick-start link from
the community edition list item. Removing only the bracket escapes in a
control produces a link to the intended heading.
Render `README.md` and each translation it links to. Resolve images relative
to the referring file in the proposed tree. Delete the shared cover as one
control, then swap the French and Klingon targets in one translation as
another. Remove one language choice while leaving its target in place.
Check that all three faults are detected independently.
`api/tests/unit_tests/core/base/tts/test_app_generator_tts_publisher.py` ›
`TestAppGeneratorTTSPublisher.test_runtime_ignores_node_succeeded_without_output`.
Gap: enqueue the legacy event, a valid node with unique text and the
end marker. Expect that text exactly once and a successful terminal
after the audio. Replacing the skip with either an early exit or a
failed lookup must break the test.

`api/tests/unit_tests/libs/test_helper.py` › `test_email_with_invalid_email`.
Gap: make the validator drop the parentheses from `()@example.com`
in the error or replace the period in the domain with `X`. Both
changes still pass the message check.

`web/app/components/base/prompt-editor/plugins/draggable-plugin/__tests__/index.spec.tsx` ›
"follows root replacement and detaches listeners when the plugin unmounts".
Gap: attach a fresh draggable block to the previous root after replacement.
Removing the old listener only on unmount still passes the detached block
check. Moving over the fresh block then opens the new editor's menu.

`api/tests/unit_tests/core/mcp/client/test_sse_client.py` ›
`test_sse_client_timeout_configuration`, `test_sse_client_queue_cleanup`.
Change the configured read timeout to 301 while keeping the expected
value at 300. Check that the request is recorded and the mismatch fails.

`api/tests/unit_tests/tasks/test_batch_clean_document_task.py` ›
`test_batch_cleanup_delegates_once_with_original_task_contract` checks dispatch.
Gap: seed a segment for each document form and verify removal on success
through a fresh read. The old test also passed with a no-op or an unexpected
`RuntimeError` in place of the task.

`cli/src/commands/use/workspace/index.test.ts` ›
“refuses a workspace the account does not belong to and keeps the old pin”
checks the error and reads the active workspace from the session.

`web/app/__tests__/layout.spec.tsx` ›
“makes runtime configuration available on html before head scripts”.
Gap: run the proxy for two requests and compare the policy, the forwarded
request header and the nonce on the rendered theme script. Import the theme
provider with browser globals absent.

`api/tests/unit_tests/services/test_file_service.py` ›
`test_actor_upload_preserves_explicit_tenant_creator_and_source` checks
the saved role for each actor with and without a source URL.

`web/app/components/billing/pricing/__tests__/dialog.spec.tsx` ›
“ignores the pricing URL on %s”.
Gap: preload the pricing dialog and wait for the render to settle.
With the edition check removed both cases now display the dialog.
Keep a separate test for clearing the URL during a pending import.

`web/app/components/datasets/list/dataset-card/__tests__/index.browser.spec.tsx`
› "makes the whole card the entry while footer details and tags stay separate controls".
Also choose an existing tag and close the picker. Check one binding request,
no link click or route change, then activate the link with Enter.
`web/app/components/workflow/nodes/_base/components/editor/code-editor/__tests__/lazy-loading.spec.tsx`
› "shows the loading skeleton before the Monaco chunk resolves, then configures
loader and renders editor".
Gap: remove the origin. The mocked test still passes and Chromium displays the editor,
but the worker cannot resolve `tsWorker.js`. At the root and under `/console`,
ask the JavaScript worker for syntax diagnostics before and after correcting
`const x = ;` to `const x = 1;`.
`web/utils/csv.spec.ts` › "exports CSV data with UTF-8 BOM and appends the .csv extension when omitted".
Gap: export the same rows with and without the BOM. Check for the three extra
bytes `EF BB BF` in the first output. Happy DOM retains the marker in
`Blob.text()`. Chromium returns identical text for both files.
`web/app/components/base/qrcode/__tests__/index.browser.spec.tsx` ›
“exports the rendered QR image with default labels” and
“exports the rendered QR image with custom caller labels”.
Gap: scan each downloaded PNG and assert the destination. Changing
only the encoded URL must fail the corresponding assertion.
Gap: wrap the component in a parent with a React click handler. Open with Enter,
reset the count and click the scan label. In Browser Mode the panel stays open,
the original container sees no native click and the parent receives the same
native event twice. Check the real caller's action separately.
`web/app/components/workflow/run/retry-log/__tests__/retry-log-trigger.spec.tsx`
› "should forward retry details and stop parent clicks".
Gap: add a React ancestor and confirm one capture and one detail action.
Removing only `stopPropagation()` lets the ancestor run. Removing only
`nativeEvent.stopImmediatePropagation()` lets the root listener run.
A native listener on the body misses both regressions.

`web/app/components/base/markdown/__tests__/markdown-utils.spec.ts` ›
“allows permitted schemes (http, https, mailto, xmpp, irc/ircs, abbr) case-insensitively”,
`web/app/components/base/markdown-blocks/__tests__/link.browser.spec.tsx` ›
“sends decoded chat actions from the native keyboard focus order”.
Gap: specify whether the legacy action is supported and assert that decision
from a complete reply and from the same reply streamed in parts. Include a
supported action as a positive control.

`web/app/components/base/prompt-editor/plugins/component-picker-block/__tests__/hooks.spec.tsx`
› “keeps prompt groups in menu order and routes each selection to its own command”,
`web/app/components/base/prompt-editor/plugins/query-block/__tests__/index.spec.tsx`
› “should unregister insert and delete commands when unmounted”.
Gap: select Query with both the picker and its plugin mounted in one editor.
Expect one query node. A freshly created command with the same name must leave
the editor unchanged.

`web/app/components/app/log/__tests__/empty-element.spec.tsx` supplies the links
directly in a translation stub. Gap: render the message in English and Chinese
with a public site token. Check both links by accessible name and destination.
Change only the namespace to one without the message and verify that the check
detects the missing links.

`web/app/components/datasets/common/image-previewer/__tests__/index.spec.tsx`
› “keeps the preview open on content clicks and closes from the close button”.
Gap: in Chromium, give a dialog a visible margin. Check that the point there
hits outside the popup. Press it with and without draft protection. Only the
unprotected dialog should request close. Neither press should activate the
control underneath. See DIFY-UI-05.

`api/tests/e2e_tests/contracts/core/workflow/nodes/test_list_operator.py`
› `test_filter_files_by_type`.
Gap: keep the three expected filenames fixed. Separately select no types,
limit the result to two and allow audio too. All three variants still
pass with `zip(..., strict=False)`.
`web/app/components/base/notion-page-selector/page-selector/__tests__/index.spec.tsx`
› “should call onPreview when preview button is clicked”.
Gap: tab past a parent page's checkbox and disclosure in Chromium. With the
pointer over the row, Enter previews that page. With the pointer elsewhere,
Tab skips Preview entirely. Check that preview neither selects nor expands it.

`web/app/components/workflow/header/__tests__/scroll-to-selected-node-button.spec.tsx`
› “dispatches a scroll request for the selected node” checks a click.
Gap: in Chromium mount the real canvas with the header action. Tab to it and
count `workflow:scroll-to-node` events for the selected node. Enter sends one,
Space sends none. Also check that Space over the canvas still starts panning.
`web/app/components/workflow/nodes/knowledge-base/components/chunk-structure/__tests__/selector.spec.tsx`
› “should expose one custom trigger and open it from the keyboard”.
`packages/tooling/plugins/eslint/hint-content.test.ts` ›
“keeps dialog sizes within the viewport bound owned by the surface”.
Gap: open the code generator at widths of 390 and 640 CSS pixels. Before
focus moves, check that Generate is inside the dialog and receives pointer
events at its centre. At 390 pixels the entire button starts outside the dialog.
`web/app/components/app/configuration/config/automatic/__tests__/generator-reflow.browser.spec.tsx`
exercises 320 CSS pixels. Gap: generate a result at 1,279 and 1,280 pixels.
In English, verify it is below the instructions at the first width and
to their right at the second. A permanently stacked layout still passes
the 320-pixel case.
`web/app/components/snippet-list/__tests__/reflow.browser.spec.tsx` ›
“keeps the real filters, search, create action, and card overflow-free with 320 CSS pixels available”.
Gap: open Creators and click the first option. In this fixture the header
intercepts the click. Restoring just the isolation from `web/app/layout.tsx`
lets the option receive it. See DIFY-UI-05.
`web/app/components/app/app-access-control/__tests__/group-picker-layout.browser.spec.tsx`
› “keeps a long group path between search and the next selectable row”.
Gap: hiding the path with `visibility: hidden` preserves the rectangles.
Check the path itself for visibility before measuring it.
`web/app/components/header/account-menu/__tests__/focus.browser.spec.tsx` ›
“opens the appearance submenu toward the reading direction in %s”.
`web/app/components/app/overview/__tests__/app-chart.spec.tsx` supplies a
chart double. Gap: load `echarts-for-react/lib/core` from the web workspace
with the application's resolver and render a minimal chart. Node rejects
the previous `echarts-for-react/esm/core` path before loading the file.
`web/app/components/workflow/nodes/code/__tests__/use-config.spec.ts` ›
"loads %s defaults and preserves language across subsequent edits".
Gap: with Python defaults ready, select Python once and then resolve the
JavaScript request. Check the language, code and variables together in
both the app and pipeline editors. The graph currently keeps JavaScript
code and variables under the Python selection.
`e2e/features/apps/web-app-service.feature` ›
"Disable and restore a published workflow Web App".
`api/tests/e2e_tests/contracts/core/workflow/graph_engine/test_tool_in_chatflow.py`
› `test_tool_in_chatflow` checks completion, joined chunks and final output.
Gap: with two exclusive branches, emit the wrong branch only in the stream,
omit the terminal event, then send an empty answer. Each mutation must fail.
Gap: in a parallel run, swap the independent start events and split one
chunk. Both variants should pass. Keep the final answer correct but
attribute every required chunk to a sibling or move them past completion.
Both variants must fail.
`e2e/tests/service-api-sse.test.ts` ›
“rejects a stream that closes before a terminal event”.
Gap: pass the parsed result through the knowledge step in
`e2e/features/step-definitions/agent-v2/access-point-service-api.steps.ts`.
An answer split across messages should pass. A match only in
`message_end.metadata.retriever_resources` or removed by
`message_replace` must fail. Today both cases pass.
`web/utils/index.spec.ts` › “returns the resolved value or the final rejection”.
Gap: the test observes the final value. The helper recursively awaits
the same promise. Test the actual number of operations and distinguish
a single attempt from recovery after an initial failure.
`dify-agent/tests/local/dify_agent/server/test_app.py` ›
`test_create_app_allows_authenticated_control_plane_post_routes`.
Gap: verify the downstream handler was reached with a valid request. A 503
can come from either configuration check. Verify the reason separately.
`api/tests/unit_tests/tasks/test_document_indexing_update_task.py` ›
`test_skips_summary_when_dataset_is_removed_after_indexing`.
Gap: verify completed indexing and an absent dataset independently of the
queue assertion. The current callback accepts the lease arguments.
`api/tests/unit_tests/services/test_app_dsl_service.py` ›
`test_extract_workflow_dependencies_skips_workspace_tool_providers`,
`api/tests/unit_tests/services/test_snippet_dsl_service.py` ›
`test_extract_dependencies_from_workflow_graph_covers_plugin_and_model_nodes`,
`api/tests/unit_tests/services/rag_pipeline/dsl/test_adapters.py` ›
`test_tool_trigger_and_agent_nodes_need_their_plugins`.
Gap: for the same workspace API or workflow tool, app and snippet extraction
omit the local ID. The pipeline adapter passes it to the plugin resolver with
a `langgenius/` prefix. Check which providers the pipeline format admits.
Gap: in `api/tests/unit_tests/extensions/storage/test_opendal_storage.py`
› `TestOpenDAL.test_download`, download to a new sibling of the storage
root. Skipping the download must leave the destination missing and fail
the test.
`dify-agent-runtime/tests/acceptance_test.go` › `TestLandlockReferScopes`.
Gap: in `dify-agent-runtime/internal/landlock/landlock_linux_test.go` ›
`TestRestrictV2Refer`, move a fresh source to an absent destination and check
that the source disappeared and the destination has its contents.
`api/tests/unit_tests/controllers/console/test_files.py` › `test_too_many_files`,
`api/tests/unit_tests/controllers/service_api/dataset/test_document.py` ›
`test_document_file_and_metadata_inputs_are_validated_before_service_calls`.
Gap: repeat the multipart field name with different contents. Both parsers
currently select the first part without reporting the second.
`web/app/components/workflow/nodes/code/__tests__/panel.spec.tsx` ›
“handles removal %s through the real confirmation dialog”,
`web/app/components/workflow/nodes/knowledge-retrieval-v2/__tests__/use-config.spec.ts`.
Gap: clear the last legacy tag and check that the saved node omits the empty filter
object. Then edit a different field and check that the filter stays absent.
`api/tests/unit_tests/services/test_message_suggested_questions_parser.py` ›
`test_parse_suggested_question_payload`. For `["A]", ["nested"], "B"]`,
expect both outer strings in order.
`api/tests/unit_tests/libs/test_json_in_md_parser.py` ›
`test_parse_json_markdown_backtick_inside_string_value`,
`test_parse_and_check_json_markdown_rejects_non_dict_object`.
Gap: replay both through the installed question classifier. Check the selected ID
or the documented refusal. In
`api/tests/unit_tests/core/agent/test_base_agent_runner.py` ›
`test_organize_history_reconstructs_tool_flows`, also store a JSON number, null,
array and quoted string separately as inputs and observations. Check recovered
arguments and responses. A malformed string alone misses these cases.
Ruff `F811` checks redefinitions. Gap: merge two modules containing same-named tests
with different refusal assertions. Require both refusals in the collected suite, even
when adding an unrelated case would restore the original count.
`api/tests/unit_tests/controllers/console/app/test_workflow.py` ›
`test_publish_workflow_rolls_back_on_service_failure`.
Gap: require separate collected cases for `RuntimeError` and
`WorkflowToolEndUserAuthError`. After a flushed write, check propagation
of the first exception, conversion of the second to `BadRequest` and
rollback in both cases.
`api/tests/unit_tests/core/helper/code_executor/jinja2/test_jinja2_transformer.py` ›
`test_renders_template_with_special_characters`, `test_renders_safe_template`.
`api/tests/e2e_tests/containers/workflow/nodes/code_executor/test_code_jinja2.py` ›
`test_jinja2_with_code_template`.
`web/app/components/workflow/nodes/http/components/__tests__/curl-import-dialog.spec.tsx`
› “should parse raw payloads and preserve equals signs in the body value”.
Gap: assert the method with a body alone, with an explicit override and with neither.
The first case must exercise inference without a request-method flag.
`api/tests/unit_tests/tasks/test_enable_segments_to_index_task.py` ›
`test_enable_segments_skips_segments_that_are_not_completed`. Gap: keep the segment enabled,
change only its status and verify neither the main index nor summaries are enabled.
Use the completed, enabled segment as a positive control.
`web/utils/format.spec.ts` › “abbreviates %s as %s”. Gap: check that rounding
999999 and 999999999 promotes the unit to `1M` and `1B` respectively.
`api/tests/unit_tests/factories/test_variable_factory.py` ›
`test_build_segment_boolean_type` checks the typed values.
Gap: apply `contains` to a Boolean array with saved operands `"false"`
and `"0"`. Use arrays with and without a false entry. Verify the converted
operand and the decision through the condition processor.
`api/tests/unit_tests/libs/test_epub.py` ›
`test_partition_epub_preserves_spine_order_and_title_chunking`.
The test disables merging short sections. The local extractor combines
these two chapters at its default limit. Verify reading order in both.
Gap: call `ExtractProcessor.load_from_url` directly with the same bytes
and attachment filename. With no URL suffix, `application/epub+zip`
currently selects the text extractor. The web reader rejects this media
type before dispatch.
`api/tests/unit_tests/services/extraction/test_processor.py` ›
`test_load_from_url_builds_temp_file_with_correct_suffix`. Gap: compare the exact
suffix, including absence, for a path with a query or fragment and for a misleading
extension found only outside the path.
`api/tests/unit_tests/core/rag/extractor/test_word_extractor.py` ›
`test_extract_images_from_docx`. Gap: include a non-image relationship with `image`
in its name and assert the writer receives no bytes for it.
`api/tests/unit_tests/core/app/apps/agent_app/test_app_runner.py` ›
`test_tool_retry_uses_stable_call_identity_and_records_failure_without_quota`.
`api/tests/unit_tests/core/workflow/nodes/agent_v2/test_tool_activity.py` ›
`test_retry_prompt_result_marks_call_failed`,
`test_retried_tool_return_through_adapter_fails_call` check the failure and empty output.
`api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_baseline_covers_exactly_the_cases`, `test_route_behaves_as_recorded`. These compare the
listed cases with the baseline. Gap: compare the registered routes with the case table so
omitting a route from both cannot pass.
`api/tests/unit_tests/controllers/console/knowledge_fs/test_source_imports.py` ›
`test_route_behaves_as_recorded`. Gap: start from `async_import/k0/plain`,
inject a conflict at the fourth remote call and verify the 409 and absence
of a queued task. The case targeting call seven still returns 202 and queues one.
`api/tests/unit_tests/controllers/console/datasets/rag_pipeline/test_rag_pipeline_workflow.py` ›
`test_datasource_stream_resolves_the_route_snapshot_and_parameter_values`
uses an empty page list.
`web/app/components/datasets/documents/create-from-pipeline/preview/__tests__/web-preview.spec.tsx`
› "shows the selected page source and content and closes its preview".
Gap: stream a completed crawl with one page through the published
route. Open Preview on that row. The event carries `content` while
the preview reads `markdown.length` and throws before rendering the body.
Gap: the unit test in `web/features/new-rag/create/__tests__/page.spec.tsx` ›
“previews and persists a declaration-driven website datasource without a root URL”
mocks success. Replay its request in `api/tests/unit_tests/controllers/console/knowledge_fs/test_source_previews.py` ›
`test_route_behaves_as_recorded`. Flask returns 400 without `parameters.url` and 202 with it.

`api/tests/unit_tests/controllers/console/workspace/test_network_access_group.py` ›
`test_all_network_access_group_routes_declare_rbac_permission`. Gap: nothing checks that a new
file under `api/services` or `api/repositories` has a test module at the mirrored path.
`e2e/features/agent-v2/agent-edit.feature` › “Duplicated Agent inherits configuration
without changing the original Agent”. `e2e/features/agent-v2/access-point.feature` ›
“Web app access can be disabled and restored from Access Point” checks the disabled
state again after republishing and refreshing. Gap: disable only API
access, republish, then reload both settings. Repeat with only Web app
access disabled. Assert both values in each case.

`api/tests/unit_tests/services/dify_builder/test_fix_cognition.py` ›
`test_empty_repair_preserves_permission_reason_without_validation_or_retry`,
`test_malformed_repair_is_schema_invalid_not_empty_proposal`.
`api/tests/unit_tests/services/dify_builder/test_edit_plan_generation.py` ›
`test_non_actionable_edit_is_explained_without_schema_retry`.
`api/tests/unit_tests/services/workflow_generation/test_runner.py` ›
`test_illegal_outputs_are_not_guessed_from_alias_or_sole_declaration`.

`cli/src/errors/format.test.ts` › "renders code, message, details, hint, request and status in v1 order".
Gap: give one error distinct local and server codes and distinct singular
hints. Expect the server's code and the local hint in text, then omit
the local hint and check the fallback. Check the JSON fields separately.
`web/app/components/datasets/documents/create-from-pipeline/data-source/base/credential-selector/__tests__/index.spec.tsx`
› "selects another credential and reflects the controlled value after closing the popup".
Gap: repeat with two credentials named alike. A lookup by label passes
the current tests but returns the first ID for a click on the second.

### DIFY-TEST-04 — Test races, refusals and the guarantees an optimisation must preserve

**Rule.** A fix for a race, a replay or a stale read MUST add a test that interleaves the two
actors at the point of the bug (a hook between the read and the write, a second presentation
before the first commits, two real concurrent callers) and a test of each refusal's observable
result (status, code, what was not written).
Test both sides of a queue handoff together. Enqueue after the last
empty read but before release, then release after the producer reads
the active flag but before it appends. Inspect pending work, published
messages and the flag together. Also let two producers observe an idle queue.
For a unique-key race, let a second transaction commit the competing row.
Inserting two copies in one transaction tests constraint failure, but neither
copy can survive its rollback. Check the winner, unrelated writes in the
losing batch and the result on retry.
When each concurrent worker requires a private session, hold at least
two workers at a barrier after acquisition. Compare their session
identities with each other and with the caller’s. Match observations
by work item. Independent callbacks can arrive in either order.

For concurrent edits, exchange the changes from two independent replicas.
Test both distinct keys and two locally valid edits claiming the same key.
Check agreement, then consume the merged value. Replicas can agree on a
state that violates a uniqueness constraint or changes a field's type.

Before asserting that a stale response had no effect, establish that the
consumer processed it or deliberately dropped it. Wait for that operation
and let the UI commit. Resolving a mock and awaiting a fixed number of
microtasks can leave the assertion ahead of the handler. Verify that the
test detects removal of the guard.

For a batch retry, verify the submitted IDs, the work dispatched and
the result after the status query settles. Keep the failure count fixed
while changing the failed IDs. Also return an unchanged failure and a
failed status read. Recovery from a failed read MUST retry that read
without submitting a mutation against an unknown set.

Test cancellation and result isolation separately. Drop the last subscriber
to check cancellation. Then keep an observer on the old query, switch the
view and let both requests succeed in reverse order. Confirm the old cache
entry received its result before asserting that the new view stayed current.

For a lifecycle replay, first verify that setup, cleanup and setup actually ran.
Exercise a change of input separately from a replay with the same input.
A single request may already have been cancelled by cleanup.
Check which subscription is live after replay. Deliver the same event to the
retired and current handlers separately and assert one effect from the current
handler. Counting setup calls cannot distinguish a successful reconnect from a
leak. When deduplicating reads, change the destination while a read is pending.
Check that the new destination loads and owns both the visible rows and cursor.

For bulk writes and deletes, verify membership after each operation
through an independent read. Seed an unrelated item and keep it through
the deletion. Assert the added identities before deleting them. Cleanup
of the whole collection can hide both skipped and overbroad deletes.

When writers can reuse published data, test a sequential hit and two simultaneous
misses. A shared lookup identity does not give either writer exclusive ownership of
the stored bytes. Commit one writer, abort or clean up the other, then read the
survivor's content through its persisted reference. A surviving row alone is insufficient.

An optimisation MUST test both the result and the work it removes. Compare observable values,
order and side effects against the contract or a reference path, then count the operations
at the boundary being optimised. To check a remount, track the DOM element and
focus across updates. A new object can still render into the same element
(DIFY-UI-16). For lazy batch work, include empty, fully satisfied and
mixed inputs. Check both cache hits and misses where they change the work required.
For dependency changes, distinguish the compressed archives needed for a
clean install from the files shipped to a browser. Compare the resolved
versions and their bytes for the same target. Removing a direct dependency
can leave it in the transitive graph. When switching entry points, compare
behaviour at the consumer, including duplicate inputs and omitted values.
When sharing build output across runtimes, check the identity of the
loaded modules. Equal bytes and empty import lists can still hide
per-runtime state. Restrict sharing to known data that every consumer
treats as immutable. Verify the source modules on both sides and check
the final target after all build steps.
When replacing a lookup table with a scan, verify which match wins.
Test overlapping names, duplicates with distinct values and an exact
match after a plausible alternative. Reverse the candidates. Specify
any intentional precedence and verify the selected record's properties.
A timing check MUST also establish that the required operations succeeded.
Keep assertions outside handlers for expected refusals. Confirm that replacing
every calculation with an immediate failure makes the benchmark fail.
For a named result whose column layout varies by provider, reorder the columns
and put a plausible but conflicting value in the old position. Check the action
taken with that value, including whether a write was issued.
When suppressing duplicate representations of one result, distinguish that case
from two independent results with equal contents. Check whether the contract
defines equality per message or over the assembled output. Vary the split point
and include values that differ only in array order or numeric precision.
For scoped batch reads, include an existing row outside the scope as well as a
missing ID. Prove the row resolves in its own scope. Put the rejected item first
and last. For in-place updates, specify and check which earlier items may change
before the exception. Rejection alone does not prove an unchanged batch.
For positional batches, compare counts before comparing pairs. Test both a bad
value in its original slot and a short reply with no identifiers. For the latter,
verify rejection before caching any guessed association (DIFY-EXT-11).
When work becomes parallel, force overlap and reverse the completion order. Check the
limit on active work separately from result ordering. On failure, distinguish queued work
from calls already in flight. For an all-or-nothing result, check what can still start
and that no partial result escapes. For independent items, check which failures are
reported and how each is matched to its input.
For independent deliveries, fail the first recipient. Verify that the
next intended recipient gets its own payload exactly once, even if the
first failure produces the expected log.
To prove calls run in series, suspend the first call while it counts as active.
Check that a deliberately parallel control exceeds the limit. An async test
double that returns without yielding can make both implementations look serial.
For a page, assert which items were selected, their returned order and the next page. The
order used to select a window may differ from the order promised to the caller (DIFY-DATA-08).
When a refresh replaces a retained result, seed a complete result first.
Fail a later page, repeat a cursor, then try a value that the storage
reader rejects. In each case, check the status and read the original
items through the consumer. A request limit proves bounded work.
Even the expected item count can hide a duplicate and a missing item.

For a traversal, distinguish visiting each item once from enumerating every path.
When the result is a set of reachable items, include repeated splits and joins and
reverse the order of the links. Check the promised output order separately from how
many times a shared item is expanded. Include work done before traversal. Count
edge inspections for root discovery separately from visits to descendants.
For cycle removal, classify each edge independently in a small reference graph.
An edge belongs to a cycle if its target can reach its source. Include an edge
entering a cycle, an exit and a one-way link between two cycles. Check surviving
edges and the connected handles displayed for each node together.
For an exact token estimate, record the formatted input and the tokenizer used.
When an expected count changes, isolate the effect of serialisation by tokenising
both representations with the same vocabulary. Keep estimates separate from
provider-reported usage (DIFY-OPS-07).
When replacing a parser, include values whose spelling changes under type inference and
keys whose display form differs from the lookup key. Compare the rendered result and its
metadata, both with defaults and with explicit conversion options. Where transport
boundaries carry no meaning, feed the same logical input split into different fragments
or pages. Check field positions, empty values and the number of headers in the output.
Check the scope of parser state. Independent sheets can have different
headers. Include at least two data rows per sheet and verify their keys
and values. Put a valid but unusual header in the middle sheet and
check the full sequence of sheets. A reader that skips a failed sheet
can still return both the first and last. A page break within a table
has different semantics.
For a framed stream, split inside a multibyte character, before the line break
and between frames. Put a terminal error and a valid frame in the same read.
Check the ordered callbacks, including error delivery and exactly one completion.
When several dispatch keys select readers for the same format, send the same
bytes via each supported route. Compare content order and multiplicity separately
from allowed differences in formatting.
For tables, distinguish multiple positions occupied by one cell from independent
cells with identical text. Assert the column after a span and the position of the
first value when a row omits leading cells. When an accessor rebuilds a collection,
count the entries it produces across the traversal, including reads for length checks.
When a table is serialised as markup, parse it with the destination reader.
Put a delimiter and a line break inside separate cells, leave a cell empty
and place a distinct value at the end of the row. Verify the full grid.
For rich text, vary the formatting boundaries without changing the words. Compare
the complete surrounding sentence in each container that supports the same markup.
For stateful markup, split the instruction as well as its visible text.
End a block with an unfinished field. Check the fallback for that field
and verify that the next independent block keeps its own text and links.
When a reader skips an unsupported object, check text in the same run.
Count fetched and stored objects separately from references in the output.
For a format that interleaves different kinds of blocks, assert their shared source
order. Positions numbered within each kind cannot determine that order.
For a sequential reader, grow the number of blocks with their size held
fixed. Count moves of the remaining items as well as visits. A loop
that consumes each block once can still shift the entire tail on each
step. Measure work inside a block separately.
For merged events, compare order and multiplicity when repeated keys occur within one
event and across consecutive events.
For a text scan, include long near-matches, adjacent matches and text that must survive.
A time limit can catch a regression on one input. To claim a scaling bound, also check
how much work repeats as the input grows. For a search that stops on
the first hit, verify which candidate matches first under the actual
comparison rules. Include a miss. Vary the number of candidates and the
number of inputs independently and count repeated preparation of each
input. Repeating a functional check alone cannot establish memory use.
For an indexed merge, measure replacements and additions separately. Count
membership checks as the result grows. Verify order and the winning value
when the same key occurs twice, both with and without an existing entry.
Indexing the replacement pass can leave a full scan on every append.

When reducing the cost of a UI test, keep the event sequence that
determines the result. If typing only supplies a value, a single paste
can replace per-character input. Keep the real submit action and assert
the resulting request. Keep keystrokes when editing, composition or
debouncing is under test.

For a faster replacement that both reads and writes a stored format,
test each direction against an independent implementation. Check the
default and each supported option. A round trip through two functions
that changed together can hide the same mistake at both ends. Measure
reads and writes separately after establishing compatibility.

For a timed scan, assert the ordered output at each measured size. Place
matches before, inside and after a long run of ordinary text. Repeat the
first match at the end when duplicates must survive. Compare equivalent
workloads and keep input construction outside the measurement.

For a sliding window, state the unit, the overlap and which delimiters can change.
Each step MUST advance or terminate. Exercise the largest valid overlap and the first
invalid one. Check all windows, including the last, against the source after only the
declared normalisation. For repeated content, compare the expected source intervals.
Finding matching text anywhere in the source does not verify its position.

**Why.** A sequential replay can hide a race. An unchanged result can hide a redundant call,
and a lower query count can hide a dropped permission check or a missing output.

**Evidence.**

- `1715dd43205` refactor: Fix some type error (#22594) indexed runtime
  overrides by name and form. Two overrides of an existing parameter
  select the last. For a new parameter the append pass now keeps the
  first. Previously the second override replaced the appended entry.
- `14513b76772` use nolyfill to reduce download size (#22589) replaced
  113 archives with 34. Across the full lockfile the changed archives
  totalled 1,116,777 bytes before and 86,749 after. Those figures include
  lint dependencies.
- `2aaaa4bd346` feat(web): migrate from es-toolkit/compat to native
  es-toolkit (#30244) (#30246) removed a direct Lodash dependency but retained
  it transitively. The new intersection preserves duplicate entries in
  the first array. The block selector uses the result for membership.
- `2b65f0e8930` refactor(api): enable strict typing for sensitive word
  filter tests (#43684) retained a 100-keyword timing case. The text
  contains `keyword50` but substring matching stops at `keyword5`
  after six comparisons. The separate last-hit and miss cases do
  reach all 100 candidates.
- `dc71ed75539` chore(web): use upstream sidecar sharing and dedupe
  only JSON chunks in the Cloudflare build (#47497) narrowed #46585's
  re-exports to chunks whose module lists on both sides are nonempty
  and contain only JSON. A self-contained counter had qualified for
  sharing between the two server environments.
- `a96cae4f441` refine: faster rsa implement (#2182) replaced both sides
  of the OAEP operation. The local implementation accepts a hash parameter
  but still computes the label digest with SHA-1. The application uses the
  default. #3760 tested the local implementation against itself.
- `7be1cbfa7eb` test(web): reduce model fallback spec input renders
  (#47028) supplied the prompt in one paste and kept Enter, the selected
  provider and the parameter request assertions. #47208 applied the same
  approach to a missing model and waited for the send button to be enabled.
- `55a01879d75` test(api): annotate rag index processor tests for strict
  pyrefly (#45820) checked the type of each preview worker’s session.
  Two workers sharing a session still satisfy the check against the caller.
- `aeb882288dd`, `56b627899eb`, `e7e8dde32fb` — each fix arrives with an interleaving test in
  `api/tests/unit_tests/services/knowledge_agent/test_access_edges.py`.
- `e23c02340a8` test: exercise tenant indexing queue serialization (#43188)
  checked the Redis commands for a busy or idle tenant. `3136d603802`
  test(api): persist RAG pipeline invocation uploads (#45146) checked the
  saved input. Neither check establishes that the next worker is scheduled.
- `3708e3eef1d` refactor(tests): use db_session_with_containers in
  test_storage_key_loader (#35766) seeded a second tenant's row for a single
  lookup. The mixed batch used a fresh ID with no backing row.
- `8809cc036d4` feat(workflow-generator): enhance the AI auto-creation
  flow end-to-end (#38175) included `dbdecf7cae0` test(workflow-generator):
  add missing tests to achieve 100% coverage (#38202) from
  `feat/enhance-dsl-generation`. Changing the mode cancelled the only
  request. The test called that a successful replay. #44260 restarted
  the request and ignored late results.
- `419d41eac2d` fix(web): eliminate all react-hooks/exhaustive-deps suppressions
  (#47668) reset the resume key on cleanup. The tests nested Strict Mode under
  provider wrappers. Initial effects ran only once there. With Strict Mode at
  the root, the first subscription was aborted and the second accepted input.
  The drive test changed folders only after a cache hit, with no read in flight.
- `5869b2fb8dd` test(web): migrate dataset common controls to browser
  (#45980) exercised a pending retry with the keyboard. The new test
  checked that the button disappeared but dropped the assertion that
  the status query ran again.
- `141bf922cf4` test(web): migrate agent log modal specs to browser mode
  (#45677) switched apps with a pending log request. The later message-level
  case uses a query that can lose its last subscriber on a switch.
- `1f3fdbc0d32` ci: enable Ruff SIM105 (#44112) changed error suppression in
  a cron benchmark's warmup. The timed loop also swallows failures. All five
  measured calls can fail while the test passes.
- `d5ce9178399` ci: enable Ruff B905 (#44094) made truncation explicit.
  An omitted vector shifts the remaining results within its batch even when
  a vector containing invalid numbers is handled correctly.
- `b09c39c8dc7` refactor: avoid to use extra space when finding model
  by name (#13043) — stopping at the first substring matched `gpt-4`
  for a fine-tuned `gpt-4o-mini`. The returned context limit changed
  from 128,000 to 8,192 and vision support disappeared. #13836
  retired that in-tree adapter.
- `cbea438816f` fix(dify-agent): deduplicate plugin tool JSON output by content,
  not formatting (#45297) compared each JSON message with individual text
  messages. Splitting the same text over two messages changes the result.
- `934662cc485` fix(api): resolve ob_vector_memory_limit_percentage by index
  (#42846) switched from a fixed offset to the named value when a driver
  exposes column names. A zero can trigger a database configuration change.
- `66a69c30f51` fix(dify-agent): stabilize E2B config materialization (#39873)
  replaced parallel commands with one batch per kind. The test removed the only
  suspension between incrementing and decrementing the active count.
- `d7e47538d87` fix: consume OAuth proxy contexts atomically (#46001) — a concurrent-consumption
  test against real Redis.
- `c6a3bdb00d9` fix(workflow): serialize concurrent draft initialization (#47178) — competing
  first saves in a container test.
- `3453fdce44c` test: use SQLite sessions in core rag (#39092) adds a duplicate
  embedding in `before_flush` on the writer's own session. Both rows disappear.
  With a separately committed duplicate, the winner remains and the losing
  batch's other cache entries roll back.
- `e08b084b197` fix(api): stop accumulating duplicate extracted PDF images on repeated
  previews (#44684) — sequential previews reused a source, position and content hash.
  `5d50d5fe8d9` refactor(api): isolate knowledge retrieval application boundaries (#44483)
  kept that lookup identity in the upload name but allocated a separate storage key
  per new upload. Cleanup of one writer can no longer delete the other's bytes.
- `a709c29669e` perf(api): batch segment list child chunks and attachments (#45050) — the query
  count is asserted.
- `fcd2f4eb18` fix(agent): keep replayed tool call IDs stable (#43796) — distinct IDs alone
  left repeated names sharing the last input and result. Replay tests must check each pairing.
- `284707c3a8` perf(message): optimize message loading and reduce SQL queries (#13720) —
  fetching one extra row removed a count query but the same change exposed descending
  order. `126202648f` fix message sort (#15231) restored the response order while retaining
  the cheaper lookup.
- `e67479bd8c` perf(rag): reduce knowledge retrieval post-processing overhead (#43665) —
  a batch with all scores, including zero, needs no embedding lookup. A mixed batch resolves
  one query vector and preserves the positions of the supplied scores.
- `b0566b41932` fix(chat): fix image re-render due to opener remount (#33816)
  — stabilised the opening item and its key. The hook tests checked object
  references and IDs without mounting the image.
- `719f5106c91` perf(web): make workflow graph traversals linear and narrow streaming
  selectors (#48034) — neighbours are indexed in node order. Tracking visited IDs
  prevents repeated traversal of the same descendants along converging paths.
- `324b47507c0` refactor: enhance ELK layout handling (#34334) — ordered children
  by visiting output ports in sequence. Root discovery scans incoming edges per node.
- `ea3fd4c0939` perf(dify-agent): parallelize Agent Stub config pulls (#40973) — downloads
  overlap, but both output and joined errors retain input order, even when the second
  request fails first.
- `bb921bcc458` test: replace logger mock with caplog in workflow
  collaboration test (#37971) identified the failed session. A return
  inside the error handler still produces that record but skips the
  next editor's leader status.
- `9de7e0fe442` perf(workflow-generator): parallelize node config generation (#38975) —
  an invalid fragment prevents assembly. The runner cancels pending calls and waits
  for work that has already started.
- `1789437cc5f` reopen PR for #14411 (#16148) walked DOCX body elements in order.
  Numbering paragraphs and tables separately had placed the first table next to
  the first paragraph.
- `b61d39ae2bd` chore(api): Fix several typing errors (#37237) replaced
  two lists drained from the front with the document's ordered iterator.
  Reading 256 paragraphs and 16 tables previously shifted 32,760 remaining
  references. The iterator yielded the same 272 blocks without those moves.
- `c53875ce8ca` fix #6902 .docx handles images within tables and handles cross-column
  tables (#6951) advanced the output by the span while the reader yielded the same
  cell again. `81832c14ee4` Fix: Correctly handle merged cells in DOCX tables to
  prevent content duplication and loss (#27871) advanced both positions together.
- `6f33351eb39` ignore linked images when image id is none (#7890)
  skipped drawings without an embedded relationship ID. The relationship
  reader can still write the image before the text reader skips it.
- `72c75b75cfe` feat: Add hyperlink parsing to the DOCX document. (#7017)
  kept one pending URL across all paragraphs. When a field had no label
  the next paragraph became the link.
- `114a34e0086` fix: correct docx hyperlink extraction (#30360) handled body links.
  `54637144c5e` fix: fix parse mailto / http link in table cell (#33224) added a
  separate reader for cells. The two readers trim adjacent runs differently.
- `3fb9b41fe52` A more concise and effective extractor for excel and csv files
  (#20625) joined multiline headers and values. A numeric header made
  the formatter skip that sheet. Converting the header to text before
  splitting restored it. In CSV, an empty heading still produces an
  empty segment in the separator row.
- `45c89bd6def` feat: add pagenation to notion extractor (#20919)
  sent a fresh query with the next cursor. A response claiming more
  results without providing a cursor sends the first query again.
- `30deeb6f1c8` feat(firecrawl): follow pagination when crawl status is
  completed (#33864) limited requests and rejected a later HTTP error.
  Reaching that limit with a repeated page still returns a result.
- `01581dd35fb` improve the notion table extract (#7925) switched to Markdown.
  Two runs in the first cell followed by an empty second cell still yielded
  three values in a three-column row, with the second run in the wrong column.
- `455951056a3` fix: keep Notion table cell rich text segments in one Markdown column
  (#41993) — joined runs within each cell and retained empty cells so later values stayed
  in their columns. `6e91ee2694d` fix: join all rich_text/title segments in Notion
  database extraction (#42050) recovered the rest of a field when formatting split it.
- `829796514a1` fix:knowledge base reference information is overwritten when using mu…
  (#27799) — `MessageCycleManager` compares ordinary document ids against earlier events.
  Repeating the same source twice in one event still keeps both copies.
- `c490bdfbf96` fix: zhipuai pytest correction (#5934) changed the expected
  count from 108 to 88. With the historical GPT-2 vocabulary, adding spaces
  after separators in the tool JSON alone reproduced the 20-token difference.
- `1ece4bafb4d` test(api): stabilize Markdown file-reference performance checks
  (#48163) compared thread CPU time at two sizes and checked a trailing
  image on each run. Both sizes had just one valid reference.
- `7ecef3948e6` fix(api): make the knowledge cleaner's email removal linear-time
  (#47980) — prevented a new full scan from starting at every character in a run.
  The tests pair long unsuccessful matches with adjacent addresses and protected links.
- `2b6882bd97` fix chunks 2 (#26623) could repeat a delimiter while merging and add
  one at the end. `5067e4f255` fix 29184 (#29188) restored a single delimiter but
  skipped spaces. `e4e99d198b` fix: preserve spaces during recursive text splitting
  (#39498) covered that branch with a reconstruction check.
- `3113343c4d` refactor(rag): remove unused splitter tokenization (#42804) replaced
  inspection of an unused closure with exact character windows on mixed Unicode input.
  `01d9853ade` test(api): add unit tests for rag text splitter (#45256) checked source
  offsets for distinct words and explicit token windows with overlap.
- `2c2af1d117f` feat: add VTT data transform to Document extractor (#18936)
  added a subtitle reader. `79a3c1618f9` fix: support custom file types in workflow
  Start node (#23672) sent the extension through the plain text reader. With two
  different unlabelled cues, the MIME route repeated the first and lost the second.
- `045827043d2` test: improve vector store tests (#3855) checked
  the first hit's identity, then added and deleted a hundred items.
  The shared driver still passes when either batch operation does
  nothing or when deletion clears the collection.
- `20bd49285bc` excel: get keys from every sheet (#2796) moved header
  initialisation from the workbook to each sheet. `ad65c891e7f` add
  xls file suport (#3321) reset it on every row in the new reader,
  consuming every data row as a header until #3600.
- `9eba6ffdd4d` Optimize csv and excel extract (#3155) introduced inferred column types.
  `f3154e347e5` fix(rag): preserve CSV cell text during knowledge import (#41922) preserved
  leading zeros and literal `NA` unless conversion was requested. `ec809d436ad` fix(rag):
  render integer CSV column labels in CSVExtractor (#43505) converted labels for display
  while retaining the original keys to read values.
- A Linux reproduction for #47434 showed that resolving an E2E subprocess on `exit` could
  discard its output before the pipes closed. The runner could then poll an empty container ID
  until the middleware readiness deadline. Exercise process exit and pipe closure separately.

**Test case.** `api/tests/unit_tests/libs/test_rsa.py` ›
`test_gmpy2_pkcs10aep_cipher`.
Gap: cross-read valid messages with the library implementation in both
directions, including a nonempty label. The default works. Explicit
SHA-256 fails in both directions. Either support the advertised option
or reject it when constructing the adapter.
`api/tests/unit_tests/services/tools/test_tools_transform_service.py` ›
`test_convert_tool_parameter_order_preserved`.
Gap: use two different labels for the same runtime key and check both
merge paths. With no base parameters, 64 and 128 distinct form entries
cause 2,016 and 8,128 comparisons in the append pass. Check this count
alongside the output when replacing the scan.
`api/tests/unit_tests/core/moderation/keywords/test_keywords.py` ›
`test_performance_with_100_keywords`, `test_performance_multiple_input_fields`.
Gap: use fixed-width suffixes for the middle hit and count conversions on
a miss. Ten clean fields and 50 keywords currently cause 500 conversions
to text and lowercase. Check that an optimisation preserves substring
matching, including the earlier prefix match.
`web/scripts/__tests__/bundle-analysis.spec.ts` ›
"measures emitted files independently of attribution and groups scoped packages".
`web/app/components/workflow/__tests__/custom-edge.spec.tsx` ›
"offers compatible blocks without a start tab and inserts between the connected handles".
Gap: repeat a compatible type in the input to the selector while keeping
the catalogue unique. Check the options offered and the inserted node.
Gap: run `web/plugins/vite/dedupe-nested-ssr-output.ts` on nested
outputs. Import each copy of the same counter and call it once. Expect
1 and 1. The old rewrite gave 1 and 2. Expect one shared export for a
matching locale and none for unknown or mixed module lists. Even the
locale object is shared by reference. Change or remove the target after
rewriting and verify that the build fails.
`web/features/skills/__tests__/detail-page-builder.spec.tsx` ›
"does not use a default whose $target has status $status",
"uses an available model instead of a default model that no longer exists".
`api/tests/e2e_tests/containers/services/plugin/test_oauth_proxy_context.py` ›
`test_oauth_context_can_only_be_consumed_once_concurrently`.
`api/tests/unit_tests/services/rag_pipeline/test_rag_pipeline_task_proxy.py`
› `test_upload_invoke_entities_commits_file_before_dispatch`,
`test_send_to_tenant_queue_defers_file_when_task_key_exists`,
`test_send_to_tenant_queue_starts_task_when_no_task_key`.
Gap: interleave the producer with the final empty poll of each pipeline worker.
Both orders above leave a readable upload and a queued ID with no active flag
and no broker message. Two idle reads can instead publish two initial jobs.
`web/app/components/datasets/common/document-status-with-action/__tests__/index-failed.browser.spec.tsx`
› “reveals settled failures, blocks repeated native activation and disappears after refresh”.
Gap: remove the explicit refetch. All three cases still pass with one
read apiece. With the refetch, replace failed document A with B before
the next read. The cache contains B but the retry action disappears.
If the first read fails, activating recovery currently posts an empty list.
`api/tests/e2e_tests/containers/factories/test_storage_key_loader.py` ›
`test_load_storage_keys_tenant_isolation`, `test_load_storage_keys_mixed_tenant_batch`.
Gap: reuse the foreign row from the first case in the second. The loader
currently rewrites a preceding allowed file's reference and storage key before
raising. Reversing the order leaves both files untouched.
`dify-agent/tests/local/dify_agent/layers/dify_plugin/test_layers.py` ›
`test_native_plugin_tool_deduplicates_json_output_that_arrived_as_equivalent_text`.
Gap: send one object as text in two messages followed by the same JSON object.
The current consumer shows it twice. Also send two independent JSON messages
to check the intended multiplicity.
`api/providers/vdb/vdb-oceanbase/tests/unit_tests/src/dify_vdb_oceanbase/test_oceanbase_vector.py` ›
`test_create_collection_resolves_parameter_value_by_column_name`.
Gap: repeat with SQLAlchemy rows where column seven says zero and the named
value is positive, then swap the values. Check every statement for a write.
Gap: in `dify-agent/tests/local/dify_agent/layers/config/test_layer.py`, hold
the skill batch open and check that the file batch waits. Pass two names of
each kind and check both result mappings.
`api/tests/e2e_tests/containers/services/test_workflow_service.py` ›
`test_competing_first_saves_create_one_draft`.
`web/app/components/workflow/collaboration/core/__tests__/collaboration-manager.merge-behavior.test.ts`
› “preserves concurrent variable insertions on both connected replicas”.
Gap: give two new Start inputs different labels but the same key, one
text and one numeric. Both replicas keep both definitions. Start accepts
the merged node. Input preparation validates both and retains the last
conversion, so `"007"` can become `7` depending on their order.
Gap: in `web/app/components/base/chat/chat/__tests__/conversation.browser.spec.tsx`,
focus the opener’s image button and update a later answer four times. Keeping
the key yields one image and retains focus even with a new item object each
time. Replacing the key yields five distinct images and loses focus.
`web/app/components/base/chat/chat-with-history/__tests__/chat-wrapper.hitl-v2.spec.tsx`
› “reconnects the paused workflow stream after StrictMode effect cleanup and submits”.
`web/app/components/workflow/workflow-generator/__tests__/example-prompts.spec.tsx`
› “restarts a canceled Strict Mode request and ignores its late response”.
Gap: switch modes with the first request pending. Let it succeed after
cancellation. Check that only the second mode owns a live request and
only its result appears under its cache key.
Gap: in
`web/app/components/snippets/__tests__/import-snippet-dsl-dialog.browser.spec.tsx`
› “ignores late pending import responses after the dialog is dismissed or
reopened”, wait for the original mutation to settle with the stale ID and
flush the update before checking for the version warning. The current test
still passes without the first session check in the response handler
(DIFY-UI-03).
`web/app/components/base/agent-log-modal/__tests__/index.browser.spec.tsx` ›
“keeps the new record visible when the previous response arrives late”.
`web/app/components/base/agent-log-modal/__tests__/detail.browser.spec.tsx` ›
“keeps showing the current record when an earlier request resolves late”.
Gap: hold app and conversation fixed and change only the message. With a
second observer, wait for the old entry to reach success with the old
executor. Without it, verify the cancelled query returns to idle.
Gap: enable `reactStrictMode` on the renderer, record the abort signals and
release the paused event on each stream in turn. Only the second can unblock
submission. Both must be closed on unmount.
`web/app/components/datasets/documents/create-from-pipeline/data-source/online-drive/__tests__/index.spec.tsx`
› “preserves cached files without refetching on StrictMode effect replay and still fetches on navigation”.
Gap: enter a folder and immediately return to its parent. Completing the folder
request now shows its files and cursor under the parent's breadcrumb.
`api/tests/unit_tests/services/extraction/test_images.py` ›
`test_writer_reuses_source_scoped_image_identity`,
`test_concurrent_extraction_cleanup_preserves_other_committed_image`.
`api/tests/unit_tests/core/rag/embedding/test_cached_embedding.py` ›
`test_embed_multimodal_documents_integrity_error_during_transform`.
Gap: after two cache misses, commit one key independently during the model
call. Give the winner a distinguishable vector. Compare both returned vectors
with a fresh database read and check which keys the next call recomputes.
`api/tests/unit_tests/services/knowledge_agent/test_access_edges.py` ›
`test_a_concurrent_second_redemption_cannot_slip_between_the_code_and_its_marker`;
`api/tests/unit_tests/repositories/knowledge/test_segment_repository.py` ›
`test_list_segments_query_count_is_bounded_for_hierarchical_documents`;
`api/tests/unit_tests/core/agent/test_fc_agent_runner.py` ›
`test_interleaved_calls_survive_persistence_and_history_replay`.
`api/tests/unit_tests/repositories/test_message_repository.py` ›
`test_page_keeps_cursor_order_and_detaches_complete_message_data`,
`test_timestamp_cursor_preserves_each_entrypoint_policy`.
`api/tests/unit_tests/core/rag/rerank/test_rerank_model.py` ›
`test_cosine_skips_embedding_when_scores_are_available`,
`test_cosine_resolves_query_vector_once_for_mixed_documents` illustrate the assertions.
`api/tests/unit_tests/core/app/task_pipeline/test_message_cycle_manager.py` ›
`test_handle_retriever_resources_merges_and_deduplicates`.
Gap: repeat a source in a single event and then split the same input over two events.
Compare the resulting citations and their positions.
`api/tests/unit_tests/core/plugin/impl/test_model.py` › `test_get_llm_num_tokens`
checks the returned count. Gap: exercise the estimator with a nonempty tool
schema. Compare the tool definition it counts with the one sent for inference.
`api/tests/unit_tests/services/test_file_reference_parser.py` ›
`test_extract_upload_file_ids_parses_pathological_content_in_linear_time`.
Gap: returning only the final reference for large inputs passes even with
the separate short examples. Include a large case with the sequence A, B, A.
`api/tests/unit_tests/core/rag/cleaner/test_clean_processor.py` ›
`test_clean_remove_urls_emails_handles_long_runs_in_linear_time`,
`test_clean_remove_urls_emails_removes_emails_after_removed_emails`,
`test_clean_remove_urls_emails_keeps_text_that_is_not_an_email`.
`api/tests/unit_tests/core/rag/extractor/test_csv_extractor.py` ›
`test_extract_preserves_cell_text`, `test_extract_honors_explicit_csv_args`,
`test_extract_header_none_uses_integer_column_labels`.
`dify-agent-runtime/internal/agentcli/config_test.go` ›
`TestConfigPullsDownloadConcurrentlyAndPreserveOutputOrder`,
`TestConfigFilesPullLimitsActiveRequestsAndRunsQueuedTarget`,
`TestConfigFilesPullReturnsAllFailuresInInputOrderAfterLaterFailureCompletesFirst`.
`api/tests/unit_tests/services/test_workflow_collaboration_service.py` ›
`test_broadcast_leader_change_logs_emit_errors`. Gap: after the first
emit fails, check the second room and its `isLeader` value.
`api/tests/unit_tests/services/workflow_generation/test_runner.py` ›
`test_builder_concurrency_caps_at_configured_workers`,
`test_invalid_fragment_retries_once_then_fails_without_partial_graph`.
`web/app/components/workflow/hooks/__tests__/use-workflow.spec.ts` ›
“traverses deep diamond DAGs in linear time without exponential path explosion” and
“preserves nodes array order for multi-branch neighbors” check results and order.
Gap: count expansions of shared descendants as the number of joins grows.
`web/app/components/workflow/utils/__tests__/elk-layout.spec.ts` › "lays a linear graph
left to right, normalizes bounds and leaves its inputs unchanged".
Gap: on chains of 10, 20, 40 and 80 nodes in order, `buildPortAwareGraph` currently
compares 54, 209, 819 and 3,239 edge targets to find roots. Indexing targets once
takes 19, 39, 79 and 159 insertions and lookups with the same layout checks.
`api/tests/e2e_tests/contracts/core/workflow/nodes/test_document_extractor_node.py` ›
`test_extract_text_from_docx` checks two paragraphs. Gap: insert a table after three
paragraphs and follow it with another paragraph. Check the complete sequence.
`api/tests/unit_tests/core/rag/extractor/test_word_extractor.py` ›
`test_parse_docx_reads_real_paragraph_table_order`,
`test_parse_row`, `test_extract_hyperlinks`,
`test_parse_cell_paragraph_hyperlink_in_table_cell_http`.
Gap: extend `test_extract_legacy_hyperlinks` with a two-run label and an
ordinary paragraph after it. Omitting the end marker now loses the label.
With a complete field, splitting the instruction before the URL drops the
link and splitting the label at a space joins the two words.
Gap: put text and a drawing in one run in a body paragraph and a table cell.
Change only `r:embed` to `r:link`. The external image is still fetched and
written once, but neither location emits a reference. Only the body preserves
the same-run text, even with `r:embed`.
Gap: reopen a three-column table with the first cell omitted in the second row.
The reader shifts the other two values left. Also double the width of an unmerged
row and count cells materialised. A 64-column row currently rebuilds its tuple
257 times. Put the same link between two words in a paragraph and a cell. The
paragraph loses both spaces even though the link itself passes the current test.
`api/tests/unit_tests/services/data_source/website_crawl/gateways/test_firecrawl.py` ›
`test_stops_following_links_once_the_reported_total_is_reached`,
`test_a_failed_page_request_fails_the_whole_read`.
Gap: retain pages A and B, then poll the same completed job again. A
repeated continuation replaces B with a second A. A numeric title
fails the poll after writing a result the page reader cannot load.
A later HTTP 500 leaves the original pages readable.
`api/tests/unit_tests/core/rag/extractor/test_notion_extractor.py` ›
`test_table_rows_keep_mixed_and_empty_cells_in_their_columns`,
`test_database_properties_preserve_all_text_segments_and_pagination`.
Gap: render the extracted Markdown with
`web/app/components/base/markdown/streamdown-wrapper.tsx`. In a three-column row
with a literal pipe in the first cell and an empty second cell, the final value
disappears. A newline in the first cell yields two rows.
Gap: split a single table after a data row. The first data row on the next page
currently becomes a second header. Compare the parsed table with its single-page
equivalent, including a cell containing a literal column separator.
`api/tests/e2e_tests/contracts/core/workflow/nodes/test_document_extractor_node.py` ›
`test_extract_text_from_file_routes_excel_inputs` covers Excel dispatch.
In the same module, `test_extract_text_from_excel_numeric_type_column`
covers a single data frame. Gap: render a three-sheet workbook with
numeric headers in the middle and compare each row in order. Repeat
with a CSV containing an empty first header. The current CSV output
contains the values but the Markdown reader produces no table.
`api/tests/unit_tests/core/rag/extractor/test_excel_extractor.py` ›
`test_extract_xls_escapes_double_quotes_like_xlsx`.
Gap: write equivalent two-sheet XLS and XLSX files with different headers
on each sheet, a quoted string, an empty cell and the literal text `NA`.
The XLS reader currently drops that literal while XLSX retains it.
`api/providers/vdb/vdb-milvus/tests/unit_tests/src/dify_vdb_milvus/test_milvus_vector.py`
› `test_get_ids_and_delete_methods` checks the SDK calls.
Gap: in `api/core/rag/datasource/vdb/vector_integration_test_support.py`,
check that the batch can be read before deletion and that afterwards
only the initial document remains. Verify before collection teardown.
Gap: route two different unlabelled cues by `.vtt` and by `text/vtt` and check
that each cue occurs exactly once, in order. Repeat across a speaker change.
`api/tests/unit_tests/core/rag/splitter/test_text_splitter.py` ›
`test_from_encoder_uses_character_lengths`,
`test_preserves_spaces_when_recursively_splitting_long_paragraph`,
`test_add_start_index_records_chunk_offsets`, `test_split_text_on_tokens_windows_with_overlap`.
Gap: split twelve identical characters into non-overlapping groups of four with start
indices enabled. Expect 0, 4 and 8. The current search returns 0, 1 and 2. Reject a token
overlap equal to the window before decoding. A bounded decoder can detect a repeated
window without waiting for a timeout.
`api/tests/unit_tests/libs/test_schedule_utils.py` ›
`test_complex_expression_performance`. Gap: require a result for every
supported expression before accepting the CPU budget.
`api/tests/unit_tests/core/rag/embedding/test_cached_embedding.py` ›
`test_nan_vector_does_not_shift_later_provider_batches`.
Gap: request A, B and C. Return only the vectors for A and C without IDs.
Read the cache in a new session. The second key currently contains C's vector.
Use DIFY-TEST-02 for new test doubles.
`api/tests/unit_tests/core/rag/index_processor/test_index_processor.py` ›
`test_preview_summary_workers_use_independent_sessions`.
Gap: have both overlapping workers borrow the same second session.
The current test passes. Give them separate sessions and record their
observations in reverse call order. It fails despite isolation.

Gap: `api/tests/unit_tests/core/entities/test_provider_configuration.py`
› `test_get_model_type_instance_and_schema_delegate_to_factory`
checks delegation. At a resolver that selects a model, return two candidates
with overlapping IDs and distinct capabilities. Assert the selected ID,
context limit and capabilities in both catalog orders.

### DIFY-TEST-05 — Tests are deterministic: no real sleeps, clocks or network

**Rule.** A test MUST NOT wait on wall-clock time: retry delays and sleeps are injected or
patched at the module that owns them, production debounces and polling intervals are driven with
fake timers, and asynchronous UI is awaited through its visible result (`findBy*`,
`expect.element`), never through a fixed sleep, a longer timeout or a broad retry. Tests make no
real network requests and control time zone, locale and randomness.
For a byte-preserving handoff, capture the bytes sent and compare them with
the bytes received. If the test must build the expected archive separately,
fix the metadata the writer supplies implicitly, including entry timestamps.
Scope a simulated failure to the operation that produced it. A stub
being installed does not establish that an error came from that stub.
Verify the guard with an unrelated error while the stub is idle.
Test diagnostic filters with a matching notice alone, a mixed report,
and an unrelated failure that merely passes through the same library.
Keep a direct check at the event source when the runner drops a notice.
When a poll can claim the same recurring job again, control the time
used to create the fixture, claim work and schedule the next occurrence.
Test a single occurrence with one clock value. Advance across the next
boundary separately and distinguish a newly due job from a duplicate.
Derive expiry from the clock the reader uses. If setup takes longer
than the margin subtracted from wall time, a supposedly expired fixture
can still be live.
For a native control, wait for the operation to settle before asserting
the final value. The fixture MUST be able to represent that value at
the precision the test requires.
When the delay itself matters, advance the clock to just before the
deadline and check that the effect has not happened. Cross the deadline,
check the number of calls, then advance again after the stop condition.
Checking only at the deadline can miss an earlier call that already
stopped the timer.
When fixtures must be distinct, vary the fields in the actual uniqueness
constraint deterministically. Keep payloads equal to prove that identity
comes from the intended key. Test collisions separately by repeating the
key with a different payload. A longer random payload cannot fix a key collision.
When correctness depends on notification order, run the regression with
the scheduler used in production. Restore the test scheduler afterwards.
Check the visible result and any completion callback independently.
When testing content during an exit transition, enable motion in both
the component library and the browser. Assert that the intended element
actually started the transition and still showed its content in a visible
frame. Test focus after dismissal separately, including with reduced motion.
For a default that depends on the current date, load the module under
one clock value, advance across a date boundary and create a fresh instance
without reloading the module. Check action-time defaults on a later action.
For a known instant, derive the expected epoch from the offset-aware source before
storage. Repeat in processes with different local time zones. Removing the offset
and calling the same local conversion on both sides can hide an hours-long shift.
For a calendar filter, set the account zone and the process zone
independently. Freeze an instant when the two zones disagree on the
date. Assert the date in the zone the account selected.
If a test claims to cover a deployed service version, pin the image and check
the image passed to the container against the deployment manifest on each
upgrade. Check the default and any CI override separately. Identify other
versions as compatibility cases.
For integration tests that require a real service, wait for readiness. If the test must
observe a worker's timeout response, reserve time to deliver it before the client's
read deadline. Assert the service error separately from a client timeout.
In a Cucumber scenario, distinguish the step or hook deadline from
Playwright action and assertion timeouts. Identify the operation that
expired. Raising the outer deadline cannot extend an inner wait.
Workers collecting the same suite MUST produce the same ordered case IDs. Give cases
stable names when their inputs depend on the collection time or process. A stable name
does not freeze the value being tested. Control that value separately for boundary tests.

When the retry budget depends on elapsed time, advance the policy's monotonic clock by
each requested delay. Keep the production retry predicate, backoff and stop condition.
Assert attempts, delays and the terminal result, including the attempt that would reach
the deadline. For a fixed attempt limit, record reads and waits in one
sequence. Each retry delay must lead to another attempt. Compare success
on the final read with exhaustion at that same read.
Keep other tasks' clocks untouched. If a module imports `time`,
replace its local binding. Patching `time.sleep` through that binding still changes
the shared module for other threads.

When asserting that something disappeared, first observe the same target in its expected
state. Scope the locator so an unrelated element appearing or leaving cannot satisfy the
assertion. Drive the transition only after its owner has scheduled it.
If the contract requires removal from the DOM, capture the node and watch
it detach. Install the observer before the action that can remove it.
A name query can stop matching when the element is renamed or hidden
while it remains mounted. Check focus restoration separately.

**Why.** A real sleep makes a suite slow and a timing assumption makes it flaky; flaky tests get
skipped, and a skipped test hides the next real defect (DIFY-TEST-07).

**Evidence.**

- `web/docs/test.md` › Async, Time, and Isolation.
- `f7c89424754` test(api): replace TiDB service test mocks with recording
  fakes (#44853) expected 30 waits for 30 unsuccessful status reads
  in the synchronous helper. The last 30 seconds precede no further
  request. Tenant allocation uses a separate submission path.
- `8707d0c82f6` docs(e2e): refine Playwright and Cucumber skill guidance
  (#41617) separated Cucumber's runner from Playwright's browser APIs.
  The context timeout controls actions independently of assertions.
- `2a1211baa5d` test: pin ZIP timestamp in roster archive helper (#43122)
  fixed the member time. Two builds of the same manifest on opposite sides
  of a two-second ZIP boundary had different bytes.
- `7958d72f891` test(api): stabilize scoped file lease expiry tests (#47751)
  set input and output expiry one second before the shared fixture time.
  The old expression could drift ahead of the frozen reader during setup.
- `3ac1c9457c3` test(web): stabilize video player seeking in Chromium (#46748)
  replaced two samples spanning 0.4 seconds with twelve spanning one second
  and checked the 75% position after seeking ended.
- `bfa5ed04695` test(web): ignore the ResizeObserver loop notice in the browser
  console guard (#47102) restored the diagram copy case. Only an exact notice
  in every argument qualifies for this exception. The reflow case still
  listens for window errors.
- `d804997a8f2` test(web): ignore Monaco's cancellation when browser specs
  unmount editors (#47078) requires both cancellation fields and a bundle
  path anywhere in the stack. A caller frame alone can satisfy the path check.
- `9b788076b44` test(api): freeze the clock in the wired schedule test
  (#46689) fixed the time in the assembled service as well as the fixture.
  A second claim one minute later found the same plan due again.
- `38d3040b6c3` fix(web): read the clock where it is used, not at module scope
  (#46614) moved clock reads into chart initialisation, range selection and
  the authentication shell. A mount-time value can still outlive a date change.
- `223c1a80895` test(api): fix flaky tests in TestWorkflowDraftVariableService
  (#23749) increased the number of random digits in the value. The constraint
  covered the app, node and name. `4240e2dd297` fix(api): fix flaky tests by
  generating unique variable names (#23768) varied the name instead. The helper
  also started receiving `sys` while its system branch still checks for `system`.
- `b7e9a2957e9` fix(web): keep Agent chat completion when continuing a loaded
  conversation (#47745) exercised browser microtask notifications explicitly.
  The default test client defers notifications to a later task.
- `68609e1b093` feat(evaluation): add Evaluation workspaces and execution (#46141) —
  both queries can report success while the evaluator selector is still empty.
  `act` around a cache write can finish before the observer notifications.
- `c6e317a00bc` fix: test error by matching pkg versioin with docker compose
  (#33857) pinned the Sandbox test image to the deployed 0.2.12.
  `59639ca9b2b` chore: bump Dify to 1.13.3 and sandbox to 0.2.13 (#34079)
  actually set both to 0.2.14. `6fafeec4150` chore: bump version to 1.14.0
  (#35662) advanced Compose to 0.2.15 and left the fixture at 0.2.14.
- `f9320b2c91a` fix(api): return agent timestamps as epoch seconds (#37057) made
  the instant part of the public response. A later repository test strips the UTC
  offset in its expected value and passes even when the returned seconds change.
- `8be3a34235` test(api): give the integration sandbox more time under CI load (#47438)
  raised only the worker limit. `e80dd420b0` test(api): prevent premature Sandbox
  worker timeouts (#48073) also derived the test client's read timeout from that limit.
- `05499b9011b` test(dify-ui): stabilize dropdown menu story (#40916)
  started waiting before activating Settings, then checked focus on the
  trigger. Even with `hidden: true` the name query can finish early when
  the item itself becomes `aria-hidden`. #47754 removed the story.
- `3b7c8b356bd` fix(web): improve app access point accessibility (#44220)
  replaced two observations during exit with checks of focus after dismissal.
  The latter also pass when the browser skips the transition altogether.
- `3b51e33dcd1` test(web): speed up browser tests by disabling traces and fixed waits
  (#46580) — a validation toast shared the editor's role. Naming the editor made its
  disappearance independent of the toast. A carousel test finished the progress animation
  and still checked that the expected slide became visible.
- `1e46e3ed898` fix(api): pass lint, type check and unit tests on the new dev dependencies
  (#45308) — named the expiry cases so workers collecting in different seconds agree
  on their IDs even when the timestamps differ.
- `6f61b91b6b` test(api): avoid real waits in retry and collection tests (#42585) — advancing
  a local clock exposed the exact stopping point. A no-op sleep alone leaves elapsed time
  near zero and permits extra attempts.
- `f1002e05f07` test(api): isolate SSRF retry sleeps (#47356) replaced only the
  proxy's clock and kept the exact delay assertions.
- `317279e2c8c` test(web): pin the browser test environment and fail on
  console errors (#46967) records simulated errors by identity. It
  classifies them at reporting time by checking whether `fetch` is a
  mock. Even a stub with zero calls can therefore hide another failure.
- `9e75f341ab9` fix(api): isolate workflow archive retry sleep in tests (#47339) — the retry
  helper's `sleep` became patchable so tests no longer wait for real delays.
- `8a386378f6b` fix(web): wait for plugin subscription log editors in tests (#47676);
  `9e4cdb3fd3b` fix(web): wait for the workflow detail editor in tests (#47643);
  `05ff2b1913d` fix(web): stabilize lazy CodeEditor and DatasetCard prefetch tests (#47618) —
  synchronous assertions on lazily loaded widgets.

**Test case.** `web/vitest.browser.setup.ts` fails browser tests on
unexpected console errors outside its exceptions.
Gap: in a file outside the allowlist, call `reportClientError` from
`web/service/client-error.ts` with an unrelated error. Repeat with
an unused `fetch` stub. Both cases should fail, but the second passes.
Exercise a rejection actually supplied by the fake API separately.
`web/app/components/base/markdown-blocks/mermaid-diagram/__tests__/diagram.browser.spec.tsx`
› "reflows a narrow diagram without resize errors and preserves its theme in the preview".
Gap: log the resize notice alongside a second error. The guard must still fail.
In `web/vite.config.ts`, compare a cancellation originating in the editor with
one from a different component that has an editor caller lower in the stack.
The current filter drops both when the name and message match.
Gap: use a missing button in a local page. Vary the context timeout
above and below an explicit assertion timeout. Check which timeout the
failed click and the failed visibility assertion each report.
`api/tests/unit_tests/services/external_agents/test_scoped_file_urls.py` ›
`test_issuance_and_download_recheck_scope_without_arbitrary_file_id_authority[expired]`,
`test_expired_output_remains_metadata_without_usable_url_and_cannot_refresh`.
Repeat with the wall clock two seconds ahead of the reader.
`api/tests/unit_tests/controllers/console/app/test_app_import.py` ›
`test_existing_import_route_accepts_package_and_preserves_import_response`.
Advance the writer's local time by two seconds between upload and comparison.
Changing a single byte in transit must still fail the test.
`web/app/components/base/video-gallery/__tests__/VideoPlayer.browser.spec.tsx` ›
"seeks and changes volume at native pointer positions".
`api/tests/unit_tests/services/trigger/test_schedule_runtime.py` ›
`test_wired_schedule_tasks_enqueue_workflow_with_tenant_owner`.
Gap: start on a minute boundary and advance only before the second
claim. Compare the dispatched plan IDs and next due times at 59 and
60 seconds. A count alone cannot distinguish two plans from two runs.
`packages/tooling/plugins/eslint/rules/no-module-scope-clock.test.ts` ›
"reports clock reads that run at module scope",
"allows clock reads inside functions, handlers, and explicit dates".
Gap: compare the lint result with the values computed on import. An immediately
invoked function, a class static field and a static block all capture the import
time without a diagnostic. Instantiate the class and call a deferred function
after advancing the clock as controls.
Gap: in `api/tests/e2e_tests/containers/services/test_workflow_draft_variable_service.py`,
check which factory creates the fixture in
`test_get_conversation_id_from_draft_variable_success`. The node factory can
receive the system node ID and satisfy the lookup even though the helper
skipped the system factory.
`web/app/components/header/account-menu/__tests__/focus.browser.spec.tsx` ›
"keeps focus in Preferences after the account menu finishes closing".
Gap: retain a reference to a menu item. Rename it or set `aria-hidden`
on the item before detaching it. Neither change should satisfy a check
for unmount. Repeat with synchronous removal on click.
Gap: use `web/test/browser-media-emulation.ts` to allow motion in
`web/app/components/app/overview/embedded/__tests__/embedded-dialog.browser.spec.tsx`
and `web/app/components/app/overview/settings/__tests__/settings-dialog.browser.spec.tsx`.
Check the draft input on the popup's opacity transition, then verify
focus after unmount. An empty collection of observed frames must fail
the motion case.
`web/app/__tests__/get-query-client.spec.ts` ›
“configures queueMicrotask once in non-test browser environments (%s)”,
`web/features/agent-v2/agent-editor/preview/__tests__/chat.spec.tsx` ›
“reports completion when continuing a loaded conversation with microtask query notifications”.
`web/app/components/evaluation/components/custom-metric-editor/__tests__/index.spec.tsx` ›
“leaves the saved evaluator label empty until its name is resolved”. Gap: hold both
notifications, then release them and await the label on the same button. The immediate
text check can fail even when the label appears.
`api/tests/unit_tests/repositories/agent/test_agent_version_repository.py` ›
`test_roster_versions_and_detail`. Gap: the fixture's `2026-01-05T03:04:05Z`
must give 1767582245 for version 4 under UTC, Los Angeles and Shanghai.
Gap: in `web/app/components/app/log/__tests__/index.spec.tsx`, run
"should use today when a cached period is unavailable to a Sandbox workspace"
at 02:00 UTC on 14 December 2026 with a UTC profile in Los Angeles.
The request starts on the 14th. The process-local expectation uses the 13th.
`api/tests/unit_tests/services/credentials/test_tool_runtime.py` ›
`test_valid_credentials_do_not_acquire_a_lock`. Gap: compare the ordered IDs collected
in two processes with different wall clocks.
`web/app/components/app/app-publisher/__tests__/version-info-modal.browser.spec.tsx` ›
“keeps invalid release metadata open and publishes the corrected title and notes”.
`web/app/components/plugins/marketplace/home/__tests__/home-trending-loop.browser.spec.tsx` ›
“wraps from the last banner back to the first visible slide in %s”.
`api/tests/unit_tests/services/billing_client/test_transport.py` ›
`test_request_error_is_retried_then_unavailable` checks five attempts and four waits.
`api/tests/unit_tests/core/helper/test_ssrf_proxy.py` › `test_retry_exceed_max_retries`
checks the delay sequence and the absence of a wait after the last attempt.
`api/providers/vdb/vdb-tidb-on-qdrant/tests/unit_tests/src/dify_vdb_tidb_on_qdrant/test_tidb_service.py` ›
`test_returns_none_after_max_retries`. Gap: for both final outcomes,
check 30 status reads separated by 29 waits and immediate return after
the final read.
Gap: in `web/app/components/app/app-publisher/__tests__/state.spec.tsx`
› “stops automatic status polling after a deployment request fails”,
check for one request at 2,999 ms and two at 3,000 ms. Make the second
request fail. The original counts at three and six seconds also hold
with a one-second interval.
Gap: no backend check rejects `time.sleep` in `api/tests`.
Gap: compare the image selected by `dify_sandbox_container` in
`api/tests/e2e_tests/containers/conftest.py` with the Sandbox image in
`docker/docker-compose.yaml`. The defaults still differ. Repeat with
`DIFY_SANDBOX_TEST_IMAGE` set and report which version the suite covers.
Gap: for the paired limits in `api/tests/e2e_tests/containers/conftest.py`, check the
timeout on the outgoing request. Simulate a worker error response and a transport
timeout independently, then check restoration of the client's original settings.

### DIFY-TEST-06 — Browser specs get their data from the contract-validated fake API

**Rule.** A `*.browser.spec.tsx` MUST serve API data with `setupFakeApi({ console: { … } })` from
`web/test/fake-api.ts`, so requests run through the real generated client and are validated
against the contract. It MUST NOT `vi.mock('@/service/…')`, stub `fetch`/`XMLHttpRequest`, use
`it.fails` with the fake, or exceed 500 lines. Any other retained mock of an owned path carries
`// boundary: <reason>`, and interactive Dify UI primitives are never mocked.

This also applies when a shared fixture installs the fake. An unhandled request
can otherwise satisfy an expected failure before the assertion is reached.

To assert a pending state, hold the matching request at the fake API.
Wait for its arrival and check the input before inspecting the UI.
Release it, wait for the consumer to settle and check the final call count.
When requests may arrive together, match each by a field or combination
of fields unique to that fixture. Assert the full set before assigning
outcomes. Reversing arrival order MUST NOT change which item fails.

Distinguish forwarding a synthetic progress event from measuring a transfer.
For upload progress, vary request and response sizes independently. Verify
the event source, byte counts and order against a native transport in a
separate check. The fake API can model the service response without
reproducing the browser's transfer events.

For a state derived from stored data, pair the browser case with a
producer test. Start from distinct stored outcomes and verify the field
the UI reads. Schema validation alone can accept a response that the
service never produces.

**Why.** A spec that mocks the service layer tests the component against whatever shape the mock
returns: it keeps passing after the request and response shapes changed.

**Evidence.**

- `web/docs/test.md` › Mock at Real Boundaries, API Data in Browser Specs.
- `854931071ff` test(web): serve browser spec service calls from a contract-validated fake API
  (#46695); `edf20bad2a2` chore(web): guard browser spec ownership policy (#46007).
- `33fe3ac7ac3` — a browser spec that mocked the console service was rejected by the policy check
  in CI and rewritten on the fake API.
- `8cc215c09f3` test(web): stabilize marketplace pagination response handling
  (#47439) checked page two at arrival before releasing it.
  `3e7a1058893` test(web): stabilize pending external agent save spec (#47545)
  counted creates after the dialog closed, including a second Enter during the hold.
- `639d97cddce` test(web): stabilize retrieval image upload retries (#47537)
  matched concurrent uploads by the two distinct fixture names. With identical
  names, a map keyed by name would silently discard one request.
- `db206174068` test(web): stub knowledge space detail prefetch in new-rag list browser specs
  (#47640) — the fake fails a test on any request without a handler.

**Test case.** `pnpm -C web lint:browser-spec-policy` (CI "Check Browser spec policy";
`web/scripts/check-browser-spec-policy.ts`).

`web/app/components/plugins/marketplace/list/__tests__/list-wrapper.browser.spec.tsx` ›
"keeps loaded cards and the result announcement while native scrolling fetches the next page".
`web/features/agent-v2/roster/__tests__/connect-external-agent.browser.spec.tsx` ›
"keeps Save visually primary and blocks repeated submission while creation is pending".
`web/features/new-rag/retrieval/__tests__/image-upload.browser.spec.tsx` ›
"keeps successful images while offering retry for only the failed upload".
Gap: give the two inputs the same name and different bytes. Select them
in both orders, reverse the replies and compare the retried body with
the failed one. Verify both previews and the restored Run action.

Gap: exercise the policy with a browser spec that calls `setupSidebarBrowser`
from `sidebar-browser-fixture.tsx`. An expected failure with the fake installed
by that fixture should be rejected just as it is with a direct import.

Gap: `web/app/components/base/agent-log-modal/__tests__/detail.browser.spec.tsx`
› “shows a failed execution consistently in its summary and metadata” supplies
`failed` directly. Reuse the persisted log in
`api/tests/unit_tests/services/test_agent_service.py`. After a message error,
`AgentService.get_agent_logs` still returns the same `success` as for a normal
message. Check the log outcome separately from that of an individual tool.

`web/test/__tests__/fake-api.spec.ts` › "answers XMLHttpRequest uploads with the uploaded form data".
Gap: hold the response to a multipart upload. The fake currently emits
progress only after reading the response and uses its size for both byte
counts. Compare with a native upload to a local server that delays its reply.
Include the multipart framing in the request size.
`web/service/console/__tests__/upload.spec.ts` ›
"sends the %s upload over XHR with auth headers and reports progress"
checks forwarding with an explicit event.

### DIFY-TEST-07 — A skipped test is temporary: it names its reason and is re-enabled by the fix

**Rule.** A test may be skipped only for an intermittent CI failure that cannot be made
deterministic, with a comment directly above it stating the observed failure, how often it
occurred and the condition for re-enabling. Use the runner's explicit skip mechanism.
A test MUST NOT report success by returning before the behaviour under test runs.
When re-enabling a case, restore the prerequisites, test selection and assertions together.
For a restored suite, verify that a deliberately wrong result fails the affected case.
Counting successful cases cannot detect a commented-out test body.
For an event-driven test, prove the specific subscription is ready
before performing the action. Match the resulting event to its source.
A global ready event can precede registration of an external path.
When one test reports a failure from another test's resource, track the
creator through teardown. Restore and run both cases together and alone.
For an optimistic update, wait for the matching write before injecting
a failure. A deferred response that can reject before a consumer attaches
MUST still deliver that rejection to the eventual caller.
A known product bug stays as `it.fails` (or an
inverted assertion with a `TODO` and issue link when the fake API is used). The change that fixes
the cause re-enables the test in the same commit. A flaky test that reflects a real race in the
product is a product bug to fix, not a test to delete.

**Why.** Behind one of three specs skipped in a single week was a real defect — polling that
never stopped — which the skip would have hidden.

**Evidence.**

- `web/docs/test.md` › Workflow (the `it.skip` / `it.fails` policy).
- `7df36fe9f53` fix: run frontend test failed and enable run test in CI (#17017)
  restored the web job but commented out both the parallel formatter call and its
  assertion. The runner could count the empty case as successful.
- `41bb6f3109` Revert "add vdb-test workflow run filter" (#28382) also disabled TiDB
  startup and replaced the provider checks with a bare return. The body remains empty
  in `api/providers/vdb/vdb-tidb-vector/tests/e2e_tests/test_tidb_vector.py`.
  A successful fixture setup can therefore produce a pass without a provider check.
- `2724ac4da46` test: skip flaky Vite backend-input reload test (#44983)
  disabled a Linux failure despite waiting for the watcher to start.
  #44915 restored coverage inside and outside the root. The external
  case also waits for the directory to appear in the watch list.
- `626bc98a6f7` test(web): let Monaco's editor worker load before it is
  terminated (#47023) restored the agent log and tool call tests skipped in
  #46982, #46997, #47005 and #47017. An interrupted worker import could
  report its error in the next test. The harness now defers termination
  until a message, an error or a 300 ms fallback.
- `1b1b1189410` test(web): re-enable the comment move-failure spec without an
  unhandled rejection (#47101) restored #47025. It observed the original
  promise immediately and waited for the write to the intended comment.
- `e62d1e37a52` test(web): skip two more specs that flake in CI (#46984)
  paused two unrelated failures. #47099 restored the plugin race with
  React's test helper. #47127 waits for the earlier answer to appear
  before clearing the session.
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
`web/app/components/base/agent-log-modal/__tests__/tool-call.browser.spec.tsx` ›
"reveals real readonly input and output editors and hides them when collapsed".
`web/app/components/base/agent-log-modal/__tests__/index.browser.spec.tsx` ›
"ignores a failed request after its record has been replaced".
`web/app/components/workflow/comment/__tests__/workflow-comment-layer-canvas.browser.spec.tsx`
› "returns a marker to its place when moving it fails, keeping its thread".
Gap: reject the deferred move before the handler attaches. Verify no unhandled
rejection and that the later consumer still receives the same failure.
`web/app/components/workflow/run/utils/format-log/parallel/__tests__/index.spec.ts` ›
“groups parallel nodes into a titled tree and preserves branch titles” checks the
actual tree. In a disposable copy, remove a branch from the result and verify failure.
For the provider suite, make the provider verification fail in a controlled run.
The enabled case must fail and the disabled case must appear as skipped. Check the
runner's selected tests and outcome report as well as its exit code.
`packages/openapi-content-mapper/test/source.test.mjs` ›
“Vite refreshes command sources for input additions and removals
(outside root)” matches the changed input against `triggeredBy`.
Verify both the reload and the resulting command list.

### DIFY-TEST-08 — Fix what a check reports; a suppression carries a reason and is temporary

**Rule.** Fix a lint, type or guard finding in the code. An inline suppression MUST be
permitted by the applicable rule allowlist and carry a reason on the same line. File-wide
disables are forbidden. Production TypeScript MUST NOT use `@ts-expect-error`, `@ts-ignore`
or `@ts-nocheck`. A type assertion in a test may use `@ts-expect-error` with the required
description. The suppression baselines (`oxlint-suppressions.json`, the
Git baselines of the `scripts/check_no_new_*.py` guards, the legacy import-linter exceptions)
only shrink: a change MUST NOT add an entry, and removes the entries of the code it touches.
Before deleting an unused lookup key, check whether the caller reads a
literal property of the same name by mistake. Test with different values
under the literal and computed keys, then vary only the selector. A
fallback can make the result look plausible in every case.
Verify that a lint rewrite still accepts every supported input shape. Set
membership requires hashable inputs. An equality check against a short sequence
can also accept a list or dictionary.
When replacing a private API to remove a type suppression, check the
meaning of the return value at its first use. A directory name and a
filename can both type-check as strings.
When a rewrite changes how an error is constructed, trigger the error
through its caller. Check the exception type and the public diagnostic.
A formatter can raise a second exception that maps to the same status.
Keep changes to literal data separate from automatic prose corrections.
If a rewrite touches a vocabulary, compare the parsed sets and run the
same inputs through the primary consumer and its fallback.
Restrict method renames to receivers of the migrated type. A model can
contain a plain dictionary with a method of the same name. If a caller
catches exceptions, verify the number and contents of the outputs.
A per-file count cannot identify which finding it covers. Check the changed calls,
including uses of existing aliases. Replacing an old violation can keep the count flat.
For dependency rules, exercise equivalent syntax against the same target.
Where a module boundary includes types, check a type import declaration and
an inline import type separately. A type query has a different syntax tree
from a dynamic import even when both contain the same module string.
When an entire package is forbidden, test a new child outside the
existing list of submodules. A list of today's children leaves additions
uncovered. Use the package boundary when all children share the rule.
State whether the boundary includes transitive dependencies. Test both
a direct import and a path through an otherwise permitted module.
After moving a guard, its targets or its exceptions, verify the paths it actually scans.
Place a known violation in a disposable copy of the intended tree and run the normal
entry point. It MUST report that file and still allow the named exception. A direct
test of the matcher cannot establish that the guard visits the file. Test an adjacent
file without an exception as well. A clean result for the exempt file can also mean that
the destination directory never inherited the rule.

Recognise suppression directives only in comments and apply them to the
intended declaration. The same text in a string literal MUST leave the
diagnostic intact. Check a sibling method in both cases.

When several scopes configure the same lint rule, check the effective
restrictions in a file that matches all of them. Trigger one diagnostic
from each scope in that file and verify its rule and location. A later
override can replace the entire option list.
When speeding up lint, account for rules and presets removed or disabled
separately from findings fixed in source. Replay a known violation on
unchanged source with each configuration. A smaller suppression file
can simply mean that a rule stopped running.

When retiring file exclusions, compare the files selected in project mode
before and after the change. Account for files added back to the exclusion
list even if its total size stays the same or shrinks. Explicit file arguments can bypass the
project exclusions. For a move, verify the replacement path as well.
Count newly checked files against the tree at that revision. Removing
a stale exclusion adds no coverage, even if a later change reuses the path.

For a check that combines files, run it with one violation in the first file,
then only in the last. Each run MUST identify the offending item once and fail
the command if the check is blocking. A clean run MUST succeed.

Before replacing a blocking check with an automatic fix or a report,
verify the exit status with an error that the tool cannot repair.
Use the same resolved files for detection, repair and verification.
For structured data, match each finding to its full key path. Before
writing, parse the proposed output and verify that only the intended
entries changed. Leave the file intact if a match is ambiguous.
If different names can select the same file, exercise each accepted
spelling or reject unsupported spellings before making changes.
Run the actual command in a disposable directory, read back the
written files and run the check again without repair. Keep
a blocking check for residual errors. Disabling a report consumer must
leave a step that still fails on them.

When a suppression protects an intentional language feature, test the consumer
that depends on it. A generator can emit progress and return a separate result.
Check both the yielded items and the terminal value. A loop over the items alone
discards the latter.

A guard that attributes new findings to one PR MUST compare the tested synthetic
merge with its actual target parent. A target that advanced after the event can
otherwise contribute unrelated findings. Use the declared base for a merge group
and the index for staged changes. Fail explicitly if a required revision is missing.

Keep path parsing separate from source decoding. Use Git's NUL-delimited file names
for machine input. A whitespace split of a display diff cannot recover every path.
Read and write repository text in its declared encoding, including generated
files. Changing the current examples to ASCII can conceal a locale dependency.
Run the guard on non-ASCII source and on a non-ASCII path independently.

**Why.** A suppression without a reason is never revisited: the baseline grew to hundreds of
entries for rules about stale effects, unreachable controls and state copied in effects, and
each had to be worked off file by file.

**Evidence.**

- `b3902374ac6` chore: drop slow lint rules (#31205) disabled React
  Compiler checks and removed the SonarJS preset. The baseline lost
  237 React findings in 132 files with no source changes. #40427 later
  replaced the uploader's render-time ref access with lazy state.
- `2b28de9171f` chore(tooling,openapi-content-mapper,web): consolidate
  config-level lint overrides (#47679) allowed explicit list roles on
  `ul` and `ol` and scoped Node test imports to two suite directories.
  A redundant button role still produces a diagnostic.
- `4c4f6e362f8` chore: lint code to remove unused imports and variables
  (#7033) removed an unused locale calculation. The label already read
  the literal keys `toolName` and `language`, so the cleanup preserved
  the wrong lookup. #44260 restored a locale dependency and indexed
  the metadata by the actual tool name.
- `14a19a3da98` chore: apply ruff's pyflakes linter rules (#2420)
  corrected a missing format argument in date validation. Both versions
  returned 400 through the request parser. Before the fix, the message
  contained only the missing key and the validator raised `KeyError`.
- `d2f234757ba` example try rm ignore (#24649) used the temporary
  directory as a filename component. Opening the resulting nested
  path failed before extraction. #33241 restored the filename generator.
- `eb321ad6148` chore: Add a new rule for import lint (#30526) blocked two
  direct workflow imports outside listed exceptions. An import through
  a helper was explicitly allowed.
- `0934b89da94` chore(import-linter): add a rule to make model_runtime
  isolate (#31706) named individual `core` packages. An import from
  a new sibling passed. #32858 moved the runtime into the graph
  package and #33580 widened the boundary and removed exceptions.
- `44e85c0023b` fix(api): Fixing API contract generation infrastructure
  (#38042) limited class-level ignore scanning to the declaration.
  The method scanner still treats a hash inside a string as a comment.
- `0752ade1ef1` test(api): stop excluding the console and web controller
  tests from strict pyrefly (#45097) removed eight entries. Only five
  files existed. The web message path later returned with different tests.
- `3b53f482a10` test(api): bring the console hit testing tests under strict
  pyrefly (#45967) and `1ee97a71474` test(api): bring the model manager tests
  under strict pyrefly (#46332) removed two exclusions. The retrieval
  refactor (#44483) restored both while retaining the tests.
- `5199e1cb762` test(api): bring the dataset hit testing tests under strict
  pyrefly (#46363) included the base suite. `da2e57d0892` test(api): bring
  the console files tests under strict pyrefly (#46362) exchanged one
  exclusion for the other. `d27e28dc176` test(api): drop four already-strict
  test files from the pyrefly exclusions (#47112) restored the base suite.
  The container webhook test from the same change was excluded again in #44483.
- `f8e5341ac0b` ci: add diff to lint ci (#17874) asked Ruff to show
  proposed edits. With only an ambiguous variable name, the diff was empty
  and the command succeeded. `f3c5d77ad50` chore: remove duplicate Python
  style checks handled by autofix CI (#24833) later removed the regular
  check while autofix still ran with `--fix-only`. `e5122945fe1` Fix: Use
  --fix flag instead of --fix-only in autofix workflow (#25425) made
  remaining errors fail the step.
- `b06c7c8f33c` ci: disable limit annotation (#31072) disabled the report
  reader while the lint command could still fail without failing its step.
  #31157 restored a blocking lint invocation.
- `aad6f340b3a` fix (#8322 followup): resolve the violation of pylint rules
  (#8391) changed four filters to set membership. The crawler already built
  a nested dictionary with default options. `86f90fd9ff4` chore: skip PLR6201
  linter rule (#8666) restored the sequence checks.
- `01d500db149` fix: autocorrect everything in web (#20605) also replaced
  an ideographic space with an ASCII space in the backend stopwords
  and removed ten fullwidth digits. The default extractor masked the change.
- `f976740b57b` improve: mordernizing validation by migrating pydantic from
  1.x to 2.x (#4592) changed `metadata.copy()` to `metadata.model_copy()`
  in an old indexing helper. It caught the dictionary's `AttributeError` and
  produced no answers. The active QA processor kept `copy()`.
- `f4d4a32af2e` Feat/enhance i18n scripts (#23114) reported a redundant
  root `pickDate`. The merged Chinese catalog lost the required nested
  `operation.pickDate` instead. #23175 restored it and removed the root.
- `f9b3cd1b685` i18n: enhance check-i18n script with precise filtering
  and multiline support (#23298) separated `app` from `app-debug` and
  handled split strings. An intervening comment could still leave a
  string without a key. #30114 replaced the line editor with JSON edits.
- `62376f507b9` chore(web): remove stale i18n check test (#34237)
  deleted a test-local TypeScript reader and line editor. The command
  already read flat JSON. Both paths had tests or logic for key names,
  but the suite never exercised file selection through a real write.
- `0cfcc97e9d7` feat: support auto generate i18n translate (#6964) carried
  forward a checker that replaced its results on each file and counted root keys
  twice. It printed missing keys without failing. The current
  `web/scripts/check-i18n.js` accumulates namespaced keys and sets a failing exit code.
- `1212bb35831` ci: enable Ruff B901 (#44104) kept five explicit
  generator returns. Agent and skill callers assign the result of `yield from`.
- `ddfd04bf63c` feat(tooling): add dify/feature-boundary lint rule for vertical module boundaries
  (#48103) checked declarations, re-exports and literal dynamic imports.
  The visitor misses inline TypeScript import types.
- `98f67e9c827` fix(ci): make no-new-getattr guard stable in shallow PR checkouts
  (#38480) made the caller select a base revision or the index. An explicit event
  revision alone still cannot establish which target the runner merged.
- `3bbbf0ce2ee` refactor(tooling): enable oxlint correctness category and upstream presets
  (#47731) combined upstream restrictions with the web storage and transport rules.
- `201f46f19af` chore(web): guard handwritten requests with native lint rules (#44436)
  showed that a second direct call exceeds the baseline while another use of an
  already recorded alias can pass unnoticed.
- `47415f9f63` chore(tooling): enforce inline disable allowlist and production ts-comment ban
  (#47687) — restricted suppressions to approved rules and scoped the documented type-error
  exception to tests. See `packages/tooling/lint/governance.ts` for the allowed files and rules.
- `c5bb93173b4` fix(web): eliminate unnecessary inline lint and TS suppressions (#47680);
  `419d41eac2d` fix(web): eliminate all react-hooks/exhaustive-deps suppressions (#47668);
  `5613273ee01` fix(web): eliminate all eslint-react/set-state-in-effect suppressions (#47675);
  `e4f5153090f` fix(web): eliminate all jsx-a11y oxlint suppressions (#47670).
- `docs/BACKEND_ARCHITECTURE.md` › Boundary contracts ("The legacy layering baseline only
  shrinks: never add an exception").
- `04158ac8ea8` ci: replace custom noqa markers with guard ignores (#39679)
  required an exact rule identifier and a reason in `scripts/ast_grep_guard.py`.
- `c30af58ac4d` chore: remove non-ASCII characters in .env.example (#31638)
  also set UTF-8 on both inputs and on the generated Compose file. This
  preserved later non-ASCII template edits under an ASCII process locale.
- `79006bed544` fix(scripts): decode git and ast-grep output as UTF-8 in ast_grep_guard
  (#44687) covered Chinese source in an ASCII-named file. The hunk parser still splits
  a display header on whitespace.
- `2bdcbe96c52` test: enforce centralized config overrides (#40869) searched below
  the test file. `bf2f058ab3` test(api): align unit and E2E suites with production
  structure (#44605) moved the guard to the contract suite. The same search now
  examines that suite and misses the unit tests. The relocated Ruff exceptions also
  refer to files outside the directory that supplies the stricter rules.

**Test case.** `api/tests/unit_tests/core/datasource/test_datasource_manager.py` ›
`test_stream_online_results_sets_credentials_and_returns_empty_dict_online_document`
checks the emitted text and the returned dictionary independently.
`web/app/components/base/chat/chat/thought/__tests__/index.browser.spec.tsx` ›
“keeps each tool’s request and response paired through keyboard disclosure and streaming completion”
checks the English label and an unlabelled tool.
Gap: add a literal `toolName.language` entry with a distinct label. Keep
the tool and its response fixed while switching from English to Chinese.
The name must follow the selected translation, even with that entry present.
`api/tests/unit_tests/core/rag/index_processor/processor/test_qa_index_processor.py` ›
`test_format_qa_document_builds_question_answer_documents` checks two
answers. Applying only the historical method rename produces zero.
`api/tests/unit_tests/controllers/console/app/test_statistic.py` ›
`test_statistics_reject_invalid_dates_after_app_admission` exercises
the current parser and checks the error code and offending date.
`api/tests/unit_tests/services/extraction/test_processor.py` ›
`test_load_from_url_builds_temp_file_with_correct_suffix`.
Gap: in text and document modes read the downloaded bytes from the
actual path during extraction. Check removal after returning.
Gap: verify `domain-boundary` in `api/.importlinter` rejects an import
from a newly added `core` package even before that package is named
in a configuration file.
Also reach the database extension through an intermediate module.
Check the reported chain against the intended boundary.
Gap: in a disposable tree with `api/tests/unit_tests/pyrefly.toml`, place
the same invalid assignment in `controllers/console/datasets/test_hit_testing.py`,
`core/test_model_manager.py` and `core/rag/datasource/vdb/test_vector_factory.py`
under that directory. Compare the covered files from `pyrefly dump-config`
with the diagnostics. Today only the third is checked in project mode.
Removing the two exclusions should expose all three errors.
For a historical comparison, check out the paths in the same revision as
the configuration. At `0752ade1ef1` there is no
`api/tests/unit_tests/controllers/web/test_message.py` to check.
Repeat in the separate container test project with
`api/tests/e2e_tests/containers/services/test_webhook_service.py`. Explicit
file mode still reports an error there even though project mode skips it.
Gap: when changing a payload filter, compare the emitted request for defaults,
a list, a nested object, zero and false. Verify that only the documented
missing values disappear and that each valid input reaches the sender.
Gap: run `node web/scripts/check-i18n.js --file alpha zeta --lang de-DE` in a
fixture with both namespaces. Omit the same key from each file in turn. Check
the single qualified name and exit status, then restore the key and expect zero.
`web/scripts/__tests__/check-i18n-plurals.spec.ts` ›
“preserves Russian plural variants when the CLI removes unrelated extra keys”.
Gap: remove an extra `pickDate` beside a valid `operation.pickDate`
in the same catalog. Parse the result, compare all surviving values
and verify that a second run leaves the file unchanged.
Gap: target `app-debug` and `appDebug` separately. Both find the extra
key. With the second spelling `--auto-remove` reports success but leaves
the file unchanged. Check a missing interpolation variable too, with
a neighbouring file outside the selection.
`api/tests/unit_tests/dev/test_lint_response_contracts.py` ›
`test_method_ignore_comment_does_not_skip_sibling_methods`.
Gap: in a DELETE method that returns a body with 204, replace an ordinary
string with `"# response-contract:ignore"`. The mismatch currently disappears
just as it does with an actual comment. A valid POST remains in the report.
`packages/tooling/vitest-rules.test.ts` ›
"allows node:test imports in openapi-content-mapper mjs suites while enforcing vitest/no-import-node-test elsewhere".
Gap: lint both lists and a button with explicit roles in one file.
Expect a finding only on the button. For `react/refs`, check the old
render-time access in [the uploader at #31205](https://github.com/langgenius/dify/blob/b3902374ac6dfd038b65c506e878ec8123450c1c/web/app/components/base/file-uploader/store.tsx)
and the current `web/app/components/base/file-uploader/provider.tsx`
with the same rule enabled.
`packages/tooling/plugins/eslint/rules/feature-boundary.test.ts` exercises
production imports and route exceptions. Gap: from a new file under
`web/service/`, reference `LegacyHumanInputFormData` from
`@/features/human-input/form/types` with both `import type` and the inline
`import("…").LegacyHumanInputFormData` form. Only the declaration is flagged.
Lint rules `dify/require-disable-directive-description`,
`dify/no-restricted-disable`, `dify/no-file-wide-disable` and `typescript/ban-ts-comment`
(`packages/tooling/lint.config.ts`, `packages/tooling/lint/governance.ts`). The guards accept
`guard-ignore` only with a reason. Gap: no check fails when `oxlint-suppressions.json` grows.
`packages/tooling/handwritten-api.test.ts` ›
`preserves default global and property restrictions alongside storage and transport rules in web production TS files`
checks all six diagnostic locations in both TS and TSX.
`packages/tooling/handwritten-api.test.ts` compares the diagnostics for a new direct
call with those for another use of an existing alias.
`api/tests/e2e_tests/contracts/test_config_overrides.py` ›
`test_unit_tests_use_validated_config_overrides`.
Gap: verify that a direct configuration assignment under `api/tests/unit_tests` fails
the guard after relocation. Keep `api/tests/helpers/unit/config_override.py` as the
permitted mutation point. Verify which Ruff rules apply to a new sibling test.
`api/tests/e2e_tests/contracts/commands/test_check_no_new_test_doubles.py` ›
`test_pr_merge_uses_the_tested_target_revision`. Repeat with a new guard violation
on the target between event delivery and merge. Only the topic change should count.
`api/tests/e2e_tests/contracts/commands/test_ast_grep_guard_encoding.py` ›
`test_staged_guard_reports_violation_in_non_ascii_source`.
Gap: put the same example in a path containing a space and one containing Chinese
characters. Check the diagnostic and file name against the index and a base revision.

Gap: add a Chinese comment to the template and regenerate with Python UTF-8
mode and locale coercion disabled under the C locale. Verify the generated
bytes against a UTF-8 run, then repeat with the change confined to the env file.

Gap: run the commands from `.github/workflows/autofix.yml` on an isolated
module with an unused import and an ambiguous variable name (`l = 1`).
The import should be removed and the step should still fail. Repeat with
only the ambiguous name, only the unused import and a clean file.
Disable annotations and verify the same pass or fail decisions.

`api/tests/unit_tests/core/rag/datasource/keyword/jieba/test_jieba_keyword_table_handler.py`
› `test_init_builds_fallback_tfidf_when_jieba_has_none`.
Gap: compare `file-3` and `file-３` with both vocabularies. The default
extractor returns only `file` throughout. The fallback with Jieba
tokenisation gains `３` only for the fullwidth case.

Gap: exercise `packages/tooling/scripts/audit-inline-suppressions.ts` with a
real zero-context Git diff for a path containing a space. Add a rule on
a continuation line of an existing directive. The file header's trailing
tab currently prevents the notification script from reading the whole
comment. Check the lint result independently.

### DIFY-TEST-09 — Stage files by name; never commit local tool output

**Rule.** Stage with explicit paths, or review `git status` and `git diff --cached --stat` before
committing; `git add -A` / `git add .` is not used. Output of local runs (coverage databases,
target manifests, screenshots, `web/.vitest-browser/`) is never committed; a tool that writes
into the repository root gets its output path moved or ignored first.
Run `git diff --cached --check` to catch conflict markers. Exclude unrelated
lockfile edits. When a lockfile resolution belongs in the change, verify
a frozen install against the staged manifests in a clean workspace.
After merging an updated base, compare the resolved packages with the
target branch immediately before integration. Review each downgrade,
including transitive packages in a different dependency group. A frozen
install can faithfully reproduce an unintended rollback.
For a dependency fix, trace each affected consumer to the version it
resolves. Check direct and transitive dependencies independently, including
optional platform packages and separate workspace lockfiles. Verify that
an override changes the intended resolution. A selector can appear in the
lockfile without matching any request. When changing its range, check
which previously newer resolutions it can replace.
Check that every input copied by the dependency installation stage exists
in the committed build context. A local ignored file can hide a deletion.
A pre-commit repair MUST preserve the index boundary. Apply fixes to the staged
content and keep unstaged edits out of the commit, including edits to the same file.
A job publishing generated edits MUST derive its allowed paths from its declared inputs
and compare the staged paths against them. Stop on out-of-scope edits before committing.

**Why.** A 9 MB coverage database and a CI target manifest were committed with a translation
change and had to be removed by a follow-up commit; they remain in that branch's history.

**Evidence.**

- `4c1cfd92780` chore: address security alerts on braces escape and KaTeX
  (#3301) updated the direct KaTeX dependency to 0.16.10. The Markdown
  renderer and math extension still resolved 0.16.8 through a different
  selector. `81e1b3fc61c` chore(deps): bump katex from 0.16.8 to
  0.16.10 in /web (#3307) made both selectors resolve to 0.16.10.
- `ee78ffcdb14` chore: fix dependabot alerts (#33277) recorded a
  comma-separated range for DOMPurify. The direct version was 3.3.2.
  Monaco still resolved 3.2.7. `fa542f66280` chore: update deps
  (#33618) changed the separator to a space. Monaco moved up to 3.3.2
  and Mermaid moved down from 3.3.3 to 3.3.2.
- `6ac9896fc72` chore(deps): bump pydantic-settings from 2.16.2 to
  2.16.3 in /api in the pydantic group (#46923) also rolled back
  datasets from 5.1.0 to 5.0.1 and huggingface-hub from 1.33.0 to
  1.16.1 in the API lockfile. The configuration tests exercise neither
  of those downstream consumers.
- `f28d9936077` chore(deps): bump transformers from 5.6.2 to 5.10.1
  in /dify-agent (#41608) updated the server dependency reached through
  Graphon. `2619d172dc1` chore: run dify-agent typecheck in python-style
  (#41701) kept the topic branch's older 5.6.2 through two merges from
  main. The API kept 5.10.1. `4223b8eb0f7` chore(deps): bump transformers
  from 5.6.2 to 5.16.1 in /dify-agent (#42054) advanced the Agent copy again,
  along with its tokenizer and tensor dependencies.
- `e2037cf22be` fix: yarn lock file missing (#5703) and `5d85fad5229`
  Revert yarn.lock (#7234) restored the exact files deleted by a deployment
  change and later by a vector database change. Both times the Web image
  still copied the missing file before installing dependencies.
- `e47f6b879af` add help wanted issue template (#1199) also introduced
  three conflict blocks in `web/yarn.lock`. Removing the markers left a
  parseable file missing three dependency selectors. All three reappeared
  in a later Firefox fix.
- `c00770708c1` feat(tidy): call the feature 内容体检 in Chinese… — the stat shows `cov | Bin 0 ->
  9351168 bytes` and `glue-files | Bin 0 -> 1380 bytes` next to the locale files.
- `617738bc4db` chore: remove local coverage output committed by mistake.
- `715bc7cd95e` fix(dx): repair and restage Python files in pre-commit (#41877)
  replaced directory-wide repairs with commands run through `vp staged`.
- `424d34a9c0` fix(ci): structure i18n sync payload and PR flow (#34342) moved publication
  out of the translation prompt. The workflow identifies a set of files and languages,
  but still stages the entire locale directory.

**Test case.** Gap: `.gitignore` ignores `.coverage*`, `htmlcov/` and `coverage.json` but nothing
rejects a new large binary; proposed: a pre-commit or CI check that fails on a new non-text file
over 1 MB outside the asset directories.
Gap: merge a change of development tools from an older branch after a
server dependency upgrade. Resolve both lockfiles. Compare the server
dependency in each against the newer base, even when the manifest test
and frozen installation pass.
Gap: with a direct dependency at 3.3.3 and two consumers requesting
`3.2.7` and `^3.2.7`, resolve once with `>=3.1.3,<=3.3.1` and once with
`>=3.1.3 <=3.3.1`, targeting 3.3.2. pnpm 10.32.0 and 10.32.1 left the
first pair at 3.2.7 and 3.3.3. The second selector moved both to 3.3.2.
Check the exact request and the downgrade of the ranged request.
Gap: stage an unrelated lockfile conflict alongside a template edit.
Check that the index check fails. In a separate dependency change remove
a required transitive entry while keeping the file parseable. Verify that
the frozen install fails and leaves the lockfile unchanged.
Remove the lockfile from a disposable index while keeping it in the working
tree. Check the install stage against the exported index. The missing
input should be detected before dependency resolution.
Exercise `.vite-hooks/pre-commit` with two distant edits in a file whose name contains
a space. Stage one edit. Check that only its repair enters the index, the other edit
survives in the working tree and a second unstaged file is untouched.
Gap: give `.github/workflows/translate-i18n-claude.yml` one target locale and file.
Also modify the source and a different locale. Require publication to stop, including
when an unrelated file was already staged.

### DIFY-TEST-10 — A branch that deploys is gated like main, and is fed from main

**Rule.** Every workflow gate that runs on pull requests to `main` also runs on pushes to a
branch that deploys an environment. A change reaches such a branch by merging `main` after its
pull request passed; a commit made directly on it MUST pass the same local gates
(DIFY-TEST-01) first. Branch names in workflow triggers are checked against the names the deploy
workflows use, and deployment-gate logic is itself tested. An aggregate gate MUST depend on
every required job and check each result. Keep required status reporting separate from
the work a classifier can omit. A skipped, cancelled or failed job cannot prove success.
Treat an absent or unrecognised selection flag as an error. Only an
explicit negative decision permits an unaffected suite to skip.
An unaffected change needs a successful classification. A superseded run needs an
explicit supersession decision. Verify the replacement run on its own revision before
using its result for deployment. Let one layer coordinate cancellation so that a parent
and its reusable workflow cannot independently cancel the status reporter.
Only interchangeable runs may share a cancellation group. Include the suite
and the identity of the change being superseded. A branch name can recur
in unrelated forks. When splitting a job, keep every required result
independent even if the jobs select overlapping paths.
For a merge queue, separate checks on PR metadata from checks on the
combined tree. A required PR-only job may report why it has no work on
a merge group. It MUST NOT edit the temporary ref or assume a PR payload.
Run applicable code checks on the combined revision.
Trace each deployment from the build trigger through the completion event and
job condition to the intended environment. Check the selected host and script
together. When a branch changes, verify both that the new path runs and that
no other workflow still deploys the same revision to that target.
For a required rollout, verify that the resolved target list is nonempty and
that each target acknowledged the request. Distinguish acceptance from completion.
If the rollout stops partway, report which targets were updated, which refused
and which were never attempted.
Check a reusable workflow together with its callers on the same revision.
Every local job that uses another workflow MUST resolve to a callable
entry point with compatible inputs. Apply path filters at the caller
when they decide whether to run the job. A push trigger alone cannot
serve a caller.
Validate every workflow variant that carries the same logic. Parse the workflow first,
then check the extracted shell or script using the interpreter that will run it.
A multiline change can break the outer document even if the inner script is valid.

**Why.** A lint failure can block everyone sharing a deployment branch. A required status
can also turn green while an omitted dependency is still running or has already failed.

**Evidence.**

- `.github/workflows/knowledge-fs-ci.yml` — triggers on `main` and on a deployment branch; its
  coverage step notes "Mainline syncs are already gated on main; cover deployment-branch changes
  made after the newest sync instead of the merged diff."
- `.github/workflows/knowledge-fs-ci.yml` › `final` waits for both quality and vector jobs.
  The affected path requires both to succeed. `c389d67c28` fix(ci): skip KnowledgeFS
  finalization on cancellation (#47199) also stopped the final job when the whole workflow
  is cancelled. Check the dependency list and the result predicate together.
- `e8657cc3de6` chore: Support merge queue status checks in required CI
  workflows (#34133) registered three workflows for merge groups. The title
  and autofix jobs only explain the skip on that event. Main CI still
  evaluates the change.
- `1f96da5e6d` fix(ci): always report required style checks (#40684) kept the caller
  active and passed the skip decision to the reusable workflow. `29a4897e73` fix(ci):
  prevent false failures from superseded runs (#40699) gave the duplicate check time to
  publish its result before the required status jobs evaluated it.
- `ce27ef9dc3c` ci: reduce main CI orchestration scheduling overhead
  (#43114) removed the skip jobs. Each reporter now requires an explicit
  selection result on runs that were not superseded. Previously a
  successful skip job could mask an empty selection flag.
- `82a775eca34` chore(ci): separate vector store tests into new workflow (#10354)
  copied the API cancellation group into the vector suite. Both workflows
  selected Docker changes. `eafe5a9d8f3` chore(ci): bring back poetry cache to
  speed up CI jobs (#10347) also gave the vector suite a distinct group.
- `24fe95308af` fix: YAML syntax error in pyrefly-diff-comment workflow (#32718)
  fixed the comment consumer. `e4316a9bf6d` fix(ci): fix invalid workflow file
  pyrefly-diff.yml (#32728) repaired the separate inline version.
- `82068a6918d` add vdb-test workflow run filter (#28336) replaced
  `workflow_call` with a filtered push. The main CI job still used
  the workflow. The revert in #28382 restored the entry point.
- `298d8c2d881` Update deploy-dev.yml (#26712) restored the development host.
  #26029 had changed the branch filter and #26030 the job condition. The workflow
  still selected the RAG host after both edits.
- `e988266f536` chore: update HITL auto deploy workflow (#32040) aligned both
  downstream checks on a branch that did not trigger the image build.
  `552ee369b2b` chore: update deploy branches for deploy-hitl.yaml (#32051)
  moved both checks under the existing `build/**` trigger.
- `34e55028aea` Feat/enteprise cd (#25485) indented the here-document terminator
  inside the workflow script. `af7f67dc9c2` Feat/enteprise cd (#25508) used a
  single JSON string and made HTTP errors fail the step. Empty destinations and
  a redirect can still produce a successful exit without an acknowledgement.
- Review finding on PR #45514: a lint-only failure on a deployment branch blocked a deploy (no
  dedicated commit).

**Test case.** `node --test .github/scripts/knowledge-deploy-gates.test.cjs` (job step "Test
deployment revision gates").
`api/tests/e2e_tests/contracts/dev/test_knowledge_fs_ci_workflow.py` ›
`test_required_dify_gate_status_fails_closed` runs the final shell step for affected changes.
`test_dify_deployment_has_one_owner_and_uses_tested_revision` checks the deploy trigger and
checkout. Gap: compare the deployment branches against the corresponding CI push triggers
and exercise the unaffected path when change detection fails. Run the final steps in
`.github/workflows/main-ci.yml` with a missing classification, a failed required job
and an explicitly superseded run. The duplicate path currently returns success even
when supplied a failed classification. Check which run actually satisfies the gate.
Parse `.github/workflows/pyrefly-diff.yml` and `.github/workflows/pyrefly-diff-comment.yml`.
Compile both extracted comment bodies as asynchronous functions. Check an empty result
and a multiline diagnostic without posting to a real issue.

Gap: exercise a PR and a `merge_group` requesting checks on main.
Verify that both PR-only workflows report a status, that only the PR
can invoke the title validator or autofix action and that a failing
code check on the combined tree still blocks the merge group.

Gap: join the push filters in `.github/workflows/build-push.yml` with each
`deploy-*.yml` consumer. Change only the host, the script or the job condition.
Each mismatch must be detectable even when the trigger matches.
Run the extracted Enterprise deployment step against a local recorder with
synthetic inputs. Check the JSON bytes, empty targets, a redirect and a failed
second request out of three. Record calls and exit status separately.

Gap: resolve the workflow references in `.github/workflows/main-ci.yml`.
Replace only the vector suite's trigger with a push to main. Both files
still parse. The caller check must fail even when the changed paths
would skip that job.

Gap: evaluate the groups in `.github/workflows/api-tests.yml` and
`.github/workflows/vdb-tests.yml` for one change selecting both suites.
Repeat with two PRs from identically named branches in different forks.
The suite prefixes differ, but the same suite still uses the head branch
name for both PRs. Only a later run for the same change and suite may
supersede an earlier one.

### DIFY-TEST-11 — Link product scenarios from the tests that verify them

**Rule.** The link between a specified scenario and its test MUST be written in the test, as a
`spec: <capability>/<scenario-slug>` comment directly above it, and MUST be checked by a gate.
A product specification, README or review note MUST NOT maintain a manual scenario-to-test
mapping. The test cases in this architecture rule book illustrate engineering constraints.
Record missing scenario coverage with a reason in the capability's `coverage-gaps.md`.
Generate the report on demand and keep it out of version control.

Match every promised outcome to an assertion. A single scenario can cover
several effects that require different tests. If any effect is still unverified,
keep the gap and name that effect. Check that the runner collects an active
case for each claimed test. A comment above a skipped case or an empty suite
can satisfy a source scan.

For Cucumber, verify that the runner discovers the scenario and binds
each step exactly once across all imported directories. Inspect the
step results in the message report. The dry run can exit successfully
with undefined or ambiguous steps. A matched step still needs an
executed assertion before it verifies a promised outcome.

Before recording a gap, look for existing assertions in other layers and in
parameterised cases, including tests without a marker. Add the link at the
assertion's test. Describe any missing behaviour in the gap, without keeping
a second list of test names there.

**Why.** A hand-written table of "scenario → test" is correct only on the day it is written.
Tests are renamed, merged into table-driven cases or deleted, the table still says "covered", and
a reader trusts a guarantee that no longer exists.

**Evidence.**

- `477d11a65af` docs(openspec): clarify in-place spec proposal and
  Cucumber E2E workflow (#47808) documented extraction from Markdown.
  #47737 removed that extractor. The runner now selects `.feature`
  files under `e2e/features/`, and the coverage check follows references
  back to Markdown scenarios.
- `fa34054254` docs(openspec): specify the Agent Knowledge Base and add repository-wide
  architecture rules (#47737) introduced the coverage check. The first version of the
  knowledge-base specs kept a hand-written `verification.md` per capability. Converting those
  references to `spec:` comments revealed 25 tests missing under the cited names. Several had
  been folded into the table-driven
  `test_route_behaves_as_recorded` in `api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py`,
  and others had no matching test. Nothing had reported it.
  The invitation scenario in the same change promises list removal, invalidation
  of the old link and release of a reserved seat. Its linked browser journey
  checks that the pending row is absent after a reload.
  The upgrade gap notes also list a competing retry as untested. The snapshot
  service test already submits that retry and expects a conflict.
- `scripts/check_openspec_coverage.py` and `openspec/README.md` › "How a scenario is verified".

**Test case.** `python scripts/check_openspec_coverage.py` (workflow `openspec-coverage.yml`);
`api/tests/e2e_tests/contracts/commands/test_check_openspec_coverage.py` ›
`test_a_reference_to_a_renamed_scenario_fails`,
`test_a_scenario_without_a_test_or_a_gap_entry_fails`,
`test_a_stale_or_invalid_gap_entry_fails`. Gap: the check proves that a test claims a scenario,
not that its assertions cover it.

`api/tests/unit_tests/services/test_dataset_knowledge_fs_upgrade_service.py` ›
`test_retry_rejects_when_another_dataset_job_is_active` seeds a failed job
and a running one for the same dataset. This covers the service refusal.
Gap: add a regression test for the HTTP response when the service refuses the retry.

`e2e/tests/cucumber-messages.test.ts` › "returns zero when the selector starts no scenarios".
Gap: run `vp run check:scenarios` in `e2e/` with one undefined step,
then add a matching definition in each of two directories. Both runs
currently exit zero. Require a failure for either result. With a
single definition that would throw, expect discovery to succeed
and actual execution to fail.

Gap: in `e2e/features/workspace/invite-member.feature` ›
“Invite a disposable member by email, confirm reload persistence, and revoke the pending invitation”,
pair the list assertion with a service test. Fill the last seat with an
invitation and show that another is refused. Revoke the first, check the old
link is invalid and admit the second without raising the limit.

### DIFY-TEST-12 — Isolate mutable fixtures and stop their users before teardown

**Rule.** A test MUST own the state it changes or have an isolated namespace that is reset
even on failure. Seed only the inputs the case requires. Stop and await live consumers before
resetting their stores, restoring transports or removing temporary files. Restrict whole-store
resets to a disposable instance used exclusively by the test.
Route background reads and writes by operation. A one-shot reply for the
next request can be consumed by an earlier test's refresh. Check whether
each refresh finished or was cancelled. A spy call records arrival only.
When amortising setup across
cases, share immutable inputs keyed by every setting that affects them. Construct mutable
values per case. A case changing those settings or registrations MUST use a fresh result.
For a loading-state test, start with an empty query key and check the
state seen by the consumer. A pending request can coexist with a
successful cached result. Passing a null fixture does not evict it.
Exercise configuration parsing through the real settings reader with controlled input
sources. For a consumer test, override known fields on the shared instance in a scope
that restores them even on failure. Checking field names alone does not validate values.

When initialisation is lazy, every supported access path MUST see the prepared state,
including callers that receive a path or handle and bypass the usual factory.
Register fixture providers before the first store is seeded. Run a case that depends
on a lazy import first as well as in suite order. A previous render can register
a mock too late for itself and just in time for the next case (DIFY-WEB-04).
Restore
borrowed registrations on success and failure. Resetting call counts alone does not undo
a change to what a shared dependency returns or raises.
Initialise a shared resource once on concurrent first use. A failed attempt MUST leave
no partial state that a retry could accept as ready. Teardown MUST release the original
registration in its owning scope even if the test replaced the public handle.

For a scoped override, restore the binding itself, including the absence
of a local override. Saving the resolved value can pin today's default
and hide a change to the default in the next test.

A startup test MUST establish the expected registrations independently of the list being
loaded. If imports register handlers globally, start a fresh process that has not imported
the handlers through a producer or another test. Check a missing registration as well as
a successful load.

When rebinding references in loaded modules, inspect existing namespace entries
without resolving missing attributes. A dynamic lookup can import an optional
package during unrelated fixture setup. Replace only the exact names already
bound. Skipping one library by name leaves the next lazy module exposed.
Test discovery MUST leave the process import cache usable by other suites.
Use a fresh process for an import probe that replaces a package or its
submodules. A fixture that starts after collection cannot repair references
other test modules have already bound to a substitute.

Do not install missing names in Python builtins during collection. Import
the dependency in the module that uses it. Verify discovery in isolation
and check the process namespace again after the suite returns.

Resolve per-run settings once before resetting state. Share each generated
credential only with the processes that need it. For an externally owned
dependency, require its configured credentials and leave its lifecycle alone.
Check what the child inherits after merging the parent environment. Omitting
a name from the override map does not remove an inherited value.
When a test replaces the transport, isolate process settings read at
client construction too. An inherited proxy can require an optional
adapter before the replacement handles any request.

Readiness probes and the processes under test MUST use the same
resolved service. If two settings can select it, share one precedence
rule or reject conflicting values before startup. When processes
need different addresses, verify that both reach the same instance.
To prove a listener keeps a process alive, disable unrelated watchers
and exercise the listener through a known request. A startup log can
precede readiness, and a watcher can keep an otherwise idle process alive.
Register the exit observer before stopping a child and await exit before
removing its files. Forced fixture cleanup cannot verify graceful shutdown.

When seeding through an API, use the generated client and verify the
operation's success condition before advancing the scenario. If the
contract accepts an arbitrary string for a result or revision, check the
expected result and usable revision explicitly or read back the state.

Once a fixture has resolved a resource ID, use that ID when checking its
relationships. A matching display name MUST NOT override a different ID.
If only a name is available, reject ambiguous matches before changing
state. Confirm the final destination independently of the fixture lookup.

When preparing a shared fixture through a replacement API, include the
unrelated settings that must survive. Validate every required change before
writing, then read back both changed and preserved values. Running the
same setup again should require no writes.
For tests that allocate remote resources, scope cleanup to a unique run
and verify the initial inventory before acting. Reconcile known allocations
with a fresh inventory under that identity, including resources whose
creation response was lost. If listings can lag, reserve time to confirm
stable absence. A failed scan cannot establish an empty inventory.
When starting independent prerequisites concurrently, one runner MUST own both lifetimes.
Observe failures immediately, wait for both before starting the dependent step and stop
unfinished work on either failure. Capture diagnostics before destroying their source.
Attempt remaining cleanup after an error. Report cleanup failures without masking the
original failure or letting an otherwise successful run pass.

For visual tests, set the theme before the component reads it and check the initial
render as well as the settled view. Restore the previous theme on failure. Each
capture needs a distinct path after filename normalisation. Include the case, theme
and capture index, or verify explicit names are unique within the file.
Set the mismatch tolerance against the smallest visible change that matters.
A percentage of the entire canvas can hide a missing indicator. Exercise
the comparator at the last allowed difference and the first rejected one
using the actual canvas dimensions. Keep stricter limits local to the case.

**Why.** A previous case's cached result can make the next case pass. A still-mounted consumer
can also issue requests after teardown and report the failure against an unrelated test.

**Evidence.**

- `94f7ed4a735` chore(deps): bump transformers from 5.3.0 to 5.5.0 in /api
  (#38877) changed a transitive dependency while the Redis fixture still
  called `hasattr` on every loaded module. The LTS backport #38906 skipped
  that package by prefix. On main, #39689 corrected the attribute names
  and #42379 removed a second scan. #46141 checked membership in `vars(module)`,
  avoiding lazy attribute resolution regardless of the package name.
- `b8bb387ab17` test(web): await app copy quota refetch before resetting mocks
  (#47116) separated the quota read from copy and deletion by method and path.
  The duplicate case counts the quota request. Its signal can already be
  aborted with the fake response still pending.
- `cdd87661f70` test(dev-proxy): make CLI fixture teardown deterministic (#46771)
  observed exit before signalling and closed remaining test connections.
  `3f0ae21bb60` test(dev-proxy): wait for HTTP readiness in CLI startup test
  (#46837) disabled watching and waited for the empty route table to return 404.
- `4f5208a3b3d` test(api): bring three more test modules under strict
  pyrefly (#46185) rewrote the assignment of `MethodView` through the
  builtins dictionary. All the device tests also pass without the assignment.
- `cc14bb83e0f` refactor(agent): replace Agenton with native Pydantic AI modules
  (#43833) removed import-time Graphon substitutes. Collecting the core tools
  tests first had given the runner an empty usage class. Reversing the order
  hid both failures.
- `05a25943e77` fix(e2e): align fixtures with generated contracts (#39394)
  made the draft timestamp a required integer. `acb5ee29e18` test(e2e):
  validate generated console contracts (#39400) centralised validation.
  The minimal draft helper discards a validly typed result even when
  its value differs from the success marker.
  The Agent workflow prerequisite also accepts a reference to another
  app with the same name. Both responses satisfy the generated schemas.
- `322d049c511` fix(e2e): seed workspace defaults and refresh post-merge
  filters (#44412) reads all model types before saving the requested set.
  Its contract-validated fake deletes omitted types just as the API does.
- `a1a10f17e32` fix(dify-agent): harden E2B binding lifecycle (#41623)
  checked exact binding and workspace identities, retried temporary list
  failures and reserved part of the cleanup budget for repeated empty scans.
- `ea47d7ddc96` test(dify-ui): add dark mode Storybook Vitest coverage and CI gate
  (#47546) checked theme tokens before the story ran and again afterwards.
  `c14736cb410` test(dify-ui): add Vitest visual regression infrastructure and
  baseline workflow (#47557) set the theme before render, waited for fonts and
  layout after interaction and counted repeated captures within a case.
- `e754753ea04` test(dify-ui): add core primitive visual regression matrix
  (#47559) gave status dots and progress circles a tighter limit. The
  default comparator accepted 36 changed pixels at both canvas sizes.
- `1b3e8e9943f` chore(agent-v2): sync daily changes (#38298) added
  a prerequisite for an external Agent backend. The probe prefers the
  E2E URL while API and worker setup prefer the API URL.
- `bc00ebe1a08` fix(e2e): share sandbox auth token across managed runtimes
  (#44164) distinguished a managed sandbox from an external one.
  `d41f5166fd0` fix(e2e): share agent backend API token across managed runtimes
  (#48185) supplied a separate value to the Agent service, API and worker.
- `f7e5946d81` ci: overlap core E2E startup with web build preparation (#43116) let the
  runner own both the download and backend, joining before the web server starts.
- `46ad6ef6f6` fix(e2e): harden failure lifecycle diagnostics (#38896) separated capture,
  cleanup and session close, and recorded every failed cleanup with its resource.
- `851f3628100` test(api): isolate Celery initialization app state (#44433)
  restored the current and default apps. When the current app was inherited,
  the helper saves the resolved app and restores it as a thread-local override.
- `c96e4e8036` fix(api): register dataset tasks dispatched through lazy imports in the worker
  (#47585) explicitly loaded tasks at startup. Its loader test derives expected names from
  that same list. Removing an entry also removes its assertion. A previous import can
  register a shared task even when the loader omits it.
- `13eaa436e7` test: isolate Redis state in container tests (#36740) — cleared the shared
  test cache even when database cleanup failed.
- `02f0e8cffa` test: isolate config inputs from process environment (#40847) — injected settings
  sources so tests no longer needed to clear the entire process environment.
- `be8744264f` perf(api): reuse controller OpenAPI documents in schema tests (#43120) —
  cached rendered text per blueprint, route and model setting after fixture setup. Each
  test parses a separate object.
- `f24586323b7` perf(api): avoid numbered temporary directories for test databases (#43127)
  gave each test a private directory including its journal files. In
  `api/tests/unit_tests/conftest.py`, `193fdfa6ce` test(api): cut per-test overhead and
  fixed waits in unit tests (#45388) deferred the copy until first use under a lock.
  The public fixture prepares the file before another engine can open its path.
- `1c4e93b87e` test(api): reduce integration fixture overhead (#46151) isolated writes
  to copies of the shared schema and restored the previous cache client even on flush
  failure. `e0c5c039a8` test(api): clean up scoped sessions in the default unit test app
  (#47793) retained the original registry for teardown while tests replace the session.
- `efcf73b4da1` fix(test): reset shared Redis mock method history (#43437) — restoring a
  patched child could leave it outside the parent's reset traversal. The current fixture
  clears individual histories but a directly assigned `get.side_effect` can survive.
- `24b4275d6eb` perf(api): speed up API tests by lazy IM imports and smaller contract docs
  (#45381) — a temporary registry resolves referenced models without enumerating every
  model on other surfaces. A `finally` block restores the original mapping.
- `ab67a2fabd` test(cli): isolate cache and config command fixtures (#46768) — seeded files
  directly so deletion and reset tests did not first need another command to succeed.
- `15674a9db6c` test(web): align test state boundaries (#39239) moved
  the document title test to the console query helper. Its pending case
  depends on a fresh client.
- `05e5a93165` test(web): unmount browser spec trees before test teardown (#47024) — unmounted
  the tree while its query client and fake transport were still available.

**Test case.** `api/tests/e2e_tests/containers/test_container_state_isolation.py` ›
`test_1_container_state_can_be_written`, `test_2_container_state_is_flushed_between_tests`.
`packages/dev-proxy/src/cli.spec.ts` › "should keep running after starting the proxy server".
As a negative control in a disposable build, call `server.unref()`.
The readiness check still passes with watching enabled and fails with
`--no-watch`. Restore the normal listener and verify both startup and reload.
`web/app/components/app-sidebar/app-info/__tests__/app-info-dialogs.spec.tsx` ›
"preserves shared cache invalidation after a successful %s".
Gap: hold the quota read while closing the copy dialog. Verify its abort
signal or settled result before resetting the transport. Start the next
operation and confirm it consumes only its own reply.
`web/hooks/use-document-title.spec.ts` › "preserves route metadata while system
features are pending". Repeat with a client that already has a brand name.
Check the system features query as well as the title. With a fresh key,
the query is pending and the route title stays. With cached branding the
query succeeds and the title uses the brand, even with `systemFeatures: null`.
Gap: collect `api/tests/unit_tests/controllers/openapi/test_oauth_device.py`
in a fresh process. Check for `MethodView` in builtins at session start,
after collection and after the tests return. It currently appears during
collection and remains available to unrelated modules.
Gap: exercise `_patch_redis_clients_on_loaded_modules` in
`api/tests/unit_tests/conftest.py` with a module whose `__getattr__`
raises a missing-dependency error and a second one holding `redis_client`
and `_pubsub_redis_client`. Expect no dynamic lookups, both references
rebound and no new `pubsub_redis_client` name. Repeat under a different
module name.
Gap: run `dify-agent/tests/local/dify_agent/layers/dify_core_tools/test_layer.py`
and `dify-agent/tests/local/dify_agent/runtime/test_runner.py` together in both
collection orders, each in a new interpreter. Check the same cases pass.
`e2e/tests/console-client.test.ts` ›
"validates server responses against the generated response schema".
Gap: exercise `e2e/support/api/workflows.ts` through that client. Vary
a successful response one field at a time. A string timestamp, a missing
hash, an empty hash and a failure result must each stop setup before the
next operation, even on HTTP 200.
`e2e/tests/workspace-default-model-seed.test.ts` ›
"saves chat and speech defaults together for %s and is idempotent",
"fails readiness when a successful save does not persist the requested defaults".
`api/tests/unit_tests/core/test_provider_manager.py` ›
`test_replace_default_model_records_removes_omitted_types_only_for_current_tenant`.
`dify-agent/tests/integration/dify_agent/server/test_e2b_transport_soak.py` ›
`test_idle_inventory_requires_exact_paused_identity`,
`test_reconcile_catches_sandbox_with_delayed_visibility`,
`test_reconcile_retries_first_list_failure_then_cleans_visible_sandbox`.
Gap: check that an accepted timeout can accommodate the required observation
window. With a six-second budget the final phase starts halfway through and
must confirm three seconds of empty results strictly before the deadline.
`cli/src/commands/delete/cache/index.test.ts` › “deletes the cached catalog file”.
`web/vitest.browser.setup.ts` runs cleanup before the per-test error check.
`e2e/tests/agent-backend-readiness.test.ts` ›
“keeps runtime scenarios runnable when the Go shellctl health endpoint is available”.
Gap: set `E2E_AGENT_BACKEND_URL` and `AGENT_BACKEND_BASE_URL` individually,
then set both to different services. Compare the probe with the API and
worker environments. A healthy first service cannot vouch for the second.
`dify-agent/tests/local/dify_agent/agent_stub/server/test_knowledge.py` ›
`test_real_layer_delivers_images_as_model_parts_and_cleans_up`.
Gap: run the local test with and without a SOCKS proxy in the child
environment and no optional SOCKS package. Client construction
currently fails before the stubbed shell can return its image.
`e2e/tests/managed-runtime-environment.test.ts` ›
“generates a fresh nonblank token for each self-managed lifecycle”,
`e2e/tests/run-cucumber.test.ts` › “resolves one control-plane API token and
forwards it to agent-backend, api, and celery only”.
Gap: repeat with a synthetic value in the parent and observe only its presence
in each child. The sandbox setup process and Cucumber inherit an explicit
parent value even though they do not receive the generated one.
`e2e/tests/run-cucumber.test.ts` › “stops an unfinished artifact download when backend startup
fails” and “fails closed and tears down the backend when artifact preparation fails”.
`e2e/tests/cleanup.test.ts` › “continues after failures and labels every error”.
`api/tests/unit_tests/controllers/service_api/test___init__.py` › `openapi_json` implements
the sharing boundary used by `test_agent_tts_routes_document_voice_queries_and_binary_audio`
and `test_workflow_config_contracts_describe_node_defaults_and_unpublished_pipelines`.
`api/tests/e2e_tests/contracts/test_sqlite_fixtures.py` › `test_sqlite_engine_is_a_pristine_file_copy`,
`test_sqlite_session_factory_shares_one_database_across_worker_sessions`.
`api/tests/unit_tests/controllers/common/test_schema.py` ›
`test_documents_only_the_surface_models_a_test_api_references`.
`api/tests/unit_tests/extensions/test_ext_celery.py` ›
`test_celery_init_registers_dataset_tasks_dispatched_through_lazy_imports`.
`packages/dify-ui/test-utils/__tests__/visual-test.spec.tsx` checks render and
layout themes, cleanup after a thrown interaction and names that would otherwise
collide after sanitisation. Gap: give two cases in the same file the same explicit
capture name. They currently produce the same name for the same theme. Require
distinct reference paths or reject the duplicate before writing.
Gap: the matcher spy verifies option forwarding. Run the comparator for
the status dot and progress circle cases on a controlled difference. At
the baseline sizes the stricter options accept four pixels and reject five.
Gap: in `e2e/features/agent-v2/support/fixtures/access.ts`, select one
workflow and return only a reference to its namesake. Require the lookup
to fail. Then include the right reference and reverse the response order.
The same workflow and nodes must win both times. Keep the independent
Studio URL check in the access point scenario.
Gap: run `TestCelerySslCases.restore_celery_app_state` with and without
a local app. After normal and exceptional exits, replace the process default.
Only the case with an explicit local app should retain its previous app.
Gap: collect two instances of
`api/tests/unit_tests/core/workflow/test_node_factory.py` ›
`test_latest_prefers_highest_numeric_version` in one process. Defining
the local classes registers them. After teardown the second item still
finds the first item's classes under versions 1, 2 and latest. Check
class identity as well as the chosen version.
Gap: in the pricing test in DIFY-WEB-04, the isolated case seeds the store before
registration. Loading the workspace mock first restores the manager role. Check
the role and the outgoing request in both orders.
Gap: in separate cold processes, load the complete list and a copy missing one module.
Look up the task name from the dispatch site in both registries and require the second
lookup to fail. See DIFY-DATA-12 for the production registration requirement.
Also run two cases in one process. The first changes a shared method's behaviour. Before
the second calls it, assert an empty history, then verify the default result. Also force
a schema build to fail and check registry identity and the absence of a cached document.
Gap: interrupt the first template copy after creating the destination. On retry require
the complete schema. The current check accepts an empty file. With a replacement session
installed, exit the app context normally and by exception. Both paths must remove the
original scope's entry and leave the replacement untouched.

### DIFY-TEST-13 — Preserve the selected test set when shortening a CI run

**Rule.** A change-based selector MUST include inputs read outside the import graph and
expand to the full affected suite when it cannot establish a narrower set.
For a deletion or rename, check dependants on the proposed merge with the latest
target branch. Include tests added on the target after the branch point. Collect the
affected suite on that merged tree even if the removed path no longer matches a test.
When a target branch moves a dependency or changes its factory, run the affected
tests on the combined tree after restoring discovery. A passing collection check
cannot detect assertions wired to a constructor the application no longer calls.
When adding or moving tests, name the cases expected to run and verify
their presence using the CI directory or shard selector. Explicit paths
can bypass filename filters. Comparing two discovery lists misses cases
absent from both. Check type checking and test discovery independently.
When a test file is classified as a helper, account for any test classes
it contains before moving or deleting it. Compare test definitions in
the changed files with collected case IDs, allowing for parameterisation.
Report changes to previously undiscovered tests separately from changes
to the active suite. For newly discovered cases,
verify that their inputs reach the behaviour each assertion describes.
A validation error in setup can mask a missing check on the operation.
Collect same-named modules together under the CI import mode. Collecting
each module alone can hide import collisions in the combined suite.
When retiring a job, run each of its checks on the proposed tree and
identify its remaining caller or record the lost coverage. Check for
skipped cases even when the command succeeds.
Before removing a test as redundant, compare the failures its replacement
can detect. If the old test counted calls, make the operation run twice with
the same return value. One completion metric can cover multiple calls.
When replacing examples with a schema check, try both an invalid nested
schema and a valid schema that accepts a forbidden request. Keep a small
negative example for each constraint the general check cannot infer.
When relaxing call assertions, preserve the arguments that select the
operation and its scope. Verify their effect at the receiver.
Preserve combinations of input and boundary that distinguish failures.
A valid Unicode example and an overlong ASCII example can both pass
when the limit applies only to ASCII. Check the returned value as well
as acceptance when whitespace or normalization matters.
Exercise path filters with the matcher used by the workflow. Include literal punctuation,
files moved across route groups and inputs shared by multiple callers. Shards MUST agree
on one selection and run each selected case exactly once. Discover current tests before
applying historical timings. Missing, corrupt or stale timing data MAY change balancing but
MUST NOT change membership. An empty selection must be explicit so it cannot trigger default
discovery. Partial coverage MUST NOT replace a full-suite report.
Validate the report against the format the runner actually emits.
Use the coverage library to derive line counts when only statement
locations and hits are available. Several statements can share a line.
Exercise each input in isolation, especially a file read from another
directory or a script that postprocesses generated output. Assert the
specific check that must run. Another job selected by that file cannot
establish coverage of the intended check.
When moving tests, compare the files selected for execution and for
review separately. Check the final matching rule in `.github/CODEOWNERS`
for both the new location and a similarly named directory elsewhere.
A pattern can still match every intended file but lose precedence.
When introducing a selective regeneration check, first regenerate on
the combined tree even if only the workflow changed. Check the whole
tracked output, including content outside the template. A generator can
succeed while removing a service option added on another branch.
Treat dependency patches as build inputs. Update the pinned version, patch and
resolution override together. Include the patch in the container context, affected
job selection and cache key even when no application source changes.

When dropping a runtime from a test matrix, compare the remaining jobs
with the package's declared support. Keep a check at the lowest supported
version or point to the job that covers it. Narrow the declaration with
the change if support ends.

Size the checkout for the comparison the selector actually performs.
Reading a merge commit's first parent and finding the branches' common
ancestor require different history. A missing revision MUST NOT become
an empty diff. Parallel preparation MUST join every required producer
and check its result before dependent tests start.

For a check that accepts explicit input names, distinguish an unknown
name from a valid input with no findings. Put an error in the first
file and a valid file last. Verify the reported paths and exit status
through the package command. A read-only check MUST leave missing
outputs absent as well as leave existing files unchanged.

When one command runs several test groups, a failure in any required
group MUST make the command fail. A later successful group cannot
supply the exit status for the whole run.

Restore a dependency cache only under a compatible key. If the cache is
saved again without pruning, restoring an older lockfile's store can
carry obsolete packages into every subsequent save. Install from the
current lockfile even on a hit. Within a shard set, designate at most one
writer per shared key and ensure a cold run works without that writer.

For runs that publish combined coverage, name each required input by revision, suite and
shard. Check that each expected report was produced and accepted. An upload failure
setting has no effect when the upload step is skipped.
For independently tested packages, match the reporting scopes to the
upload flags and paths. Keep a reused result for an unchanged package
distinguishable from a measurement of the current revision.
When several invocations share a report, exercise a distinct line in
each one. Check for every hit after the last invocation and again after
aggregation. A later invocation can replace a valid file at the same path.
For failure diagnostics, match the upload paths to the runner's actual
attachment and trace directories, including hidden paths. A successful
upload step may have accepted an empty match.
When combining reports, at least one input or the merge step MUST account for eligible
source files that no test imported. An executed-files-only report can add hits to that
baseline for the same revision. It cannot establish the denominator by itself.

A comparison MUST distinguish a measured zero from a missing, malformed or failed input.
Resolve each report from the consumer's working directory. Preserve the producer's exit
status through output filtering. If either measurement is unavailable, omit the delta and
say which input failed. A notification may be suppressed by count, but a claim that
diagnostics are unchanged requires comparing their identities and locations.
When the checker and the code change together, run the new checker on the
unchanged input as well. Keep the configuration and reporting threshold
fixed for this comparison. Matching before and after reports can hide
warnings that the code changes fixed.

Validate the frozen plan against discovery and the actual runner matrix. Reject unassigned
entries, unknown project names and targets outside the matrix. Treat invalid timing samples
as missing estimates. A bad assignment requires a new plan or a failed run. Nonempty shards
and the expected number of reports cannot prove that the union covered the selection.

**Why.** A lockfile or a fixture loaded from disk can alter a test without changing an import.
Recomputing the selection on each runner can omit cases while every shard reports success.

**Evidence.**

- `e4ec4e14705` test: add comprehensive unit tests for SegmentService -
  Fix: #28656 (#28568) and `e76129b5a4c` test: add comprehensive unit
  tests for HitTestingService Fix: #28667 (#28668) added 32 and 23 test
  methods. Neither filename matched pytest's directory discovery.
  Two filtering tests supplied fields the request model rejected.
  #44605 moved the latter module to helpers. #46461 corrected its
  conditions there. #44483 replaced it with discoverable tests.
- `c3aebb8403a` chore: fix use select style api in orm (#35531) removed
  four service modules with 147 test methods. None of the four matched
  the directory selector before removal. Counting deleted methods would
  overstate the loss of active coverage.
- `97b5d8092cf` ci: run the dify-agent test suite (#41327) selected
  pytest's importlib mode. With prepend mode, the configuration and user
  prompt layers each collect in isolation but collide on `test_layer.py`.
- `b531dcbeead` ci(codecov): report project coverage per flag (#45366)
  separated Web, Dify UI, API and CLI project results while retaining
  carryforward for unchanged scopes.
- `d24d0c57897` ci(web): stop running the OpenAPI SDK job (#46727)
  removed the Console comparison along with the package checks. The
  adapter tests still pass with three later CSV operations typed as
  strings by the SDK and files by the generated contract.
- `b3c6ac14305` chore: assign code owners to frontend and backend modules
  in CODEOWNERS (#28713) put `web/` after the API rules. That also caught
  `api/controllers/web/` until #29995 anchored the frontend path.
- `f584be9cf06` chore: update CODEOWNERS to specify test file patterns
  for base components (#31941) switched from test directories to
  `*.spec.tsx`. The change picked up colocated tests and dropped snapshots
  and other tests from the specialist rule.
- `f5e1fa4bd2d` fix(scripts): resolve i18n check script path and
  logic issues (#23069) accumulated keys across files. The script
  printed missing keys but still exited successfully. The generator
  created an empty translation module even in its dry run.
- `8aeef36e2d1` feat: use xdist to make make test faster (#30824)
  ran controller tests separately. The shell script returned success
  when the first group failed and the controllers passed. Strict shell
  mode in #31873 made the first failure visible.
  The failure was masked again when #36235 moved the groups to Make.
  `75f7069541f` ci: simplify test workflow execution (#39318) restored
  failure propagation for both the two-group and four-group recipes.
- `01e6a3a9d9f` chore(ci): remove Python 3.11 from CI test workflows
  (#34164) left both API and vector tests on 3.12. The API package
  still accepted 3.11 until #34419.
- `1b940e7daa7` feat: add ci job to test template for docker compose
  (#12514) regenerated on four paths. None changed in that PR. Running
  the generator at the merge removed the Elasticsearch Japanese profile.
  The reverse sync in #12509 restored a clean regeneration.
- `fb6843815c4` chore: separate style checks into multiple jobs triggering
  on file changes (#4876) put a check of both environment templates behind
  the API path filter. Changing the web template alone still misses it.
- `27f0ae84167` build: support Poetry for depencencies tool in api's Dockerfile
  (#5105) changed the filter to `**Dockerfile`. `81abb7322db` ci: parallelize
  change detection and gate style jobs (#41678) carried that pattern into
  the shared selector. Its matcher accepts a root Dockerfile but misses
  the nested files used by the image builds.
- `a7ea6e12062` ci: reduce autofix workflow overhead (#46123) avoided
  exporting the same schemas twice. The contract filter selects the
  generator configuration but omits scripts that transform its output.
- `9889aa10bd5` chore: speed up git checkout by removing fetch-depth 0 to
  avoid pulling all tags and branches (#18103) dropped full history at
  eight checkout sites. The later affected-test selection in #46703
  explicitly fetches the parent it compares.
- `3a88bc70a30` chore(ci): speed up E2E preparation and API coverage reporting
  (#42549) waited for both installers and checked both exit codes.
  `4a92fb6fd14` ci: use native background steps for E2E dependency installs
  (#43631) kept the wait before tests and installed the browser only after
  its package was available.
- `ab666bc448f` ci: avoid redundant E2E dependency cache saves (#42695)
  disabled dependency uploads on the build that browser jobs waited for.
  `76e72ed0986` ci(web): cache only the current lockfile's pnpm store in
  setup-web (#46729) dropped the fallback that accumulated older packages.
  The build cache has a different policy and the build still runs on a hit.
- `003e0f96149` test: move message cleanup coverage to unit tests (#38932)
  removed five container cases. Existing unit tests covered the factory
  boundaries, returned statistics and completion metrics but omitted the
  single-call assertion on the cleanup itself.
- `8b9f3016e67` test: remove duplicate integration-only coverage (#40711)
  removed direct calls to the description validator. The retained cases
  accepted 400 Chinese characters and rejected 401 spaces. They also
  passed when overlong Unicode input bypassed validation or accepted
  whitespace-only descriptions came back empty.
- `33242697ce2` test: migrate document_service_status SQL tests to
  testcontainers (#32536) split 24 methods across two files. Neither
  filename matched pytest discovery. `99cc98320aa` test: migrate dataset
  collection binding SQL tests to testcontainers (#32539) retained ten
  methods with the same problem. `5e3edb5f344` test(e2e): annotate three
  container service modules for strict pyrefly (#45333) changed type
  checking without changing discovery.
- `d61ea5a2de` test: add comprehensive unit tests for UrlSigner (#22030) landed while
  `d2933c2bfe` fix: drop dead code phase2 unused class (#22042) was pending. The latter
  deleted the module, breaking test collection. `e4ae1e2b94` fix (ci) : remove
  test_url_signer (#22525) removed the obsolete tests.
- `a9336b74fd0` test: Unit test case for services.dataset_services.py (#33212)
  passed 248 cases on the proposed branch. Three modules failed to import at merge.
  `e08c06cbc3b` fix: import path (#34124) also redirected test setup and assertions
  to the tenant factory. Applying only the helper import fix left 26 failures.
- `3cd57bfb60c` ci: add detailed test coverage report for web (#29803)
  read an optional line map from Jest's JSON output. Without it the
  total showed zero lines and the file list used statement counts.
  `c12f0d16bb2` chore(web): enhance frontend tests (#29869) derived
  line hits from statement locations and enabled the summary reporter.
- `1b4356b66a5` fix(ci): bad pyinfra type coverage report comments (#36482) supplied
  workspace paths after the renderer changed directories. A missing base report was
  silently rendered as zero coverage.
- `a992b426991` test(api): replace change-detector assertions with behavior
  contracts (#45298) checked nested schemas and operations across exports
  but dropped the minimum tag count on binding requests.
  `ad860bffc11` test(api): bring the OpenAPI export helper tests under strict
  pyrefly (#46394) restored the count and literal descriptions while dropping
  the general checks. After #47362 the general checks are back. The binding
  example is still absent.
- `42935845986` ci: bump type checker (#44015) upgraded Pyrefly and
  removed redundant exception handlers and checks for empty literal
  values. Only the new checker on the old input reported both warnings
  in a reduced example.
- `4f4ac27de24` chore(api): surface pyrefly output on type-check failures (#37934)
  passed the exit status to the local filter so an unrecognised failure stayed visible.
  `f0e6f11c1c8` fix: silent diff when number count are the same (#34097) used line
  counts to decide whether to post a comment. Two different errors can tie.
- `39471347e9a` fix(dify-ui): stabilize breadcrumb story and retain failure
  artifacts (#43746) collected the default attachments directory alongside
  the configured browser traces. The unit job retained both after Storybook
  was removed.
- `8325f98cc1d` fix(web): repair Storybook aliases and remove tsconfck (#46144)
  included patches in Docker inputs, workflow filters and the E2E source hash.
  `45ef2d808f4` fix(web): upgrade Storybook with Vite 8 path resolution (#47451)
  advanced the patch and dependency exclusion with the plugin. The plugin is gone,
  but the same input paths now carry the oRPC patch.
- `7f018fce7b` ci: shard API unit test files before collection (#42586) — deduplicated roots,
  sorted the files before partitioning and rejected an empty shard.
- `bf189daea9` ci(api): balance unit shards with shared test timings (#42593) — froze a
  plan from current files, assigned unknown files even without timings and partitioned
  oversized files by stable case identity.
- `5feddcb96a3` fix(ci): refresh E2E runtime path filters (#42079) escaped literal
  parentheses in route directories and included proxy and sandbox configuration. The
  main suite already matched the Python lockfile through its broader API pattern.
- `785a462dab` ci(web): run only affected Vitest tests on pull requests (#46703) — supplied
  the base-branch parent of the merge commit, added rerun triggers for inputs outside the
  import graph and restricted coverage uploads to full runs.
- `6fa22b6730` ci(web): size PR web test shards from selected tests (#46723) — selected files
  once and passed the lists to the runners.
- `b642f5c3e5c` chore(ci): split API unit and integration coverage reporting
  (#34211) appended controller coverage to the preceding unit run.
  Without append, the controller report still existed but lost the
  first run's hits.
- `bc28db3d05` ci: upload coverage directly and fail on upload errors (#43826)
  replaced local combination and file counts with named per-job uploads. The jobs
  specify the report file and fail on upload errors. The former count check and the
  new upload check detect different failures.
- `a5a937a01d1` test(web): include untested sources in coverage (#44254) included authored
  modules even at zero hits. `3ebf49bc0d9` perf(web): reduce browser test overhead (#46149)
  omitted those entries only from the supplementary browser report. See `web/vite.config.ts`
  and the scope of `DIFY_TEST_COVERAGE_ONLY_EXECUTED` in `.github/workflows/web-tests.yml`.

**Test case.** `api/tests/unit_tests/dev/test_pytest_sharding.py` ›
`test_cli_freezes_current_files_and_every_shard_consumes_the_same_plan`,
`test_logical_shards_cover_existing_and_new_cases_exactly_once`,
`test_missing_or_corrupt_history_keeps_all_files`,
`test_empty_shard_fails_instead_of_running_default_discovery`.
`api/tests/unit_tests/services/knowledge/test_hit_testing_retrieval.py` ›
`test_real_metadata_filter_preserves_retrieval_and_query_history_behavior`.
Check directory discovery, then run both matched and unmatched cases.
An empty response alone cannot distinguish a skipped retrieval from
a real search with no results. Check the call and the query history.
Gap: compare separate and joint collection of the two layer tests
under `dify-agent/tests/local/dify_agent/layers/`. Repeat with the
suite's normal directory command.
Gap: run `check:console` in `packages/openapi-content-mapper` alongside
the adapter tests. Pass the same CSV through the SDK with and without
the server's attachment header. Check the inferred type against the
result in both cases before accepting a new comparison baseline.
Gap: compare directory discovery with explicit collection of
`api/tests/e2e_tests/containers/services/dataset_collection_binding.py`.
The file contributes zero cases by directory and ten by name. After
restoring discovery, test a lookup of a dataset binding as an annotation.
That valid type reaches SQL and returns no row. The current `wrong_type`
fixture fails at parameter binding before the query can run.
Gap: run the `Makefile` test target with a substitute runner. Fail just
the first group, then just the last. Both invocations must fail. On
success check that both groups ran with complementary selections.
Gap: compare `web/vite.config.ts` and `packages/dify-ui/vite.config.ts`
with the failure steps in `.github/workflows/web-tests.yml`. In a controlled
failure, retrieve the attachment named in each job's log from its archive.
Gap: change only a patch in `pnpm-workspace.yaml`'s patched dependencies and
verify that `.github/workflows/main-ci.yml` selects the affected jobs and the
source hash in `.github/workflows/web-e2e.yml` changes. Check that the dependency
layer in `web/Dockerfile` sees the same patch.
Gap: put two statements on one line and one on another. Execute only
the first statement. Check that both the file row and the aggregate
report one of two lines covered and one of three statements covered.
Gap: change only an input read from disk and assert the web plan reruns the affected suite
without publishing a partial coverage report. On a full run, include an unimported
executable module and a browser-only hit. Check that the merged report shows both files,
the first with zero hits, and counts each eligible line once. Omit one required shard
report, substitute another shard twice and simulate an upload failure in separate runs.
Run one unique case in each of the API unit, controller and integration
groups. Check that all three contribute executed lines to the combined report.
None may publish a complete status. An intentionally excluded suite needs no report.
Also compare case IDs from an unsharded run with the combined shard reports, counting
duplicates. Assign one file to a nonexistent third runner while both real shards have work.
The plan must fail before either starts. Feed the web planner an unexpected project label
and check that it cannot silently turn a listed test into an empty selection.
`api/tests/unit_tests/dev/test_generate_swagger_specs.py` ›
`test_generate_specs_produce_valid_openapi_contracts` and
`test_generated_request_contracts_accept_and_reject_payloads`.
Gap: remove only `minItems` from the exported `TagBindingPayload.tag_ids`.
With a target ID, compare one tag and an empty list against the request
model. Only the weakened export accepts both. The compatibility test in
`api/tests/unit_tests/controllers/service_api/test___init__.py` ›
`test_service_openapi_documents_auth_and_compatibility_payloads` checks
unbinding.
`api/tests/unit_tests/enterprise/telemetry/test_metric_handler.py` ›
`test_handle_skips_duplicate_event` supplies the two cache replies.
Gap: use a stateful cache and deliver the same event ID for tenants A, A
and B. Expect one emission per tenant. In
`api/tests/unit_tests/tasks/test_mail_inner_task.py` ›
`test_mail_task_logs_success`, switch only the registration template to
password reset. The test should fail even when delivery succeeds.
`api/tests/unit_tests/libs/test_pyrefly_diagnostics.py` ›
`test_render_diagnostics_falls_back_to_raw_output_for_nonzero_exit_without_matches`.
Gap: run Pyrefly 1.3.2 and 1.4.0 at warning severity on a handler for
`(ValueError, UnicodeError, RecursionError)` and a falsy check on the two
nonempty indexing literals. Keep an unrelated return type error. Remove
the redundant exception and the falsy branch, then repeat. Only the old
input with 1.4.0 should show the two extra warnings.
Gap: compare a base component's source, TypeScript test, TSX test and
browser TSX test. Check the effective review rule for each. Moving a
test under `__tests__` alone does not select the TSX rule, and a later
browser rule can override it. Check the CI selection independently.
`api/tests/unit_tests/libs/test_pyrefly_type_coverage.py` ›
`test_format_comparison_markdown_shows_positive_delta`.
`docker/tests/test_compose_environment.py` ›
`test_generated_compose_matches_template` compares a suffix.
Gap: prepend an extra top-level extension to the tracked Compose file,
then append a line in a separate run. Full regeneration should detect
both changes. The suffix check alone detects only the second.
`api/tests/unit_tests/services/retention/conversation/test_messages_clean_service.py` ›
`test_run_records_completion_metrics_on_success`.
Gap: insert a second cleanup call in a test copy of `run` with the same
stubbed statistics. The test still passes. Assert the call count separately
from the number of completion events.
`api/tests/unit_tests/libs/test_validators.py` ›
`TestDescriptionValidationUnit.test_special_characters`,
`TestDescriptionValidationUnit.test_whitespace_handling`.
Gap: reject 402 Chinese characters and return 400 spaces unchanged.
Verify that each case fails when only its own check is broken.
Gap: create a topic branch deleting a module and add an importing test on the target
branch. The combined tree must fail collection until the test is migrated or retired.
Gap: repeat with a compatible import and a changed construction path. Collection
must succeed and the old collaborator assertions must fail during execution.
Gap: run the actual comparison from the consumer directory with 72% and 74% reports.
Expect two percentage points. Repeat with an absent or invalid baseline and with a valid
zero. Swap one diagnostic for another without changing line count, then simulate a tool
failure that prints no recognised diagnostic.

Gap: pass `api/Dockerfile` and `web/Dockerfile` separately through the
`.github/workflows/main-ci.yml` filter and require SuperLinter for each.
Change only `web/.env.example` and verify the dotenv step runs and rejects
a duplicate key. In `.github/workflows/autofix.yml`, change only
`packages/contracts/scripts/add-orpc-error-maps.ts`. Verify that the
client is regenerated from one fresh export and includes the change.

Gap: in a two-parent fixture compare the selected files with a full clone.
Repeat without the first parent and with both parents but no common ancestor.
In `.github/workflows/web-e2e.yml` and `.github/workflows/accessibility-e2e.yml`,
fail the API install, web install and browser install separately. No affected
test may start. Exercise `.github/actions/setup-web/action.yml` on a miss,
a hit, a changed lockfile and a run without the saving shard. Compare installed
versions and count uploads separately from restores.

Gap: read the Python requirement from `api/pyproject.toml` and resolve
the API and vector test matrices. Widen the requirement by one minor
version in a fixture without changing either workflow. The check must
identify the newly admitted minimum without a matching job.

Gap: run `web/scripts/check-i18n.js` with two known files and a
missing key in the first. Expect a failing status and the exact key.
Then supply only a nonexistent source file using `--file`. The current
command reports that all files are in sync.

### DIFY-TEST-14 — Verify the origin of backports, build artefacts and deployed revisions

**Rule.** A maintenance branch that requires backports MUST verify the original commit of
every non-merge change against the trusted main history, including changes brought in on side
branches. A deployment triggered by another workflow MUST verify the repository, event,
branch, revision and latest applicable result. Recheck a moving branch after waiting and skip
a superseded deployment.

Even when the patch applies unchanged, type-check and run the regression
test on the target branch. Verify that its helpers exist there and that
its fixtures supply the state the test relies on.

When adapting a backport, run the same failure cases against the target
branch's entry point. Include optional inputs that change the surrounding
control flow. Compare the durable result, error and retry decision. Record
intentional differences even when the success case is identical.

When the target uses a different generator, compare the public operations
through each branch's generated client. Resolve the method and path, then
compare accepted inputs, response status and error mappings. A numbered
export can move to a different operation when a route is added.

Compare regression coverage in both directions. When a maintenance branch
adds a case for shared behaviour, verify that the main suite catches the
same failure. A reset and a switch between two existing records exercise
different paths even when both replace the same control.

For a CI dependency update, trace each job through reusable workflows and
local composite actions. Compare the actual `uses` references for steps
expected to run the same revision. Check version comments separately.
A comment edit leaves the executed revision unchanged.

Publishing an immutable revision and moving a shared release alias require separate
decisions. A release workflow MUST check both which builds may advance the alias and
which revision each published name resolves to. Test an eligible release as well as
branches, prereleases and unrelated tags.

Before staging a package, distinguish a confirmed missing version from
a failed registry query. Check the returned package and version. An
unavailable or ambiguous answer MUST stop staging. Choose the release
channel from the prerelease field, excluding build metadata.

Make publication depend on the successful build of the exact artefact it uses.
In a parallel build, listing build and push as prerequisites of the same target
does not order them. Test with a previous build still available under the same name.

Check the complete release tree for path collisions under the target
filesystem's case and Unicode rules. Include generated files alongside
unchanged tracked files. Read names from the Git tree or archive before
extraction. A checkout can already have collapsed two paths, even when
both point to the same blob.

For a published library, run a minimal consumer against the packed
archive outside the workspace. Check both runtime imports and type
resolution through the public package name. A successful self-import
can use build outputs that the package omits.

When pruning a deployment bundle, measure the final output and
check retained imports from their actual locations. Include nested
dependencies and dangling links. A filename scan that skips dependency
directories cannot verify removal. When retiring a build script,
update every caller in the same change, including container builds.

Carry the immutable build ID from creation through tagging. Verify the
returned ID against that build even if all requested tags are present.
Serialising publishers cannot prove that a mutable default still points
to the build created by this run.
For a multi-platform release, check the platform set behind the published
tag. A single-platform image may pass every test on the publishing runner.
Compare the release matrix with the images built for review. Check both
the paths that start validation and the Dockerfile and context selected
by the job. A smaller platform set for forks should still build each
affected image without publishing it.

Verify each consumer of a release, including optional Compose profiles.
Resolve shared defaults before comparing the service-to-image mapping with
the intended release. Keep explicit overrides and independently versioned
dependencies separate. Matching templates and generated files can both
carry the same stale default. Reusing a version string after a revert
does not establish that the build inputs are the same.

A release dry run MUST prevent every external mutation, including deletion of
stale assets. Exercise build and checksum steps without changing the published
release. Validate release inputs before clearing existing build output.

When jobs overlap or rerun, a consumer MUST take the artefact from the intended producer.
Pass the run identity or an exclusive output directory to the producer.
A shared directory's newest file may belong to a concurrent run.
A rebuild invalidates a prior attempt's output. A consumer-only rerun may reuse the upload
of the successful producer it depends on. Keep that selection fixed while waiting for the
archive to become readable. A failed rebuild MUST NOT fall back to an older success.
Use only complete listings from successful reads. Discard partial output on failure and
bound retries to recognised transient errors. If a fallback yields multiple plausible
uploads, require independent evidence of the intended producer or stop. Reordering the
same results MUST NOT select a different build.

A consumer that can recompute an incremental result MUST read the same revisions and
scope as the producer. Pin the checkout before reading working files. A path absent from
a verified base can be new. An unreadable revision or malformed base MUST stop the
comparison or trigger an explicit full rebuild.

Keep comparison and regeneration of checked-in baselines separate. A refresh
requires an explicit request for that run. Later pushes MUST compare with the
committed result even when the original request label remains on the pull request.

**Why.** A merge can conceal an unreviewed side commit. The last successful build for a branch
can also belong to an older revision or a superseded attempt.
Two plausible timestamps can each identify a different upload.

**Evidence.**

- `d20173e493f` ci(dify-ui): publish releases from GitHub Actions with
  npm trusted publishing (#47822) restricted staging to the main branch
  of the upstream repository. Every nonzero lookup exit still selects
  staging, including a permission error or timeout.
- [#45019](https://github.com/langgenius/dify/pull/45019) ended with
  `2892d3e9c84` feat(api): expose logical document deletion through Service
  API (#44970). The target inlined seven errors. Main also updated a
  separate error table and shifted the entries for two later operations.
- `2b2263a3493` Feat/parent child retrieval (#12086) added both
  `Light/ChatFlow.png` and `Light/Chatflow.png` alongside an existing
  `light/Chatflow.png` in the screenshot directory. After the revert
  in #12095, `49feff082fd` feat: parent child retrieval (#12106)
  restored the feature without the extra screenshots.
- The maintenance change [#45703](https://github.com/langgenius/dify/pull/45703)
  ended with `406cf0d15f4` fix(web): honor upload limits for default files
  (#45700). An earlier commit in the same change tested switching between
  saved chats with different attachments. The main reset test starts from
  an unsaved chat.
- `04d93162b9c` fix(api): clean up files and runs when deleting a knowledge
  base (#48196) retries a document read failure with or without a pipeline.
  In the 1.13 backport [#48241](https://github.com/langgenius/dify/pull/48241),
  the exception handler requests a retry only when the pipeline ID is set.
- `bcf42362e30` feat: Optimize Docker build process by adding
  script to remove unnecessary files (#24450) removed selected
  worker paths. Its check skipped nested dependency trees.
  `904289bb1d3` chore: remove optimize standalone script (#33256)
  removed the package command while the Dockerfile still invoked it.
  `0fad13370c9` chore: update script for build docker (#33261)
  switched that caller to `pnpm build`.
- `11f6a350f17` fix(tooling): align Vite+ configuration and upgrade
  toolchain (#43019) matched the Node SDK build extensions to the
  declared entry points. CI imports the local package and checks the
  declaration on disk. Neither check reads the packed declaration.
- `b4be4d90a50` fix: stress test setup process and report structure workflow
  for Dify 1.15.0+ (#38194) separated the report directories. The collector
  still moves the newest metrics file from a shared directory.
- `1dae55b05b0` ci(dify-ui): update visual baselines through autofix.ci (#47708)
  scoped regeneration to the label application event so the resulting commit
  would trigger comparison without another refresh.
- `1d3498f6595` fix(web): filter model selector by model name (#35624)
  used a local `renderPopup` helper. The same patch on the maintenance
  branch left five unresolved calls. Its existing mock already supplied
  the feature settings, so the follow-up used the local render function.
- `3bc4ac44e5b` fix(ci): correct difyctl release and e2e workflow gates (#41355)
  guarded both asset upload and pruning. A build test kept an existing file in
  the output directory and checked that invalid version input left it intact.
- `5873acc4335` ci: build and push dify-agent-backend image (#37606) added
  the server image to both release platforms, the manifest and the fork
  validation job in the push workflow. The pull request workflow still
  omits it from both build matrices.
- `a33b774314a` fix: latest image tag not push in GitHub action (#3213) — an impossible
  branch-and-tag condition prevented any update. `4ec977eabaf` fix(workflow): update
  tagging logic in GitHub Actions (#8882) excluded hyphenated tags from the explicit
  `latest` condition while retaining the revision tag.
- `f8763c9580b` ci: tag public E2B builds with the Git release and commit
  (#47544) checked tag membership while the two publishing jobs
  shared a concurrency group. The tagging request targets the default build. A reply
  containing the requested tags and an unrelated build ID passes.
- `e15d18aa1c0` version to 0.6.2-fix1 (#3380) appended the suffix twice
  for the API and once for its worker. `50abea97062` chore(release):
  prepare version 1.18.0 (#44546) updated a single default shared by
  five knowledge workers. `2f409bc90a3` chore: Prepare for 1.21.0
  (#48078) moved the external Agent worker from 1.19.0 while the
  other API services moved from 1.20.0.
- `3a4920c5956` chore: bump plugin daemon image (#40134) selected a
  Linux AMD64 tag in all three Compose files. `ae8cb996c70` chore: use
  multi-arch plugin daemon image tag (#40139) restored the shared tag
  without changing the version.
- `75d7fc0526` ci: add hotfix cherry-pick provenance check (#36340) — checked source trailers
  and reachability from main. `2534c945c1` fix(ci): skip merge commits in hotfix cherry-pick
  provenance checker (#39238) — excluded merge commits while traversing both parents.
- `.github/workflows/hotfix-cherry-pick.yml` loads the checker from main for `hotfix/**` and
  `lts/**`. The checker comes from outside the proposed changes.
- `93c8b0fe18` ci: prepare core E2E browsers alongside web builds (#42706) — distinguished
  a rebuilding producer from a rerun of consumers that retained an earlier upload.
  `72ce5cf780` fix(ci): reuse listed E2E web build artifact metadata (#47149) passed the
  selected name through to download, removing a second lookup that could temporarily fail.
- `0980044900` ci(e2e): don't let skewed step timestamps fail the web build wait (#45270)
  accepted either the job or step window after the two clocks disagreed. The first match
  still depends on list order if the two windows contain different uploads.
- `fce5d30829` fix(ci): retry incomplete E2E build metadata responses (#47209) retried a
  truncated listing once. `45e3e5927f` fix(ci): retry transient E2E build metadata errors
  (#47600) added a delayed retry for selected server errors. A forbidden read still fails
  immediately.
- `2962a7ea93d` chore(deps): bump the github-actions-dependencies group with 6
  updates (#39603) set 40 checkout steps to the same commit. Six comments still
  said v4. `6cc79e49307` chore(deps): bump the github-actions-dependencies group
  with 2 updates (#46470) changed the direct `pnpm/setup` reference in CLI
  provisioning. The five suite jobs kept a different commit via `setup-web`.
- `208604a3a8` fix(ci): repair i18n bridge and translation workflow (#34738) shared
  the change generator between the producer and the fallback. It reads the new values
  from disk. `a1622aea28` fix(i18n): pin sync source and link originating PR (#42896)
  checked out the triggering commit so a delayed job uses the intended content.
- `15a6d949532` Refactor: Streamline the build-push and deploy-dev workflow (#2852)
  moved deployment behind the completed image matrix. The local Makefile lists
  build and push side by side. With parallel make, a push can start before a
  build that subsequently fails.
- `d94314627f2` ci: wait for KnowledgeFS before deployment (#39677) filtered
  by branch and commit but accepted the first returned run. Reversing two
  attempts with different outcomes could change the decision.
- `fd2db63184` feat: KnowledgeFS and New Knowledge (#44165) — the deployment gate checks the
  triggering push, waits for CI on the same revision and rechecks the branch tip.

**Test case.** `.github/scripts/tests/test_check_hotfix_cherry_picks.py` ›
`test_merge_does_not_hide_invalid_side_branch_commit`, `test_source_not_reachable_from_main`.
`web/app/components/base/chat/__tests__/file-input-defaults.spec.tsx` ›
"restores visible defaults and submitted inputs after Start, Edit and Reset".
Gap: run the lookup in `.github/workflows/dify-ui-release.yml` with
a recording registry client. Only confirmed absence should reach
staging. Include a successful empty reply, a denied read and a timeout.
Compare `1.2.3-beta.0` and `1.2.3+linux-arm64`. The current shell
chooses the prerelease tag for both.
Gap: expand `.github/workflows/cli-e2e.yml` through
`.github/actions/setup-web/action.yml`. Change only the direct setup commit,
then change only its comment. The revision comparison must detect the first
change alone. Report which jobs still use the previous commit.
Gap: import `logicalDocuments.byDocumentId.delete` from each generated
Service API contract. Check revision zero for both logical documents
and assets and compare all seven error statuses, including conflict
and operation unavailable. Also inspect the two neighbouring routes.
Gap: add a file differing only in case from an unchanged file of the
same content. Repeat with composed and decomposed Unicode. Check the
tree with `git ls-tree -rz` before packaging for a target that treats
those names as equivalent.
Gap: keep the form mounted while switching between two saved chats.
Removing the conversation key still passes the reset test. Check that
both single-file and list inputs display only the destination's files.
Gap: on the target branch, type-check the changed model selector
spec and run its provider search with a restricted scope. Check that the
matching provider cannot bring an out-of-scope model back into the list.
`.github/scripts/knowledge-deploy-gates.test.cjs` › “latest failed attempt cannot be hidden by
an earlier successful run”, “branch advancing during CI wait prevents deployment”.
`.github/actions/wait-e2e-web-build/wait.test.cjs` › “full reruns ignore the old artifact until
the rebuilding producer publishes this attempt”, “finds the upload when GitHub skews the
upload step timestamps off the artifact clock”.
`.github/actions/wait-e2e-web-build/download.test.cjs` › “downloads the producer-selected
artifact on consumer-only reruns without a second metadata lookup”, “stops after a second
incomplete jobs response”, “gives up after a second artifact-list HTTP 502”, “fails
immediately when the jobs request is forbidden”.
`api/tests/unit_tests/tasks/test_clean_dataset_task.py` ›
`test_dataset_cleanup_retry_remembers_completed_index_cleanup`.
Gap: resolve the build command in `web/Dockerfile` against the
scripts in `web/package.json`. Remove its script in a test copy and
require a failure. On a pruned fixture, retain a second dependency
link to a removed package and check that the broken link is reported.
Gap: build and pack `sdks/nodejs-client` in isolation. Remove only
`dist/index.d.ts` from the package file list and repack. The checks in
`.github/workflows/tool-test-sdks.yaml` still succeed, and the packed
JavaScript loads, but a strict TypeScript consumer loses the declaration.
Gap: run `make -j8 build-push-all` in isolation with a local recorder replacing
Docker. Hold each build open and verify that no push starts before its build
succeeds. Fail the API build under `make -j2 build-push-api` and check that
the previous image was never offered for publication.
Gap: stage two overlapping runs for `scripts/stress-test/run_locust_stress_test.sh`.
Give each report distinct contents and reverse the order of collection.
The earlier collector currently takes the other run's newer report.
Gap: inject a document read failure after any pipeline step, once with
a pipeline ID and once without it. Check redelivery and retained source
references on the maintenance branch as well as on main.
Gap: exercise `.github/workflows/autofix.yml` with an unrelated label, the update
label and a subsequent synchronisation with that label still present. Only the
second event should request a refresh. Check the resulting revision in
`.github/workflows/web-tests.yml` without updating its references.
Gap: put one upload in each of two disjoint time windows. Reverse the listing and require
the same verified upload both times, or reject both ambiguous listings.
Gap: run `.github/workflows/cli-release.yml` against a fake release containing
a stale asset. Check that a dry run produces checksums without an upload or a
deletion. Repeat with publishing enabled and assert both calls.
Gap: exercise the metadata step in `.github/workflows/build-push.yml` with a branch,
a stable version, a prerelease and a non-version tag. Assert the complete tag set for
each and check that every alias points to the manifest built for that revision.
Gap: run `dify-agent-runtime/docker/tag-e2b-template.sh` against a local
transport with the requested tags and a missing, empty, different or matching
build ID. The current check accepts both empty and different IDs. Also omit
each requested tag in turn. Only a complete match should pass.
`docker/tests/test_compose_environment.py` ›
`test_external_agent_worker_preserves_common_env_file_and_root_overrides`.
Gap: enable all profiles and change only the external Agent worker's
tag in both Compose files. The environment test still passes. Change
`KNOWLEDGE_FS_WORKER_IMAGE` separately and verify exactly which workers
use the override and which keep the release default.
Gap: compare `.github/workflows/build-push.yml` with
`.github/workflows/docker-build.yml`. Change only `dify-agent/Dockerfile`,
then only `dify-agent/uv.lock`. Neither currently selects the PR image build.
A server source edit selects it but builds other images.
Gap: in the Compose image check, supply a manifest containing only AMD64
and another containing both AMD64 and ARM64 under the same version.
Verify each supported target independently of the test runner architecture.
Gap: advance the default branch before dispatch consumption. Compare the embedded and
regenerated output of `.github/scripts/generate-i18n-changes.mjs` for the original
revision pair, including a file deletion. Distinguish a new path from a missing commit
and invalid JSON. The generator currently treats all three as an empty base.
