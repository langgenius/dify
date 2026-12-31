# Frontend testing

Use these rules for browser, DOM and client-contract specifics when deciding what a frontend
test proves. General regression design, guard proofs, time control and fixture isolation
belong in [Testing and continuous integration](../testing-and-ci.md) (`DIFY-TEST-02`,
`DIFY-TEST-03`, `DIFY-TEST-05`, `DIFY-TEST-12`). See the
[Web test policy](../../../web/docs/test.md) and
[Dify UI testing guide](../../../packages/dify-ui-docs/content/contributing/testing/index.mdx)
for project selection, fixtures, accessibility checks and visual baselines.

## Rules

<a name="dify-fe-test-01"></a>

### DIFY-FE-TEST-01 — Match the test runtime to the browser contract and keep UI owners real

**Rule.** Extending [DIFY-TEST-03](../testing-and-ci.md#dify-test-03), choose the smallest
runtime that proves the claimed frontend outcome: keep pure logic, non-DOM stores and pure
route parsing or matching in unit tests, and use a real browser when real DOM rendering,
layout, focus, native input or browser history determines the result (see the
[Web test policy](../../../web/docs/test.md#choose-the-right-boundary) for project
selection). Keep interactive UI primitives and routing real rather than replacing them with
prop-recording stubs, and include the destination when verifying arrival.

**Why.** Calling a handler directly or mocking a dialog or router bypasses focus, portals,
URL encoding and destination loading, letting broken integrations pass.

**Evidence.** [45141fce393] exercised import retries through the real source row and its
menu in a browser. [62b964dee3a] replaced router mocks with tests using real routing hooks
and links.

**Check.** Give a failed import both a retry action and a normal sync action. Activate
Retry through the rendered row and real menu in a browser, verify which operation ran and
observe the row's updated status. For a link, render with a real router and verify the
destination loads the target record.

<a name="dify-fe-test-02"></a>

### DIFY-FE-TEST-02 — Identify the control through its accessible name and context

**Rule.** An interaction test MUST target the intended control through the semantics a user
can perceive. Where roles or labels repeat, distinguish the containing region or dialog.
Establish that the target was present before claiming it disappeared.

**Why.** A notification and a form can both expose a dialog role. A broad query can wait
for the notification to expire, while a misspelled name can make a close assertion pass
before the form has opened.

**Evidence.** [33b1b97c9b6] checked named error notifications during permission changes.
[cbacad7eef6] scoped a publication error to the notifications region and checked the
validation checklist separately.

**Check.** Open a named dialog while a notification with the same role is visible. Locate
the dialog's Close button, activate it and verify that only the intended dialog disappears.
A wrong dialog name should fail the opening assertion.

<a name="dify-fe-test-03"></a>

### DIFY-FE-TEST-03 — Observe the result of native browser input directly

**Rule.** When the browser determines the outcome—such as keyboard focus, hit testing,
media seeking, fullscreen or file input—the test MUST exercise the native interaction in a
browser and observe its effect directly. Wait for each prerequisite before sending an input
that depends on it.

**Why.** A visible menu can still leave focus on its trigger, so a subsequent key activates
the wrong control. A media control can display a requested position before seeking finishes.

**Evidence.** [e4fe2e35d37] waited for the first menu item to receive keyboard focus.
[3ac1c9457c3] waited for seeking to finish before checking the video's actual position.
[44c1f344f4e] recorded a missing exit control in native fullscreen as a known failure.

**Check.** Open a menu by keyboard. Verify the initial focus, move to a second item and
verify focus again before pressing Enter. Check the resulting action. If the menu opens
without moving focus, the first focus assertion should fail.

<a name="dify-fe-test-04"></a>

### DIFY-FE-TEST-04 — Exercise the production API path and validate boundary payloads

**Rule.** Extending [DIFY-TEST-02](../testing-and-ci.md#dify-test-02), an isolated test of
an API-backed view MUST run through the real production request path (the generated client
where one exists, or the production transport layer otherwise) rather than mocking internal
service modules. Where a runtime API contract exists, validate requests and responses
automatically at the fake boundary and fail on unhandled requests; for endpoints without a
runtime contract, explicitly assert behaviour-affecting request and response fields while
keeping deliberate refusals distinct from broken fixtures. End-to-end suites verify full
journeys against a real backend.

**Why.** Mocking a service module bypasses client encoding, cache policies and error
handling. An invalid fixture can produce the same generic error UI as a deliberate refusal.

**Evidence.** [854931071ff] checked request and response shapes at the service boundary,
failed tests on unhandled requests and distinguished malformed bodies from deliberate errors.

**Check.** Submit a valid boolean setting and verify the transmitted payload and updated
view. Return a deliberate refusal and check recovery. In a separate probe, send the boolean
as a string or return an invalid response. The contract check must fail even if the view
shows the expected error.

<a name="dify-fe-test-05"></a>

### DIFY-FE-TEST-05 — Pin the browser environment and fail on unexpected console errors

**Rule.** Extending [DIFY-TEST-05](../testing-and-ci.md#dify-test-05), browser tests MUST
run with a fixed locale, time zone and reduced-motion preference independent of the host
machine, opting in explicitly only when motion or time-zone behaviour is the contract. Fail
the test on unexpected `console.error` output or uncaught page errors rather than ignoring
them.

**Why.** Host locale and time zone cause local runs and CI to diverge. Unchecked React
warnings or unexpected network errors logged to `console.error` hide real runtime defects
behind passing DOM assertions.

**Evidence.** [317279e2c8c] pinned the browser test environment to UTC, `en-US` and reduced
motion, restored per-test overrides automatically and failed specs on unexpected console
errors.

**Check.** Run a date-formatting test under two host time zones and confirm identical output.
In a separate case, trigger an unexpected React warning via `console.error` while all DOM
assertions still pass; verify the test fails unless that specific error is an explicitly
asserted scenario outcome.

<a name="dify-fe-test-06"></a>

### DIFY-FE-TEST-06 — Synchronise assertions across retained views and browser animations

**Rule.** Extending [DIFY-TEST-05](../testing-and-ci.md#dify-test-05), when a view retains
previous rows or markup while updating, a test MUST confirm the intended request or
transition started and await its result before asserting that old content disappeared.
Drive competing responses, fake timers and Web Animations directly rather than using fixed
sleeps or placing side effects inside retry loops.

**Why.** When old and new states look alike—or when a view briefly clears before the new
response arrives—an absence check can pass before the new request leaves the page, while a
presence check on retained rows can pass against stale data. Real timers and autoplay
animations also race against browser input.

**Evidence.** [c36bca3397b] held the filtered roster request and checked its parameters
before rejecting it. [b3a93bf37da] advanced playback on demand so a tour could not finish
while the browser was still trying to skip it.

**Check.** Start with a row that the new filter excludes. Hold the matching request and
verify the pending state. Release it with a different row. Wait for that row before
checking the old one's absence. If the filter sends no request, the test should fail.

<a name="dify-fe-test-07"></a>

### DIFY-FE-TEST-07 — Reset shared-page browser state and unmount views before releasing fixtures

**Rule.** Extending [DIFY-TEST-12](../testing-and-ci.md#dify-test-12), tests sharing a
browser page MUST ensure no case inherits viewport size, pointer position or media overrides
from an earlier case—even after a failure—so leftover hover or geometry cannot trigger
prefetches or layout drift. Unmount rendered views before releasing fake API handlers or
clearing caches, and avoid racing the shared system clipboard across parallel browser files.

**Why.** A pointer left over a card can fire an intent prefetch in the next test. A still-mounted
tree observing a cleared cache can issue requests after its fake handlers are torn down.

**Evidence.** [05e5a931658] unmounted browser spec trees before releasing request handlers.
[5e5580a9600] retained pointer and viewport resets whenever the shared page changed.

**Check.** In one case resize the page, emulate another time zone and hover a card that
prefetches details; end the case with the view still open. Run a second case alone and after
the first. Verify identical layout and time display, with no inherited hover or stray
requests.

<a name="dify-fe-test-08"></a>

### DIFY-FE-TEST-08 — Match visual and accessibility checks to the claim

**Rule.** A test MUST use evidence that can reveal the specific regression. Verify keyboard
operation and accessible naming through interaction and semantics. Check a promised visual
property in the rendered state and theme it affects. Keep visual comparisons reproducible
by controlling unrelated rendering differences.

**Why.** Focus can reach an element whose indicator is invisible. An unchanged screenshot
can hide a missing accessible name. Either defect can occur in a single state or theme.

**Evidence.** [e754753ea04] added visual comparisons for shared controls. [92af58022a1]
checked accessibility in light and dark themes. [0f07f46a085] verified both keyboard focus
and the visible ring when moving from an input to a selected item.

**Check.** Use the keyboard to move focus to a selected item. Verify its accessible name,
focus and visible indicator in each supported theme. Remove only the indicator in one
theme, then separately remove only the name. Each change should fail the corresponding
check even when the other still passes.

[45141fce393]: https://github.com/langgenius/dify/commit/45141fce3930902fa3666f960de89b32eb0ab7fa '2026-11-17'
[62b964dee3a]: https://github.com/langgenius/dify/commit/62b964dee3a4a7a5959dbdc17e7255673714ff4c '2026-12-24'
[33b1b97c9b6]: https://github.com/langgenius/dify/commit/33b1b97c9b6da59188cc75cf75b31c901c5bbe3a '2026-11-23'
[cbacad7eef6]: https://github.com/langgenius/dify/commit/cbacad7eef6caa861dda6292dd8825c17563e0f8 '2026-12-28'
[e4fe2e35d37]: https://github.com/langgenius/dify/commit/e4fe2e35d37d446ff4929e8abb37236593208c68 '2026-11-26'
[3ac1c9457c3]: https://github.com/langgenius/dify/commit/3ac1c9457c3e772f7f8cadc042c1f2c536f1afd6 '2026-11-19'
[44c1f344f4e]: https://github.com/langgenius/dify/commit/44c1f344f4e773cb4ba51bc3faaff2b883e85f88 '2026-11-11'
[854931071ff]: https://github.com/langgenius/dify/commit/854931071ff49180255b6a4daa4971ec6d44b311 '2026-11-23'
[317279e2c8c]: https://github.com/langgenius/dify/commit/317279e2c8ced526b71b87d09fd15dbe2cbb081f '2026-11-23'
[c36bca3397b]: https://github.com/langgenius/dify/commit/c36bca3397b94b003feaf5e5301f40844eafba5d '2026-12-23'
[b3a93bf37da]: https://github.com/langgenius/dify/commit/b3a93bf37da642ecc82793b1106ea7b421407670 '2026-12-29'
[05e5a931658]: https://github.com/langgenius/dify/commit/05e5a931658acfe9703e3775c26dca0b303a08ad '2026-11-24'
[5e5580a9600]: https://github.com/langgenius/dify/commit/5e5580a960042509049d7c8596a0be25a04ec6c0 '2026-12-26'
[e754753ea04]: https://github.com/langgenius/dify/commit/e754753ea0487c3963f44814239024602f078376 '2026-12-01'
[92af58022a1]: https://github.com/langgenius/dify/commit/92af58022a1f74147043faf89ceeec1e64728b01 '2026-12-03'
[0f07f46a085]: https://github.com/langgenius/dify/commit/0f07f46a085aa8071ceb3a9da55f81055fe3314f '2026-12-04'
