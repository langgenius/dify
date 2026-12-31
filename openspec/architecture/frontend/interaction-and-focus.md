# Interaction and focus

Use these rules when an action moves between a page, a menu and a dialog, when keyboard
input crosses editors and shortcuts, or when an action depends on browser capabilities.
See [overlays](../../../packages/dify-ui-docs/content/guides/overlays/index.mdx),
[forms](../../../packages/dify-ui-docs/content/guides/forms/index.mdx),
[accessible names](../../../packages/dify-ui-docs/content/guides/accessible-names/index.mdx),
[keyboard commands](../../../web/docs/hotkeys.md) and [toasts](../../../web/docs/toasts.md).
The service still [authorises the operation](../security-and-authorization.md#dify-sec-01)
and [binds browser callbacks](../security-and-authorization.md#dify-sec-15).

## Rules

<a name="dify-fe-ui-01"></a>

### DIFY-FE-UI-01 — Bind confirmation to the target, its current impact and loss risk

**Rule.** A destructive action MUST affect only the target the user confirmed. If required
confirmation depends on current usage, establish that usage for this target; stop if the
target disappears or the check fails, and obtain fresh confirmation if the impact changes.
During editing, protect costly unsaved drafts from accidental outside-pointer dismissal
while keeping explicit close actions available; while a submission is pending, a dialog may
briefly prevent dismissal only as governed by [DIFY-FE-UI-02](#dify-fe-ui-02) to preserve
progress, error and retry access or prevent conflicting actions.

**Why.** A list can be stale when a confirmation opens, turning an isolated deletion into
one that breaks a live dependency. Allowing a stray backdrop click to discard a long form
loses work without intent, while letting a dialog close mid-save when nothing else reports
the outcome hides errors and retry controls.

**Evidence.** [530d8300cfd] kept confirmed names stable during deletion across several
resource types. [e805f88244e] based subscription deletion on a fresh usage check and handled
missing targets and failed reads. [f1b8e7f08bd] kept draft dialogs open on backdrop press.

**Check.** Show an unused item in a list, add a dependency and open its deletion dialog.
Verify the confirmation reflects the new dependency; repeat with a failed usage read and a
removed item and confirm neither sends a delete request. In a costly draft dialog during
editing, click the backdrop and verify the dialog stays open while explicit close works;
while a save is pending, verify dismissal follows whether the dialog or the page owns
progress, errors and retry.

<a name="dify-fe-ui-02"></a>

### DIFY-FE-UI-02 — Submit one write for one pending action

**Rule.** While a write is pending, repeated activation of the same action MUST NOT start
another write. Keep its progress, result and recovery accessible through the surface that
owns them, including when the initiating dialog can close.

**Why.** A click and a keyboard submission can race. If both replace a credential, the
first successful response can display a value the second request has already invalidated.

**Evidence.** [47527178f97] prevented duplicate URL rotations and left the card in charge
after the dialog closed. [0e58109f8a3] kept a credential form open during its own save.
See [closing dialogs during requests](../../../packages/dify-ui-docs/content/guides/overlays/index.mdx#closing-dialogs-during-requests).

**Check.** Hold a save open, press Enter and click the submit button again. Count one
request. Reject it and retry once with the original input. Expect one additional request.
For a dismissible operation, close the dialog while pending and check the page still
reports its result.

<a name="dify-fe-ui-03"></a>

### DIFY-FE-UI-03 — Isolate each opening of a dialog

**Rule.** Each opening MUST bind its target, draft, errors and callbacks to that session.
Closing the triggering menu or reordering the list must preserve the active session.
Finishing a previous close must leave the next session intact.

**Why.** A transient menu can disappear as soon as it launches a dialog. Shared state can
also let a delayed reset clear another record's form or retarget its save.

**Evidence.** [2c31d9709a5] kept list item dialogs with the list and protected the active
export target. [0e58109f8a3] isolated failed saves and overlapping credential dialogs.

**Check.** Open A from a menu, let the menu close, reorder the rows and fail a save.
Dismiss A and open B before A finishes closing. After the exit completes, verify B has its
own values, no error from A and a working save that submits only B.

<a name="dify-fe-ui-04"></a>

### DIFY-FE-UI-04 — Hand focus to a surviving control and avoid unsolicited focus theft

**Rule.** When an interaction returns the user to the same view, keyboard focus MUST
return to the trigger if it remains usable, or move to a visible place from which the
user can continue the task; later refreshes must respect subsequent focus moves. Background
updates, guided tours and passive panels must not steal focus unless the user initiated that
transition.

**Why.** Deleting a row can leave focus stranded on `document.body`. Conversely, moving
focus automatically when a tour or background update appears interrupts typing and keyboard
navigation.

**Evidence.** [12ab116fffd] restored focus after deletion before a slow list refresh
completed. [6ec4738a73c] restored row focus after deleting resource access tokens.
[bb8a6829c45] moved step-by-step tour focus only after the user's own tour actions.

**Check.** Open a row action by keyboard and cancel; verify focus returns to the trigger.
Reopen and remove the row while delaying the list refresh, check the next focus target, move
once with Tab and release the refresh; focus must stay where the user moved it. Separately,
mount a background tour or passive panel while an input is focused and verify focus stays in
the input.

<a name="dify-fe-ui-05"></a>

### DIFY-FE-UI-05 — Keep nested actions independent of their container

**Rule.** Activating or dismissing a distinct control inside a clickable region MUST invoke
only the intended action. Preserve direct keyboard and pointer access to the region's own
action.

**Why.** A dialog can be rendered outside a card while its events still reach the card's
handler. A click that closes the dialog can reopen it or launch the underlying editor.

**Evidence.** [891082e9f69] prevented chunk deletion controls from opening the editor.
[9c09c1c1f47] kept clicks in a retrieval preview from reopening the parent card.

**Check.** Activate the primary container action by keyboard and confirm it opens once,
then return. Cancel a nested deletion and confirm it on a second attempt; verify the
primary open count does not increase and exactly one deletion runs. Close a nested preview
with the pointer and verify it stays closed until deliberately reopened.

<a name="dify-fe-ui-06"></a>

### DIFY-FE-UI-06 — Handle unavailable or rejected browser capabilities without false success

**Rule.** When an operation depends on an optional or restricted browser capability—such as
clipboard access, a popup `window.opener`, fullscreen or asynchronous file drops—the view
MUST handle both absence and rejection. Report success only after the requested effect
succeeds through a supported path, and preserve a usable recovery path on failure.

**Why.** An exposed browser API can still reject under HTTP, denied permissions or cross-origin
restrictions. Reporting success on invocation or crashing without an opener leaves users
believing an action succeeded or stuck on a blank page.

**Evidence.** [71fa14f7915] added a copy path when the Clipboard API was unavailable.
[f79ed842fa6] rendered a clear completion message when an OAuth callback lacked an opener.
[a669c0930c7] hardened asynchronous drag-and-drop state and error recovery.

**Check.** Trigger copy with the Clipboard API absent and then rejecting; verify only a
successful copy reports success and the value remains recoverable. Open a popup callback
without `window.opener` and verify it renders a clear fallback instead of failing silently.

<a name="dify-fe-ui-07"></a>

### DIFY-FE-UI-07 — Respect IME composition and text-editing focus in keyboard handlers

**Rule.** Custom submission, dismissal and application shortcut handlers MUST NOT commit,
close or intercept key presses while an IME composition session is active. Application-level
shortcuts must yield to focused text-editing controls and widgets that own those keys.

**Why.** Pressing Enter or Escape during CJK input confirms or cancels a candidate rather
than submitting a form or closing a dialog. Firing global shortcuts while typing corrupts
text entry or triggers unintended commands.

**Evidence.** [b30bbb5b2f5] kept workflow node titles editable during IME confirmation.
[f8b249e6494] guarded IME composition in delimiter inputs. [9b360592920] handled composition
end extraction in search inputs.

**Check.** Start IME composition in a submit-on-Enter field or inline editor, press Enter and
Escape while composing and verify neither submits nor closes the control. Complete
composition, then press Enter again and verify submission runs once. With a text input
focused, press an application shortcut and verify the input keeps the key.

[530d8300cfd]: https://github.com/langgenius/dify/commit/530d8300cfdfeca610a6288a4db04025ad921887 '2026-10-23'
[e805f88244e]: https://github.com/langgenius/dify/commit/e805f88244ebf94fc15b4e4bbabfb1b822780363 '2026-12-24'
[f1b8e7f08bd]: https://github.com/langgenius/dify/commit/f1b8e7f08bd2b7bf5da213df7deca590d66a58d4 '2026-11-19'
[47527178f97]: https://github.com/langgenius/dify/commit/47527178f97b7a4b8950506fec4589bb6a53e017 '2026-11-21'
[0e58109f8a3]: https://github.com/langgenius/dify/commit/0e58109f8a327561390b121e6be9cfe3c4e51179 '2026-12-24'
[2c31d9709a5]: https://github.com/langgenius/dify/commit/2c31d9709a5a32cf1393ba5c13df606ad7821659 '2026-11-24'
[12ab116fffd]: https://github.com/langgenius/dify/commit/12ab116fffd4706c20eb618d706cc71e094b519e '2026-10-25'
[6ec4738a73c]: https://github.com/langgenius/dify/commit/6ec4738a73c3631f6947801d256f2936fbb8c5ff '2026-11-22'
[bb8a6829c45]: https://github.com/langgenius/dify/commit/bb8a6829c459b556dd64c1f580a841c9400171b4 '2026-12-18'
[891082e9f69]: https://github.com/langgenius/dify/commit/891082e9f696b961ae0e4baf75db30470ee23e16 '2026-12-29'
[9c09c1c1f47]: https://github.com/langgenius/dify/commit/9c09c1c1f470246d0800cc82f4560b21b3815ae1 '2026-10-10'
[71fa14f7915]: https://github.com/langgenius/dify/commit/71fa14f7915ce39bb2f8b51d6aac993b602a1c8a '2025-01-22'
[f79ed842fa6]: https://github.com/langgenius/dify/commit/f79ed842fa61ffda1037033f59c262e38849a385 '2026-09-29'
[a669c0930c7]: https://github.com/langgenius/dify/commit/a669c0930c77a2b0fb8be484ba2691e1e632b389 '2026-12-01'
[b30bbb5b2f5]: https://github.com/langgenius/dify/commit/b30bbb5b2f53950fe3c5c63976b48cd7c2e5e52d '2026-11-15'
[f8b249e6494]: https://github.com/langgenius/dify/commit/f8b249e6494159a8cb3806dcefe240d7607611f1 '2026-04-14'
[9b360592920]: https://github.com/langgenius/dify/commit/9b360592920a69c1da8201be94211110ffa1e3de '2025-09-24'
