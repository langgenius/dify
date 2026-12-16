# Web components, accessibility and internationalisation

Apply these rules when designing reusable controls, forms, overlays and rendering pipelines.

## Rules

<a name="dify-ui-01"></a>

### DIFY-UI-01 — Confirm the target and consequences of a destructive action

**Rule.** Every entry point that can destroy data or overwrite edits MUST show the affected
target and the loss before proceeding. Require an explicit choice. Recheck eligibility and
impact at submission and on retry. If the target changes, discard the confirmation. If its
impact changes, ask again.

**Why.** A list can refresh behind a dialog. A row index can point to a different record and
even a stable identifier can now refer to a revised record.

**Evidence.** [530d8300cfd] shared the confirmation flow across entry points and kept the
confirmed name stable during deletion.

**Check.** Open a deletion prompt, reorder the list, then remove the target in a second session.
Confirm that the original prompt cannot delete its replacement.

<a name="dify-ui-02"></a>

### DIFY-UI-02 — Guard submission until the confirmed action settles

**Rule.** Before its first write, the submit handler MUST synchronously mark the operation and
target as pending. Block dismissal while writing and prevent repeat activation until the dialog
closes or the request fails. Preserve focus and input while waiting. On failure, display the
error in the dialog and enable retry for the same target.

**Why.** A second event can arrive before a loading button renders. Closing the dialog can hide
a failed write or make a pending one appear safe to repeat.

**Evidence.** [47527178f97] checked for an in-flight mutation by operation and target before
dispatch and allowed retry after failure.

**Check.** Press Enter and click Confirm in the same turn. Delay the response, try Escape, then
reject the write. Expect one request, intact input and one usable retry.

<a name="dify-ui-03"></a>

### DIFY-UI-03 — Isolate each opening of a dialog through its closing transition

**Rule.** When dismissal begins, a dialog MUST stop accepting actions and retain its displayed
content until the transition ends. Scope inputs, timers, errors and callbacks to that opening.
Keep the parent's draft separate. Only the matching opening may consume a late result.

**Why.** Early cleanup blanks a visible dialog. Shared state lets an earlier request close a new
dialog or leave it showing a stale error.

**Evidence.** [5f16a632706] reset mutation state after dismissal completed while preserving the
surrounding draft.

**Check.** Close a failed dialog and reopen it for the same record. Finish a delayed lookup from
the first opening. Verify stable exit content, fresh controls and no change to the second
opening.

<a name="dify-ui-04"></a>

### DIFY-UI-04 — Hand focus to the next active control when an overlay closes

**Rule.** A modal MUST set initial focus, contain keyboard navigation and restore focus on
dismissal. Prefer the next overlay, then the original trigger, then a visible neighbour if the
trigger disappears. If the user moves focus during the transition, leave it there.

**Why.** Removing a focused row can strand keyboard users at the document root. Delayed
restoration can also pull focus out of a newly opened dialog.

**Evidence.** [12ab116fffd] chose neighbouring controls before removing a row and restored focus
ahead of a slow refresh.

**Check.** Open a nested picker by keyboard. Escape should close only the picker. Delete the
launching row, delay refresh and verify that Tab resumes from a visible neighbour.

<a name="dify-ui-05"></a>

### DIFY-UI-05 — Protect drafts and submit through one form handler

**Rule.** Forms MUST send keyboard and button submissions through the same validation and write
path. Give fields visible labels, associate errors with their inputs and focus the first invalid
field. Use explicit button types. Protect costly drafts from outside presses and apply the same
cancellation policy to Escape and Cancel.

**Why.** Independent click and key handlers can bypass validation. An accidental dismissal can
discard all the work required to correct a single field.

**Evidence.** [908f6ada4e4] restored native form submission from a text field. [f1b8e7f08bd]
protected drafts from backdrop presses.

**Check.** Click outside a partially completed form, then press Enter with an invalid field.
Expect the draft to survive and no write. Correct the field and verify one submission from
either input method.

<a name="dify-ui-06"></a>

### DIFY-UI-06 — Give each dialog one owner that survives the handoff

**Rule.** Components MUST separate data access, decisions and presentation. Keep a shared dialog
with the nearest component that survives the trigger's dismissal and owns the selection. A list
should mount one dialog for its selected item. End the session when the owner or target changes.

**Why.** A menu disappears as soon as an item is chosen. Rendering its dialog in a portal
changes its place in the document but leaves its lifetime tied to the menu.

**Evidence.** [2c31d9709a5] moved item dialogs and their operations from individual rows to the
list.

**Check.** Open the dialog from a row menu, close the menu and reorder the rows. Verify one
usable dialog, the original target and a single invocation of its action.

<a name="dify-ui-07"></a>

### DIFY-UI-07 — Derive choices and their saved types from one contract

**Rule.** For a closed set of values, the UI MUST derive labels, filters and parsers from one
registry checked for completeness against the contract. For dynamic schemas, resolve the full
field path once and use that type for both selection and submission. Treat unknown types
explicitly.

**Why.** A new value can appear in data yet be unreachable through filters. A picker can show a
nested number correctly while saving its enclosing object type.

**Evidence.** [d80a16f715c] checked registry coverage against contract types. [38fa9027c34]
carried the selected child's type through to storage.

**Check.** Extend the contract without updating the registry and expect a build failure. Select
an array inside a nested object, save and reload. Verify its full path, element type and nesting
depth.

<a name="dify-ui-08"></a>

### DIFY-UI-08 — Localise complete messages and preserve their parameters

**Rule.** All user-facing copy, including accessible names, MUST use translation keys available
in every supported locale. Give translators complete sentences and numeric quantities for plural
selection. Preserve the names and counts of placeholders and markup while allowing reordering.
Keep stored values independent of labels.

**Why.** Matching key sets can hide a dropped value, a broken link or an untranslated fallback.
Using translated text as an identifier makes a language change alter the selection.

**Evidence.** [ee0efe0bdba] extended catalogue checks to detect missing, invented and renamed
placeholders and mismatched tags.

**Check.** Remove one placeholder while keeping the key. Expect validation to fail. Switch
languages with a selection and a quantity visible. Verify the plural form, accessible name and
unchanged submitted value.

<a name="dify-ui-09"></a>

### DIFY-UI-09 — Use semantic controls with visible focus and accurate names

**Rule.** Use links for navigation, buttons for actions and shared accessible controls for
compound interactions. Each control MUST expose its role, name and current state, support its
standard keys and show focus in each theme. Keep independent actions separate and make hover
actions reachable without a pointer.

**Why.** A clickable region can look interactive while remaining unreachable by keyboard. A
mismatched accessible name makes a visible action hard to invoke by voice.

**Evidence.** [30ca836e030] replaced a custom toggle with a button exposing expansion state.
[be57462a401] preserved visible labels in accessible names.

**Check.** Navigate by Tab and activate a disclosure with Enter and Space separately. Verify
visible focus, an accessible name containing the label and an expanded state matching the panel.

<a name="dify-ui-10"></a>

### DIFY-UI-10 — Keep shared components behind narrow public interfaces

**Rule.** Consumers MUST use public module entry points. Keep shared components independent of
their callers by passing data and callbacks explicitly. Place shared types and contexts in
modules both sides can import without a cycle. Preserve value constraints, events and references
through wrappers.

**Why.** A component that imports its consumer can load an entire screen or read a partially
initialised export. A wrapper that widens a type can quietly admit impossible options.

**Evidence.** [2c1ba703248] broke a form dependency cycle by extracting shared contexts and
importing fields directly within the module.

**Check.** Import a shared control in an isolated host. Check for dependency cycles, verify it
works without a particular screen's providers and confirm an invalid option fails type checking.

<a name="dify-ui-11"></a>

### DIFY-UI-11 — Load expensive optional components on demand

**Rule.** A large component needed only after interaction MUST stay outside the initial
dependency graph. Keep shared constants independent of its renderer. Limit loading and failure
handling to the deferred region, leave surrounding controls usable and render the latest inputs
when loading finishes.

**Why.** A single static import through a helper can pull an entire editor into every page.
Deferring the whole dialog can make even its close control depend on the network.

**Evidence.** [b1fbb695b2a] deferred the editor module and showed a local placeholder while it
loaded.

**Check.** Inspect a cold load for the deferred module. Open the component on a slow connection,
change an input and verify the latest value appears. Fail the import and verify the surrounding
form keeps its draft.

<a name="dify-ui-12"></a>

### DIFY-UI-12 — Preserve interaction state across layout and direction changes

**Rule.** Responsive layouts MUST preserve focus, drafts and active operations across
breakpoints. Prefer one component tree with layout changes in CSS. Transfer focus explicitly
when a control must move. Base spacing, popup placement and navigation on the effective reading
direction. Keep overflow local to the content that needs it.

**Why.** Zooming can cross a breakpoint, discard a draft or restart work. Mirroring only the
visuals can reverse the apparent meaning of a key or gesture.

**Evidence.** [4fdf900f2a0] restored keyboard focus across a header change on resize.
[53c998abd7b] aligned keyboard navigation and detached popups with reading direction.

**Check.** With focus in a populated form, zoom across a breakpoint and switch direction. Verify
draft continuity, logical arrow movement and access to all controls without horizontal page
scrolling.

<a name="dify-ui-13"></a>

### DIFY-UI-13 — Give focused controls priority over global shortcuts

**Rule.** Shortcuts MUST respect events handled by the active control, native clipboard commands
and input method composition. Suspend background shortcuts while a modal owns the keyboard.
Commit the full field value after composition ends. Suppress browser defaults only for events
the control handles.

**Why.** Enter can accept a candidate and submit an unfinished form in the same keystroke. The
composition event can contain only the newest fragment of a longer edit.

**Evidence.** [b30bbb5b2f5] guarded Enter during composition. [9b360592920] read the full input
value when composition ended.

**Check.** Compose text in the middle of an existing value and press Enter to accept a
candidate. Verify both surrounding fragments survive, focus remains in the field and no
submission occurs.

<a name="dify-ui-14"></a>

### DIFY-UI-14 — Release browser resources with the owner that acquired them

**Rule.** Each owner MUST retain the exact targets and handles for its listeners, timers,
observers and allocated resources. Release each resource on replacement, cancellation and
unmount. Cancel queued work or make it harmless. Recheck ownership after asynchronous setup and
release only the current consumer's share of a shared resource.

**Why.** Detaching a listener leaves previously scheduled callbacks alive. Cleanup through a
mutable reference can disconnect the replacement while leaking the original.

**Evidence.** [8ff51a58fde] removed a document listener on teardown. [557aa82dfc4] cancelled
pending measurements before disposal.

**Check.** Begin a drag, queue a resize, replace the component and flush timers. Verify the old
instance receives no calls and a second instance still responds exactly once.

<a name="dify-ui-15"></a>

### DIFY-UI-15 — Hydrate from the same inputs used for server rendering

**Rule.** The initial client render MUST reproduce server markup, including accessible names.
Pass request-derived inputs through hydration and isolate mutable state per request. For
browser-only values, render the same local fallback on both sides until the client can read
them.

**Why.** A mismatch can replace an entire subtree even when its final text looks right. A
page-wide fallback hides controls that could already be used.

**Evidence.** [1d2cc1e475b] delayed reading stored time until hydration. [1dfa8733a51] kept
server-rendered navigation visible while client content loaded.

**Check.** Save a reference to a server-rendered control. Hydrate with a different browser
preference and delay a child's data. Verify the original control survives, the child updates and
no hydration error occurs.

<a name="dify-ui-16"></a>

### DIFY-UI-16 — Limit frequent updates to the components that consume them

**Rule.** Each consumer MUST subscribe to the smallest set of values that determines its output
and behaviour. Preserve reference identity while those inputs are unchanged. Include status and
callbacks in equality decisions. Separate rapid updates from stable configuration and combine
repeated layout measurements within a frame.

**Why.** A fresh object on every read can invalidate every row on every tick. Ignoring a changed
callback can leave a control executing an obsolete action.

**Evidence.** [b70a0688a55] narrowed subscriptions during streaming and measured renders of
unchanged rows.

**Check.** Stream updates into one row of a long list. Verify unchanged rows skip rendering as
the active row advances. Replace a callback without changing the row text and invoke the new
action.

<a name="dify-ui-17"></a>

### DIFY-UI-17 — Preserve literal text through parsing, rendering and copying

**Rule.** Each transformation MUST operate only on the syntax it owns. Decode once, preserve
literal regions by source range or parsed node and keep provisional display repairs separate
from saved content. Never reserve a placeholder that could occur in the input.

**Why.** Text restored through a replacement string can be interpreted as instructions a second
time. The displayed example then differs from the source the author supplied.

**Evidence.** [af5d6ca27db] protected code blocks during formatting. [86179beaa55] addressed a
second transformation of dollar signs during restoration.

**Check.** Place `$&`, a backslash and an empty line inside a fenced example. Split the input at
each delimiter. Compare the rendered code, clipboard text and saved source with the original
literals.

[530d8300cfd]: https://github.com/langgenius/dify/commit/530d8300cfdfeca610a6288a4db04025ad921887 '2026-10-23'
[47527178f97]: https://github.com/langgenius/dify/commit/47527178f97b7a4b8950506fec4589bb6a53e017 '2026-11-21'
[5f16a632706]: https://github.com/langgenius/dify/commit/5f16a632706e1e3e3fdbf3e119a7591518fd9d9f '2026-10-23'
[12ab116fffd]: https://github.com/langgenius/dify/commit/12ab116fffd4706c20eb618d706cc71e094b519e '2026-10-25'
[908f6ada4e4]: https://github.com/langgenius/dify/commit/908f6ada4e4629fc02bc1a699f74c42a69a57ec4 '2026-08-10'
[f1b8e7f08bd]: https://github.com/langgenius/dify/commit/f1b8e7f08bd2b7bf5da213df7deca590d66a58d4 '2026-11-19'
[2c31d9709a5]: https://github.com/langgenius/dify/commit/2c31d9709a5a32cf1393ba5c13df606ad7821659 '2026-11-24'
[d80a16f715c]: https://github.com/langgenius/dify/commit/d80a16f715c91d0dbeee21fa2c280fcd2a8c726b '2026-11-27'
[38fa9027c34]: https://github.com/langgenius/dify/commit/38fa9027c34a91a6ca539005c3ff4f0b2c72a7fb '2026-12-11'
[ee0efe0bdba]: https://github.com/langgenius/dify/commit/ee0efe0bdbad3e43c02b83fdd4b0b2989ae3fbe3 '2026-09-21'
[30ca836e030]: https://github.com/langgenius/dify/commit/30ca836e03067f09afe5c041265472c9d35e8c5b '2026-08-10'
[be57462a401]: https://github.com/langgenius/dify/commit/be57462a4011dee4a887e3a8ef164542abcff01a '2026-10-30'
[2c1ba703248]: https://github.com/langgenius/dify/commit/2c1ba703248a7d3f1dfcb7ecb8f3b7c914c30523 '2026-12-01'
[b1fbb695b2a]: https://github.com/langgenius/dify/commit/b1fbb695b2ad9a2e8ead82e4f5481659e9006f44 '2026-12-02'
[4fdf900f2a0]: https://github.com/langgenius/dify/commit/4fdf900f2a06fd38b5153a5bc00448d1a173134c '2026-11-25'
[53c998abd7b]: https://github.com/langgenius/dify/commit/53c998abd7b0443a3dbf712afdff1dc56869284c '2026-10-23'
[b30bbb5b2f5]: https://github.com/langgenius/dify/commit/b30bbb5b2f53950fe3c5c63976b48cd7c2e5e52d '2026-11-15'
[9b360592920]: https://github.com/langgenius/dify/commit/9b360592920a69c1da8201be94211110ffa1e3de '2025-09-24'
[8ff51a58fde]: https://github.com/langgenius/dify/commit/8ff51a58fdec84c89d18261d22a8c6d724ec8ec6 '2026-02-27'
[557aa82dfc4]: https://github.com/langgenius/dify/commit/557aa82dfc4186f54485e063a4ac892855bcca46 '2026-11-18'
[1d2cc1e475b]: https://github.com/langgenius/dify/commit/1d2cc1e475bb9b132bb95fbda1864f16947e9a53 '2026-06-25'
[1dfa8733a51]: https://github.com/langgenius/dify/commit/1dfa8733a51cac578424906e2ba0cebb4c1cf0e9 '2026-09-21'
[b70a0688a55]: https://github.com/langgenius/dify/commit/b70a0688a559f9711f2a4468634ad80adab5062f '2026-12-02'
[af5d6ca27db]: https://github.com/langgenius/dify/commit/af5d6ca27db2eb1a2f2d4c993dd02da6dc003130 '2025-03-25'
[86179beaa55]: https://github.com/langgenius/dify/commit/86179beaa554e62e1ca9550c0f65cb432e641ec4 '2025-07-02'
