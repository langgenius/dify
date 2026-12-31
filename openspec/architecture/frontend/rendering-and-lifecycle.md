# Rendering and lifecycle

Use these rules when loading an optional feature, updating a busy view or disposing of a
component. See [bundle analysis](../../../web/docs/bundle-size.md),
[loading states](../../../web/docs/loading.md),
[responsive layout](../../../web/docs/responsive-layout.md) and
[runtime costs](../../../.agents/skills/how-to-write-component/references/runtime.md#runtime-cost).
[Web](../../../web/AGENTS.md) owns compiler and component conventions.

## Rules

<a name="dify-fe-render-01"></a>

### DIFY-FE-RENDER-01 — Keep expensive or consent-gated optional work off the initial path

**Rule.** Deferring an optional or consent-gated feature MUST exclude its runtime code and
third-party initialisation from the initial path until the feature is activated and
permitted. Loading or failing to load that feature must leave the surrounding view usable
and preserve existing input.

**Why.** An eager import through a shared helper loads deferred code and third-party SDKs
before consent or use. Replacing a whole form with a lazy loading fallback discards work
already entered.

**Evidence.** [b1fbb695b2a] removed a code editor from public initial bundles and checked
that it still received its settings after loading. [cdcb44d4b77] deferred a human input
block and a prompt editor until needed. [7feebe34050] deferred analytics SDK loading until
consent was granted.

**Check.** Compare the initial bundle and network requests on a cold visit with the feature
closed or consent withheld; neither the deferred bundle nor third-party SDK may load. Edit
a neighbouring field, activate the feature, delay its load and then fail it. Verify the
field stays usable and keeps its value, and on a successful load the feature receives its
initial values and edits.

<a name="dify-fe-render-02"></a>

### DIFY-FE-RENDER-02 — Limit frequent updates to the work that changed

**Rule.** A frequent update to one item MUST NOT require rendering every unchanged item or
repeating layout work whose inputs are unchanged. Controls must still act on current data.

**Why.** Repeating work for the full history on each new token makes the cost grow with
the conversation. Skipping updates indiscriminately can leave actions bound to old values.

**Evidence.** [b70a0688a55] isolated updates to the streaming reply and removed repeated
layout scheduling when the measured width stayed the same.

**Check.** Stream five chunks into the last row of a short history and then a long one.
Count renders of earlier rows and layout measurements after initial display. Unchanged
history should incur no per-chunk renders. Change a real layout input and replace an
action handler. Verify the new layout and invoke the updated action.

<a name="dify-fe-render-03"></a>

### DIFY-FE-RENDER-03 — Preserve active interactions and ready content as views update

**Rule.** When the same item changes presentation, refreshes data or crosses a responsive
breakpoint, the view MUST preserve focus, active form inputs and open controls that remain
valid. Keep independent section loading isolated so a slow sibling does not unmount or block
already-ready content. If a focused control disappears, follow the
[focus handoff rule](interaction-and-focus.md#dify-fe-ui-04).

**Why.** Remounting an interactive subtree on refresh or resize drops drafts, closes help
and loses keyboard focus. Coupling unrelated sections under one loading switch hides ready
content behind the slowest query.

**Evidence.** [3b04c30378a] kept an answer mounted through streaming and completion.
[8a414716432] kept storage help open as usage arrived. [62719b2fad5] kept billing usage
visible while storage usage loaded. [4fdf900f2a0] preserved catalogue focus on resize.

**Check.** Focus an activity control, append text and finish the answer; verify focus and
expanded state survive. Open help and keep one sibling query pending while another resolves;
verify ready content renders and help stays open. In a responsive list, focus a link and
resize until the header changes; verify the link keeps focus and Enter activates it.

<a name="dify-fe-render-04"></a>

### DIFY-FE-RENDER-04 — Release browser resources with their owner

**Rule.** When a view or interaction ends, it MUST release the listeners, subscriptions
and pending work it owns. Cleanup must spare resources owned by a replacement or another
active instance.

**Why.** A queued measurement can run against a removed element. A listener left behind
after a drag can handle the next gesture alongside the new listener.

**Evidence.** [557aa82dfc4] cancelled an editor resize queued at unmount. [8ff51a58fde]
removed the mouse release listener when a resizable panel was disposed of.

**Check.** Start a drag and queue a resize in one instance. Remove it, mount another and
flush the queued work. Verify no measurement of the old element. Complete a gesture on
the new instance and check for exactly one response. Repeat the mount and removal cycle.

[b1fbb695b2a]: https://github.com/langgenius/dify/commit/b1fbb695b2ad9a2e8ead82e4f5481659e9006f44 '2026-12-02'
[cdcb44d4b77]: https://github.com/langgenius/dify/commit/cdcb44d4b7710a8182c2506e1a2618274d84b531 '2026-12-26'
[7feebe34050]: https://github.com/langgenius/dify/commit/7feebe3405094482e42dcbdf407cbe17c262cdd9 '2026-09-24'
[b70a0688a55]: https://github.com/langgenius/dify/commit/b70a0688a559f9711f2a4468634ad80adab5062f '2026-12-02'
[3b04c30378a]: https://github.com/langgenius/dify/commit/3b04c30378a76d5ebe0e21e7993e8fe755e9d272 '2026-12-29'
[8a414716432]: https://github.com/langgenius/dify/commit/8a414716432b00035be7b6e367565ca5d3d02382 '2026-12-24'
[62719b2fad5]: https://github.com/langgenius/dify/commit/62719b2fad56cc9db54f23d872372f9a36086062 '2026-12-24'
[4fdf900f2a0]: https://github.com/langgenius/dify/commit/4fdf900f2a06fd38b5153a5bc00448d1a173134c '2026-11-25'
[557aa82dfc4]: https://github.com/langgenius/dify/commit/557aa82dfc4186f54485e063a4ac892855bcca46 '2026-11-18'
[8ff51a58fde]: https://github.com/langgenius/dify/commit/8ff51a58fdec84c89d18261d22a8c6d724ec8ec6 '2026-02-27'
