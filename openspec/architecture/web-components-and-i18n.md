# Web components, accessibility and i18n

Scope: React components in `web/` and `packages/dify-ui/` — dialogs and confirmations, focus and
keyboard behaviour, component structure, translations in `web/i18n/locales/`, and what the bundle
ships. DIFY-UI-17 also covers the text-processing steps in `api/core/rag/` that supply content.

Read with `web/AGENTS.md`, the Dify UI contracts it links for overlays, forms and
[accessible names](../../packages/dify-ui-docs/content/guides/accessible-names/index.mdx),
`web/docs/hotkeys.md`, `web/docs/landmarks.md` and `web/docs/responsive-layout.md`. Data and
cache rules are in [web-data-and-state.md](web-data-and-state.md).

## Rules

### DIFY-UI-01 — Ask before an action that destroys or overwrites, and say what is lost

**Rule.** Every entry point of an action that deletes, overwrites user edits or removes content
from use MUST confirm first; the confirmation names the object in the user's terms and states the
consequence. All entry points of the same action (row menu, bulk toolbar, detail page) share one
confirmation component. The destructive choice is never the highlighted default when a
non-destructive alternative exists. When publication requires an explicit choice,
a server recommendation or the order of the options MUST NOT select it. Check
every action ID that resolves to publication, including mode-specific aliases.
A confirmation is asked only when there is something to
lose, and a consent screen shows a subject the person can recognise (a name, the resources, the
site it returns to) instead of a technical value such as a random port; a name a client gives
itself is a hint, never an identity check.
Determine whether an object exists from its saved reference. A missing
preview can mean either that no object was saved or that rendering it
failed. The latter MUST NOT prevent an authorised user from removing it.
Tie the prompt to the effect that requires consent. In a staged form, recheck
that effect before saving. A change that was harmless when selected can now
require confirmation even if the edited resource's version is unchanged.
While a confirmation is actionable, check the target against the latest available data.
A stable ID can survive a rename or a change in impact. Update the details before
confirmation or ask again. Disable the action if the target is no longer eligible.
Submit the revision whose impact is shown. Keep that name and impact fixed while
the request is in flight, even if the row disappears. The revision at opening
can be older. An edited draft still needs its original baseline (DIFY-WEB-11).
After a failure, check both again before enabling retry. Test the same
rename before dispatch, during the request and after the failure.
If a refresh invalidates the action, discard its confirmation. Restoring eligibility
MUST NOT reopen it. An open dialog MUST NOT switch to another operation
or target. Check history navigation too. A modal blocks clicks behind it
while Back can replace the target in the same mounted component.
Freeze the content during dismissal (DIFY-UI-03).

**Why.** One click silently discards work the user just did; a dialog that leads with the
destructive option steers people into it; a confirmation for a harmless action, or one that shows
"localhost:52159", trains people to approve without reading.

**Evidence.**

- `6e049b1ad51` feat(tidy): adopt one side of a conflict by patching the other document's indexed
  passage — "every reindex entry point (row menu, bulk toolbar, document page) now asks first and
  says so".
- `8de0ea2a52f` feat(tidy): review conflicts per document pair and stop defaulting to disabling a
  document — "neither is the highlighted default".
- `aa71f88e1ba` chore: hide delete action when avatar is none (#24512)
  used an image error to hide Delete. An absent image never raised
  that event and a broken reference could no longer be removed.
  #36111 checked for a saved value as well. #43939 made the saved value
  sufficient even if loading failed.
- `abf583ab012` fix(web): preserve MCP delete dialog lifecycle, pending guard,
  and focus recovery (#47624) kept a snapshot during refresh. It still supplies
  the old name when the user can act again. `3bda064561c` fix(web): preserve
  workspace role deletion confirmation (#46880) likewise kept the opening name.
- `74dc472ffff` fix(web): stabilize IP policy settings loading (#46746) used the
  latest row for deletion and the opening revision for edits. When the row
  disappears the confirmation falls back to the opening revision.
- `6f99da3f8ce` fix(web): preserve the selected pipeline template during deletion
  (#46891) rechecked the ID on dispatch. This handles reordering and removal,
  but the confirmation does not identify the template.
- `68d0cffd004` fix(web): preserve permission set deletion confirmation (#46903) — checked
  the policy ID and built-in flag against the live list. The title still used the name from
  when the dialog opened.
- `530d8300cfd` fix(web): unify Agent, App, and Knowledge deletion confirmations (#44618)
  — shared the confirmation form across entry points. The Agent form kept the name from
  opening even after a refresh changed the target.
- `e5f9b47c626` fix: route billing interval changes to checkout (#43669) — included
  the billing interval in subscription identity. The current card shares one open
  flag between interval changes and education offers.
- `78d338fe11f` fix(dataset): disable chunk actions without edit permission (#42561)
  hid the regeneration dialog on loss of edit access but kept its open flag.
- `2446040e861` revert(web): remove New RAG reasoning model change warning (#45316)
  removed a reindex warning from reasoning changes. An embedding change still
  requires confirmation when documents exist (see [Knowledge space settings](../specs/knowledge-space-settings/spec.md)).
- `75c34b44108` fix(web): preserve Builder conversations and wire native test actions
  (#44527) on `feat/dify-builder` required an explicit publication choice in the
  interaction dock. #47022 brought the check for `publish` and `publish_workflow`
  to the main branch. Fix sends a third ID.
- `290590c5a36` fix: only confirm clearing nonempty workflow drafts (#45028);
  `c497e930a6b` fix(workflow): confirm before saving an empty canvas (#43668).
- `f09e5683102` fix(knowledge-agent): name the agent instead of a loopback port on the consent
  page.

**Test case.** `web/features/new-rag/documents/__tests__/reindex-confirm-dialog.spec.tsx` › "warns
that the source file overwrites chunk edits and reindexes only once confirmed";
`web/app/components/workflow-app/hooks/__tests__/use-nodes-sync-draft.spec.ts` › "requires
confirmation again when clearing the draft failed to save";
`web/features/new-rag/agent-access/__tests__/authorize-page.spec.tsx` › "names the agent instead
of a loopback port, and the site for a hosted agent".
See the IP policy test in DIFY-UI-04 for a refreshed consequence and matching version.
`web/app/components/app/access-point/__tests__/environment-tabs.browser.spec.tsx` ›
"moves focus and activates the focused environment only with Enter".
Gap: open URL reset in staging. Navigate Back to canary with the same panel
mounted. With the React URL adapter the same prompt now submits to canary.
Going back to the built-in environment dismisses the prompt. Require fresh
confirmation for a different environment and assert the outbound target.
`web/features/dify-builder/i18n/__tests__/interaction-localization.spec.tsx` ›
"requires a deliberate publish choice with default %s".
Gap: use the decisions from `api/tests/unit_tests/services/dify_builder/test_service.py`
› `test_publish_verification_projection_and_submit` after successful verification.
Build and Edit leave Submit disabled. Fix preselects `publish_fix` and a single click
on Publish fix sends the choice to the command handler without a radio selection.
Gap: open revision 1, refresh to 7 and confirm. While the request for 7 is pending,
refresh to 8 and then remove the row. The prompt shows 8 and then 1, including
the original warning about affected apps. An edit begun at 1 still submits 1.
`web/features/new-rag/settings/__tests__/form.spec.tsx` ›
"keeps a confirmed embedding model as a draft until the unified Save",
"changes the reasoning model without confirmation and saves its normalized provider only on Save".
Gap: stage an embedding change with zero documents. Refresh the summary to
four documents at the same control-space and settings versions. Save currently
submits without confirmation even though the warning has appeared.
`web/features/new-rag/documents/__tests__/delete-document.browser.spec.tsx` › "closes safely if
the document was removed elsewhere while confirmation was open".
`web/app/components/billing/pricing/__tests__/checkout.browser.spec.tsx` › "confirms the
%s subscription change from %s to %s".
`web/app/components/datasets/documents/detail/completed/__tests__/permission-transitions.spec.tsx`
› "closes the regeneration confirmation when edit permission is revoked".
Gap: restore edit access with the chunk drawer still mounted. The confirmation
reappears without another Save and Regenerate. Cancelling before revocation keeps it closed.
Gap: open the monthly-to-annual Team confirmation with education disabled. Refresh
the subscription to annual Team before confirming. Today the dialog switches to an
education offer and Continue requests annual Professional.
`web/app/account/account-page/__tests__/AvatarWithEdit.spec.tsx` ›
"clears a saved avatar even after its image fails to load".
Gap: open the same editor with a missing or empty image reference.
Expect the edit action without Delete. Repeat with a broken reference,
cancel the confirmation and check that the original value is intact.
Gap: in `web/features/agent-v2/__tests__/delete-agent.browser.spec.tsx`, autofill the name,
then refresh the roster with the target renamed, missing or limited to preview. The dialog
still accepts the old name and dispatches a delete in all three cases.
Gap: in `web/app/components/tools/mcp/__tests__/delete-confirmation.browser.spec.tsx`,
rename the provider during a pending deletion, reject it and retry. The list
shows the new name but the confirmation still uses the old one. Renaming before
the first confirmation has the same effect for MCP providers and workspace roles.
Gap: in `web/app/components/header/account-setting/access-rules-page/__tests__/permission-set-editing.browser.spec.tsx`,
refresh the open deletion target. Removal or conversion to a built-in policy disables
confirmation. Renaming the same ID leaves the old name and an enabled Delete button.

### DIFY-UI-02 — A confirmation acts once, stays while its request runs, and keeps its own failure

**Rule.** A confirm, consent or submit control MUST block repeat and conflicting actions while
the request runs and through dismissal on success. Guard the operation and target at dispatch,
including a second submit before the pending state renders. Use the button's `loading` state
to prevent activation without losing focus. Keep the retry control mounted while
retrying a failed read. A query can clear its error before new data arrives.
While a prerequisite check or a conflicting action is
pending, block confirmation but still allow cancellation. Discard late checks after dismissal.
Once the confirmed write starts, hold focus and block dismissal until it settles. Release
the pending state on rejection as well as a returned error. Where success
means fulfilment, the adapter MUST reject on failure even if it reports
the error itself. Resolving to `false` still fulfils the promise. The guard against user
dismissal must still allow the successful operation to close its own dialog, even before
the pending flag clears. If a result requires explicit acknowledgement before
it disappears, keep guarding dismissal after success. Blocking outside clicks
alone still lets Escape discard the result. On failure, keep the dialog open
with its input intact, show the error inside it and allow retry.
The error MUST NOT appear on the page behind it or after cancellation. Drop the confirmation
if its action becomes unavailable. Bind retry to the original target too. If the
selection changes, require fresh confirmation before acting on the new target.

Tie the result to the values submitted. Either freeze them during the
write or preserve later edits. A response for the old name MUST NOT
discard the new draft or report the old conflict against the new name.

A fresh dialog may reset its fields and success message (DIFY-UI-03).
If a write can outlive the content, keep the guard for that operation
and target where a second opening can see it. Closing the view does
not cancel a request the service has accepted.

If a prerequisite becomes invalid while a form is open, explain why
the edit cannot be saved. A handler that returns early without writing
MUST NOT cause its caller to close the form as though the save succeeded.

A focusable loading button blocks activation but cannot guard a
direct call to the form's `requestSubmit()`. Check the pending state
in the submit handler as well.
Guard every entry point before the first write, including Enter in a
text field. Count preparatory writes as well as the final request. A
guard at the last step can still allow a second checkout to replace
an edited draft.

**Why.** Pressing Confirm again during dismissal can start a second deletion. Disabling the
focused element can drop focus onto the page, leaving a keyboard user unable to retry in place.

**Evidence.**

- `ad96501e091` fix(ui): keep loading buttons focusable (#37383)
  distinguished pending actions from ordinary disabled controls. #38036
  later removed `aria-busy`. Test focus and activation directly.
  `c25b439d8b6` fix: improve snippets list accessibility (#41579) tested retry focus
  by keeping the query error set while fetching. A real first-page retry clears it.
- `56b627899eb` fix(knowledge-fs): address low-severity review findings — "the bulk and detail
  confirmations close when the action becomes unavailable and cannot be confirmed twice";
  `aeb882288dd` — "consent cannot be submitted twice", "A failed dialog action no longer
  reappears on the page".
- `b71dcb82532` fix(web): reset test-email sender state when reopening the modal
  (#41515) gave each opening fresh inputs and a fresh success state. Moving the
  pending flag there too allowed resubmission while the first send was in flight.
- `459c36f21b5` fix: improve app delete alert dialog UX (#34644)
  moved the name check to form submission and kept the input on failure.
  `69b9b486402` fix(web): complete API key deletion confirmation lifecycle
  (#43969) blocked dismissal during deletion. Both rely on rendered pending state.
- `be26a88c89d` fix(web): align API key dialog lifecycle and copy behavior (#44077)
  cancelled Escape while showing the new key. #44221 replaced the guard with
  `disablePointerDismissal` when switching to Dialog.
- `89c2d664a0b` fix(web): preserve MCP tool update confirmation lifecycle (#46820) —
  completion refreshes the provider in the request. A retry still reads the current selection.
- `47527178f97` fix(web): prevent duplicate MCP URL rotations (#46877) — checked the
  mutation key and app ID synchronously. This protects against duplicate confirmation.
  The card still owns the pending operation after Escape, leaving a dismissal gap.
- `1b3e8e9943f` chore(agent-v2): sync daily changes (#38298) tested
  the loading send button with a click. During a pending save in the
  current editor, Enter can issue a second save and forced checkout.
  The conversation guard still admits just one stream.
- `b45e8d5c6e9` fix(web): keep focus on pending device authorization actions (#46701) — both
  choices use the pending state so the focused one remains reachable for retry.
  `packages/dify-ui-docs/content/guides/forms/index.mdx` defines the submit button contract.
- `4e701b1efda` fix(web): enhance API test page experience by adding loading state for test
  button (#21091) — cleared loading only after a response. `296abf4e27f` fix(web): allow
  retrying failed custom tool previews (#46853) — derived it from the mutation so a rejected
  request also releases the button.
- `8b6fbfb010f` fix(web): keep external API deletion checks with the confirmation (#46886)
  — the usage check can be dismissed. Only deletion locks the confirmation.
- `2108cac1d02` fix(web): preserve chat feedback drafts until submission succeeds
  (#43520) changed the log adapter to propagate rejection. The answer form
  had treated a resolved failure value as permission to close.
- `faddecf1d80` fix(web): close member details after a successful role save (#44669) —
  the pending guard had also cancelled the close requested by the success callback.
  `caf04b0d7eb` fix(web): keep plugin settings open while saving (#44838) — let a successful
  save close the dialog while preventing Escape from discarding a pending change.
- `899a43525d3` fix(web): keep credential deletion confirmation open while pending (#46872);
  `0bb92431e8c` fix(web): keep WebApp regenerate confirmation open during pending requests and
  failures (#47622).
- `131e174ab8e` fix(web): guard plugin uninstall dialog during requests and restore focus (#47626);
  `ec9cabd6c94` fix(web): protect pending MCP server configuration (#46828).

**Test case.** `web/app/components/app/access-point/__tests__/mcp-card.spec.tsx` › "shows a failed
rotation and allows retrying the same confirmation";
`web/app/components/app/access-point/__tests__/web-app-card.spec.tsx` › "keeps the regenerate
confirmation open on failure and closes after a successful retry";
`web/features/new-rag/documents/__tests__/reindex-confirm-dialog.browser.spec.tsx` › "starts one
reindex when confirm is pressed again while the dialog closes";
`web/features/new-rag/tidy/__tests__/page.spec.tsx` › "leaves a failure of a cancelled
confirmation in the dialog, not on the page".
`packages/dify-ui/src/button/__tests__/index.spec.tsx` › "retains focus and blocks repeated
activation while loading". `web/app/(auth)/device/_components/__tests__/authorize-account.browser.spec.tsx`
› "keeps focus on a pending action so a keyboard retry works after failure".
`web/app/components/snippet-list/__tests__/index.spec.tsx` ›
"announces request and retry failures through the real query lifecycle".
Gap: after the first error, press Enter on Retry and hold the second request.
The skeleton replaces the focused button. Reject again. A new button appears
but focus stays on the page body, so Enter makes no third request.
`web/app/components/datasets/create/step-one/__tests__/index.spec.tsx`
› "keeps a pending creation open until it succeeds".
Gap: submit name A and type B before the response. Success currently closes
the dialog and loses B. A duplicate-name error for A appears while B is visible.
Gap: in `web/app/components/base/features/new-feature-panel/annotation-reply/__tests__/index.spec.tsx`,
change the threshold from 0.8 to 0, then refresh usage to the quota
limit. Confirm remains enabled and closes the dialog without dispatching.
After capacity returns, reopening shows 0.8. With capacity throughout,
the request carries 0.
`web/app/components/datasets/documents/__tests__/delete-document.browser.spec.tsx`
› "retains focus while pending and leaves a failed deletion retryable".
Gap: repeat through the batch toolbar with one document selected. Escape
currently dismisses the pending confirmation. Even without Escape, a 503
closes it and leaves Confirm disabled on reopening. Clearing the selection
and selecting the same document again restores the action.
Gap: in `web/app/components/apps/__tests__/delete-app.browser.spec.tsx`,
hold the response and invoke Confirm twice before the next render. Count
the requests. Two synchronous clicks dispatch twice. Repeating after
loading appears dispatches nothing more. Repeat the synchronous check for
all three scopes in `web/__tests__/api-key-management.spec.tsx`.
Gap: "creates an all-knowledge key and requires acknowledgement of its secret"
presses Escape once from Copy. Open `CreatedApiKeyDialog` in a browser by click
and by keyboard, then press Escape from Copy and after Tab. With no acknowledgement,
the current dialog closes on the first Escape after a click or Tab and on the
second from Copy after keyboard entry. Also check that the saved action closes it.
`web/app/components/datasets/external-api/external-knowledge-api-card/__tests__/index.spec.tsx`
› "opens the confirmation while checking usage and ignores a result after Escape", "keeps
deletion pending in the dialog and prevents duplicate requests".
`web/app/components/header/account-setting/model-provider-page/model-auth/authorized/__tests__/index.spec.tsx`
› "allows dismissing the delete confirmation while credential activation is pending".
`web/app/components/header/account-setting/members-page/__tests__/index.spec.tsx` ›
"closes member details once a pending role save succeeds".
`web/app/components/header/account-setting/__tests__/update-setting-dialog.spec.tsx` ›
"keeps a failed save open for retry and blocks dismissal while pending".
`web/app/components/tools/edit-custom-collection-modal/__tests__/test-api-retry.browser.spec.tsx`
› "releases loading after a rejected preview and retries with the preserved form".
`web/app/components/tools/mcp/detail/__tests__/update-confirmation.browser.spec.tsx` ›
"refreshes the provider that completed updating when the parent selects another provider".
`web/app/components/workflow/nodes/human-input/components/delivery-method/__tests__/test-email-sender.spec.tsx`
› "prevents duplicate delivery while the test email request is pending".
Gap: hold the first response, cancel, reopen and send again. The same
dialog blocks another click once loading renders. A second opening
currently posts the same payload before the first request finishes.
Gap: switch the panel from A to B before confirming or while A is pending and then fails.
Both confirmation and retry currently send B without reopening the dialog.
`web/app/components/app/log/__tests__/list.spec.tsx` › "settles admin feedback
with the request outcome (success: %s)" and
`web/app/components/base/chat/chat/answer/__tests__/operation.spec.tsx` ›
"preserves the draft after a failed submission and retries successfully (admin: $admin)".
Gap: after the first click makes the feedback submit button busy, compare
Enter with `requestSubmit()`. Only the latter now repeats the callback.
`web/app/components/datasets/documents/create-from-pipeline/process-documents/__tests__/index.spec.tsx`
› “keeps processing disabled after parameters load while already running”.
Gap: use one text input. After Save disables both actions, press Enter
without changing the value. The form sends two processing requests.
Replaying them against the same upload creates two batches and queues
two jobs. Clicking the disabled button leaves one request.
Repeat with an existing document and change the input before pressing
Enter. The document count stays at one, but both requests enqueue work
and append execution logs. Check the job count and the inputs on reopen.
`web/app/components/tools/mcp/__tests__/mcp-server-submit.browser.spec.tsx` ›
"protects the submitted draft and allows retry after failure (edit=%s)".
`web/features/agent-v2/agent-editor/__tests__/page-build-session.spec.tsx` ›
“keeps the composer editable while resetting the session, then saves before forcing checkout and sending”.
Gap: hold the save open, repeat via click or Enter and settle the
checkout responses in both orders. Require one save, one checkout
and one stream. Enter currently duplicates both writes.
Gap: call `requestSubmit()` twice in the same turn. Both creation and update currently send
two requests. Also edit the description during a pending save. Success discards the new text
(DIFY-WEB-11).

### DIFY-UI-03 — A closing dialog keeps showing what it showed

**Rule.** The request a dialog renders MUST outlive `open=false` until the closing transition
has finished. Keep the root mounted and retain its payload through dismissal. Put session
state inside content that unmounts after the transition. Reset a parent mutation observer
when the session ends. If content stays mounted or a new request can arrive during exit,
defer the next opening until teardown or explicitly isolate its state. A new target MUST
NOT inherit consent from the previous one (DIFY-SEC-10). Do not render
`{open && <Content/>}` or clear the request in the close handler.
Keep view preferences outside the session. A dismissed picker MUST retire its
pending search and reopen with fresh filters. A controlled close request that the
owner declines MUST leave the active filters intact.
When a mode change makes an open picker unavailable, end that opening.
Recheck each action separately. A user may still be able to replace
a model after losing the ability to edit its settings.
Restoring editability MUST NOT reopen the picker without fresh user input.
If a preview freezes streaming content on open, export that session’s full drawing,
independent of zoom and later updates. Start a fresh snapshot on reopen.
Once dismissed, the outgoing dialog MUST stop accepting actions. A focused button
can still respond to Enter when pointer events are disabled.
If a route owns the entire dialog, verify that each dismissal leaves the route and document
the exception at the call site (DIFY-TEST-08).
A background job may outlive the dialog. Its completion can refresh the affected data,
but it MUST NOT close or reset a later opening. Match the opening that started the job.
Checking whether the dialog is currently open cannot identify that session.
A lookup for the same item in a new opening can supersede an earlier
lookup. Discard the older reply before storing any details that a
later action or a future opening will reuse (DIFY-WEB-14).
Selections within one opening can also supersede each other. Submit a file only when
the content of the current selection is ready (DIFY-WEB-14).
When a second dialog replaces the first, cancellation MUST restore
the first step or tell its owner the flow has ended. Reopen using the
original trigger without resetting the owner in the test.

**Why.** Clearing on close empties the popup while it is still animating out: title and body
vanish or switch variant for a few frames, focus cannot return to the trigger, and a pending
mutation's state leaks into the next opening.

**Evidence.**

- `1bbb604d320` fix(web): make human input button style selector accessible (#42747)
  disabled the style choices in read-only mode. The parent still masks the open
  flag with `!readonly` and ignores close requests while read-only.
  `594c21d98c9` fix(web): split model selection and settings actions (#38797)
  — gave the two controls separate triggers. Disabling a trigger leaves
  already open settings interactive.
- `762dc5e8a62` fix(web): open embedded recommend banner plugins in the detail dialog
  (#41828) opened a summary immediately and filled in the package version later.
  The card retains this version across openings.
- `5f16a632706` fix(web): align dialog mutation cleanup with session lifetime (#44623);
  `09ec59c7b80` fix(web): align dialog lifecycles across accounts, knowledge, apps, skills, and
  workflows (#46487); `cfe6367531f` fix(web): preserve tool deletion confirmation lifecycle
  (#46848); `68d0cffd004` fix(web): preserve permission set deletion confirmation (#46903).
- `30bcccd720d` fix(web): reset agent strategy search when the picker closes (#47865)
  — moved the search and its timer into the popup while the selector retained the view.
- `bbfac7a93b6` refactor(web): migrate Mermaid diagrams to Pele (#44293) — captured the
  preview source on mount and exported the drawing before viewport transforms.
  `15ed349b1d2` refactor(web): simplify Mermaid preview layout and interactions (#44335)
  placed the actions beside the drawing. The popup blocks pointer events during exit.
- `2c31d9709a5` refactor(web): own list item dialogs at the list (#47100) — moved the
  export checkbox into the alert's content. The handle can report closed while that
  content is still mounted.
- `b4ec32a0083` fix(web): eliminate always-open overlay suppressions across Base UI dialogs and
  drawers (#47667) — kept the Snippet importer mounted and invalidated its request
  identity on close. The knowledge creation page documents its route-owned dialog inline.
- `5613273ee01` fix(web): eliminate all eslint-react/set-state-in-effect suppressions
  (#47675) — moved the CSV selection into the dialog content while annotation import
  polling continued outside it.
- `aeb882288dd` — `web/features/new-rag/tidy/confirmation.ts` ("The request stays after the dialog
  closes: the popup is still on screen while it animates out").
- `packages/dify-ui-docs/content/guides/overlays/index.mdx`.

**Test case.** Lint rule `dify/no-always-open-overlay` (`packages/tooling/lint/react.ts`).
`web/app/components/rag-pipeline/components/__tests__/update-dsl-modal.spec.tsx`
› "closes the version mismatch dialog on Cancel without confirming the import".
Gap: cancel and open the importer again through the workflow store.
Both dialogs disappear but the store still holds the open flag. Setting
it to true again opens neither dialog.
`web/app/components/workflow/nodes/_base/components/__tests__/agent-strategy-selector.spec.tsx`
› "does not search the marketplace when the picker closes before the search settles",
"keeps the chosen view across openings".
`web/app/components/workflow/block-selector/__tests__/index.spec.tsx`
› "preserves the current popup session until a controlled close actually unmounts it".
`web/app/components/workflow/block-selector/__tests__/tabs.spec.tsx`
› "keeps search state independent for each tab during the popup session".
`web/app/components/workflow/nodes/human-input/components/__tests__/button-style-dropdown.browser.spec.tsx`
› "keeps the keyboard-selected style after closing and reopening the picker".
Gap: keep the same action row mounted. Open the picker, switch to read-only,
wait for the group to disappear, then restore editing. The group currently
reappears. Pressing Escape before the change leaves it closed.
`web/app/components/header/account-setting/model-provider-page/model-parameter-modal/__tests__/index.spec.tsx`
› "should disable model settings for an incompatible model without disabling selection".
Gap: open settings first, then change the predicate to exclude this model.
The trigger disables but switching off Temperature still emits a change.
`web/features/new-rag/tidy/__tests__/page.browser.spec.tsx` › "keeps showing what was
asked while the dialog animates out";
`web/app/components/tools/provider/__tests__/delete-confirmation.browser.spec.tsx`.
`web/features/new-rag/create/__tests__/page.spec.tsx` › "renders the approved creation modal
and exposes both dismiss actions".
`web/app/components/snippets/__tests__/import-snippet-dsl-dialog.browser.spec.tsx` ›
"ignores late pending import responses after the dialog is dismissed or reopened" (DIFY-TEST-04).
`web/app/components/base/markdown-blocks/mermaid-diagram/__tests__/diagram.browser.spec.tsx`
› "keeps the preview snapshot through streaming updates and reads the latest source on reopen".
`web/app/components/base/markdown-blocks/mermaid-diagram/__tests__/export.browser.spec.tsx`
› "downloads the complete themed drawing independently of the preview zoom".
Gap: enable animations, download, press Escape and then Enter during exit. The focused
button currently exports the dismissed drawing again. After exit Enter reopens the preview.
Gap: extend `web/app/components/apps/__tests__/app-card.spec.tsx` › "keeps the open secret
export confirmation on its app when another export check finishes" in Browser Mode with
animations enabled. Delay A's check, select the checkbox for B and cancel B. Resolve A
during B's exit. The current dialog shows A's entries with B's checkbox still selected.
After B unmounts, A starts unchecked.
Gap: select A, remove it and select B in the same importer. Submitting while both reads
are pending currently sends an empty string. Completing B before A leaves B visible but submits A’s text.
`web/app/components/app/annotation/header-opts/__tests__/index.spec.tsx` › "keeps polling
and calls onAdded after dismissing the bulk import modal while processing".
Gap: dismiss import A, reopen and select B before A completes. Completion should refresh
once and leave B selected. The current visibility check closes the second dialog.

`web/app/components/plugins/marketplace/home/__tests__/home-trending.browser.spec.tsx`
› "opens and closes embedded plugin and template details through their real cards".
Gap: open the same plugin twice, return version 2 to the second opening
and then version 1 to the first. Check the identifier the dialog receives
now and on a third opening. Both currently revert to version 1.

### DIFY-UI-04 — Restore focus on dismissal and hand it to the next dialog when one opens

**Rule.** Let the popup choose initial focus for the entry path. Give it a reference to
the intended control and a fallback when that step is skipped. A reusable child MUST
NOT take focus back merely because it mounted.
An unsolicited, non-modal hint leaves existing focus alone. On explicit reopening,
focus its intended control. Check where Escape leaves focus on both paths.
On entry to a page, focus a text field only if focus is still unclaimed
in its own document and doing so will not summon a touch keyboard.
When switching modes, keep the switch mounted. If the available modes
change, recheck the selected mode before removing the switch.
If an action opens another dialog or menu, the closing one MUST leave focus in the
destination, even after its exit animation. Otherwise restore focus to the trigger. If the
trigger is gone or the successful action will remove it, move focus to a stable neighbour
such as the next row, the list container or the create button for an empty list.
If the last item also removes the list trigger, choose a target outside that list. Never leave
focus on `<body>` or wait for a refetch to move it. Preserve scroll when the
new target remains visible. Reordering can move a connected neighbour outside the
viewport. Choose a visible alternative or reveal the target before resuming.
For asynchronous actions, recheck focus
after the DOM update. If the user moved to another control, leave focus there. Keep focus on
a control while its content updates (clearing a value, typing in a search box).
If sibling popups share a pending read, track which trigger still wants to open.
Activating another trigger supersedes the first request to open. Only that
last popup should appear and receive focus when the data arrives.
In a virtual list, scrolling alone MUST preserve the focus target. When each
row has its own Tab stop, keep the previous and next focusable controls reachable
in logical order. Keeping only the active row can skip the unmounted gap.
When navigation stays in place or a sidebar folds, keep the focused control mounted
or transfer focus to its replacement. A matching accessible name alone cannot do this.
When collapsing a list removes its focused control, verify the replacement
is visible, focused and usable with the pointer elsewhere. If its visibility
depends on focus within a group, focus the group first when necessary.
Treat a picker and its nested popups as one focus boundary, including content rendered
through a portal. Cancel pending dismissal when focus returns or moves within the picker.
Crossing a focus guard owned by the popup is still internal. Defer blur validation
until focus actually leaves. A timer can run before the frame that restores focus.
An insertion control must preserve the editor selection until the command runs. Observe
outside focus as soon as the picker opens, including a move in the same interaction.
Test dismissal both while the editor retains focus and after the user moves
to the picker's search field. Resume typing at the saved insertion point.
Restoring a selection MUST NOT reopen its dismissed popup. Suppress that
occurrence only. A second link can have the same URL.
Refreshing an editor's metadata MUST NOT restore an old DOM selection or add an
undo step. After focus moves away, the next paste should use the new configuration.
For independently dismissible nested surfaces, one Escape closes only the innermost one
and returns focus within its parent. Let the owning primitive handle that key.
If choosing an item closes both surfaces, the inner popup MUST NOT
restore focus to a disappearing menu item. Check cancellation and
completion separately, including which shortcuts the parent receives.
When it requests instant dismissal, the exit style MUST allow immediate focus
restoration even after the opening animation has finished.

**Why.** Losing focus sends keyboard users back to the top of the page. A delayed focus
reset can pull them out of the dialog they just opened.

**Evidence.**

- `44dac4a90d5` fix(web): preserve web apps navigation focus and disclosure
  semantics (#42113) kept the focused row and both neighbours mounted,
  skipping separators. The inline list has since become a link.
- `47b6712a378` fix(plugins): align provider overlays and background update feedback
  (#44284) delayed opening until a shared provider read settled. Each card
  kept its own request to open.
- `4c2f022bb28` fix(web): improve a11y of tool integrations (#42898)
  focused the grid card before moving focus to its model list button on collapse.
- `06f58809f23` fix(web): restore focus after closing overlays (#42068)
  tracked the dismissed Lexical node until selection moved or the user reopened it.
- `7dab88771df` fix(web): polish Human Input channel setup and prompt variable
  editing (#46481) accepted keyboard selection from the editor and the picker
  search. Its Escape test kept focus in the editor throughout.
- `853ca772c59` fix(ui): trap focus within date and time pickers (#44772) —
  excluded the popup's own focus guards from field blur handling during Tab wrap.
- `dec16582004` fix(workflow): preserve change node menu semantics and focus
  (#42568) kept the menu item mounted while the block picker was open and
  suppressed focus return to that item when the selection closed both.
- `e1bca6369bd` fix(web): focus auth fields on arrival and keep auth switches
  keyboard reachable (#45640) checked the field's document and pointer type,
  and kept one button mounted across both forms.
- `70f00048dda` fix(web): keep the knowledge view switcher mounted across view changes
  (#45310) distinguished the first-visit guide from an explicit request for help.
- `2c206d2792d` fix(web): delegate overlay initial focus to popup owners (#42121) —
  moved focus from fields to the dialog or popover's opening policy. A new GitHub
  installation starts with a URL. An update starts at release selection.
- `12ab116fffd` fix(web): preserve focus and align deletion dialog lifecycles (#44743)
  — captured candidate controls in sibling order before removal and selected a connected
  one on success. A refresh can also remove the opener before cancellation.
  `5c510d07374` fix(web): restore list focus after app and agent deletion (#44736)
  kept the source section and focused a surviving card with `preventScroll`.
- `448e378fc03` fix(dify-ui): honor instant popup transitions (#39572) — suppressed
  the shared popup transition when the primitive marks a dismissal as instant.
- `65cc7250fb9` fix(web): restore default account menu focus handling (#46702) — removed
  delayed refocusing based on how the menu opened. Escape restores visible focus to the trigger,
  while opening Preferences leaves focus inside the new dialog.
- `6ec4738a73c` fix(web): restore row focus after deleting resource access tokens (#46908);
  `fd8d0440424` fix(web): restore list focus after deleting an IP policy (#46819);
  `c213c714723` fix(web): return IP policy dialog focus without waiting for the list (#46816).
  The opener may still be connected when deletion succeeds or the first item replaces an
  empty list. Choose the fallback from the operation outcome before the row disappears.
  `0bd950fd01e` fix(ui): align menu semantics and focus behavior (#43325) made
  install tasks keyboard accessible. The test kept the task trigger mounted after clearing.
- `6f3fcf22768` fix(prompt-editor): fix unexpected blur effect in prompt editor (#34069)
  — scoped delayed dismissal to the menu instead of sending Escape to the editor.
  `0ca339103f4` fix: var reference picker can not choose sub vars (#35732) — included
  the child field popup in that boundary.
- `fef28097cc0` fix: preserve agent task editor focus when inserting commands (#41166) —
  prevented a toolbar press from taking focus before insertion. `8778c6b985d` fix(web): close
  agent slash menu on immediate focus exit (#42867) — installed dismissal listeners during
  layout so an immediate focus change would reach them.
- `34d9694351c` fix(web): preserve prompt editor focus during variable transform
  refresh (#44791) — re-registering a Lexical transform marks existing text dirty.
  The registration update now skips DOM selection.
- `af351b17232` fix: ensure the modal closed by level (#24984) — tried to isolate Escape
  with a document capture listener in model settings. Such a listener can intercept a child
  picker's Escape. The current credential dialog delegates dismissal to Dify UI.
- `be31456aec4` fix(web): stabilize voice input focus restore and agent workspace test (#45169)
  — checked active focus after closing the recorder, before moving the caret to new text.
- `44564a1dec7` fix(web): preserve primary navigation across console routes (#44633)
  removed the route-specific wrapper that remounted the sidebar and disabled the
  router’s scroll handling for primary links.
- `07152b0383d` fix: retain model selector focus after clearing defaults (#44399);
  `4fdf900f2a0` fix(web): keep marketplace catalog focus when the header slot hides on resize
  (#47097).
- `e1c2a42e0d3` introduced batched prompt edits (#48581). A pending edit could move focus
  from the variable search field to the page while the user was typing.

**Test case.**
`web/app/components/base/prompt-editor/__tests__/focus.browser.spec.tsx` ›
"uses updated configuration for paste without stealing focus or adding undo steps",
"enables workflow variables on an existing editor without taking focus from the activating control".
`web/app/components/auth-shell/__tests__/focus-on-arrival.spec.ts` › "leaves focus
where the user already moved it", "does not open the on-screen keyboard on touch devices".
The latter checks that a coarse pointer prevents automatic focus.
`web/features/new-rag/list/__tests__/knowledge-view-switcher.browser.spec.tsx` ›
"keeps existing focus for the automatic guide and focuses Got it when explicitly reopened".
Gap: press Escape from the preceding button and then from Got it on reopening.
Only the second close should return focus to Help.
`web/app/(webapp)/webapp-signin/__tests__/normal-form.browser.spec.tsx` ›
"switches the real password and verification-code forms without losing trigger focus".
Gap: switch to email code, then update the feature query to allow only passwords.
The switch disappears but the code form remains.
`web/app/components/header/account-setting/model-provider-page/provider-added-card/__tests__/focus.browser.spec.tsx`
› "restores visible keyboard focus to the grid action after its model list disappears
without hovering the card".
`web/app/components/base/prompt-editor/__tests__/variable-picker.browser.spec.tsx`
› "allows normal Enter editing after dismissing the brace picker",
"keeps the brace picker search field usable for filtering and submission".
Gap: type `{`, focus the search field, press Escape and type `x`. Focus falls
to the document body and the editor value stays `{`. Repeat without moving
focus into search. The editor receives `x`.
`web/app/components/workflow/note-node/note-editor/plugins/link-editor-plugin/__tests__/focus.browser.spec.tsx`
› "dismisses the entire link popup with Escape from the URL input until explicitly reopened",
"opens a different link with the same URL after dismissing the first".
`web/app/components/workflow/node-actions-menu/__tests__/details.spec.tsx`
› "keeps the menu after Escape and closes both surfaces after changing a node".
The test checks focus after Escape and closure after selection. Also verify
the final focus target after the replacement renders.
`web/app/components/main-nav/__tests__/layout.spec.tsx` › "preserves navigation focus from $from to $to".
`web/app/components/main-nav/__tests__/nav-link.browser.spec.tsx` › "prefetches remembered route
queries on focus and navigates without scroll or focus loss".
`web/app/components/app-sidebar/__tests__/app-detail-top.browser.spec.tsx` › "collapses and
expands without dropping keyboard focus" (expected failure). Gap: use Tab and Enter to
collapse, then Space to expand. Each change currently replaces the toggle and drops
focus to `body`. Check focus before sending another key or clicking the new button.
`web/app/components/plugins/plugin-auth/__tests__/plugin-auth-in-agent.browser.spec.tsx`
› "keeps focus on the agent credential trigger after selecting a named key" currently
asserts the known failure. Gap: select a key with Enter or a click and wait for the
credential refetch. The replacement button is visible but focus is on `body`.
`web/app/components/header/account-setting/model-provider-page/provider-added-card/model-auth-dropdown/__tests__/index.spec.tsx`
› "shares the provider detail response across cards without opening a loading popup"
opens one at a time. Gap: click both list cards before resolving the shared read.
In Chromium, top then bottom opens two popups. Bottom then top leaves only the
bottom one open. Check the expanded trigger and where Escape restores focus.
`web/app/components/header/account-setting/resource-access-token-page/__tests__/delete-token.browser.spec.tsx`
› "returns focus to the opener on cancel and to the next row on successful deletion".
`web/app/components/plugins/plugin-page/plugin-tasks/installation-task-clearing.browser.spec.tsx`
› "clears a completed plugin installation task using the keyboard and returns focus to
installation status". Gap: clear the last task in the integrations sidebar. With another
task in the refreshed response the status trigger receives focus. With an empty response
the trigger disappears and focus lands on `body`. Check the adjacent Install button
and preserve any intervening user focus change.
`web/app/components/plugins/install-plugin/install-from-github/__tests__/index.spec.tsx`
› "submits the URL with Enter, installs the selected release, and waits for asynchronous
completion handling". Gap: repeat in update mode without the URL field and check focus
inside the dialog before clicking a version. Check touch opening separately.
`web/features/new-rag/list/__tests__/delete-knowledge-space.browser.spec.tsx` › "returns focus to
the menu button on cancellation";
`web/features/new-rag/tidy/__tests__/page.browser.spec.tsx` › "keeps focus on the review queue
after processing removes the evidence button".
`web/app/components/header/account-setting/ip-policies-page/__tests__/index.browser.spec.tsx` ›
"confirms using the latest policy details and focuses the list after deleting the row".
`web/app/components/base/chat/chat/chat-input-area/__tests__/index.spec.tsx` ›
"should preserve focus when the user moves elsewhere during transcription".
`web/app/components/header/account-menu/__tests__/focus.browser.spec.tsx` › "keeps focus in
Preferences after the account menu finishes closing", "keeps visible focus after opening with
%s and dismissing with Escape".
`packages/dify-ui/src/date-time/__tests__/field.spec.tsx` › "validates on leaving the
complete picker, not when focus enters its portalled draft" holds the restoration
frame while blur timers run, then checks one validation with the committed value on exit.
`web/app/components/base/prompt-editor/plugins/component-picker-block/__tests__/index.spec.tsx`
› "does not hide the menu when focus moves into a variable child popup", "cancels the blur-sm
timer when focus arrives before the 200ms timeout".
`web/app/components/workflow/nodes/agent-v2/__tests__/panel.spec.tsx` › "opens real insertion
choices from the task toolbar".
`web/app/components/base/prompt-editor/plugins/shortcuts-popup-plugin/__tests__/index.browser.spec.tsx`
› "keeps a real nested portal open until its own Escape and returns to the editor after popup
Escape".
`packages/dify-ui/src/popover/__tests__/index.spec.tsx` › "should restore focus without
waiting for an instant close transition".
Gap: finish the opening animations before pressing Escape and assert prompt focus
return. With the instant style removed, reversing a just-started transition can still
pass the existing test, while closing a fully open popup waits for the long exit.
`web/features/new-rag/documents/detail/__tests__/page.spec.tsx` › "keeps virtual tree focus stable across Home and End and exposes sibling positions" uses a single Tab stop.
Gap: in `web/app/components/base/notion-page-selector/page-selector/virtual-page-list.tsx`,
focus checkbox 0 in 80 top-level rows without previews. Scroll down 1000px and
press Tab. Chromium loses focus to `body` and then reaches 29. Keeping just row
0 mounted still reaches 29. Keeping row 1 too restores the next step.
Gap: cancel after the roster refresh removes the target in the DIFY-UI-01 Agent example.
Expect the surviving neighbour or roster to take focus. Focus currently falls to `body`.
`web/features/agent-v2/__tests__/delete-agent.browser.spec.tsx` › "focuses the next card without moving the roster scroll position".
Gap: after deleting agent 15, move agent 16 to the end of the refreshed list.
It keeps focus below the viewport. Check its position as well as the scroll anchor.
Gap: open the Agent slash menu and immediately focus an outside button without a pointer
press. Assert the menu closes and the button keeps focus. The outside-click test in
`web/features/agent-v2/agent-editor/__tests__/agent-prompt-editor.spec.tsx` can pass on
`pointerdown` alone.

### DIFY-UI-05 — Protect drafts from backdrop presses and submit through one form handler

**Rule.** A dialog MUST set `disablePointerDismissal` if an accidental close would lose a draft
that takes work to recreate. Keep the default for quick choices and short, easily repeated
entries. Keep Cancel and Escape available unless the pending action requires a guard (DIFY-UI-02).
When Escape dismisses a form as cancellation, apply the same draft policy as Cancel.
Check what reopens, including when the owner of the draft stays mounted.
When a nested picker has its own confirmation, keep previews local. Confirming
updates the parent draft once. Cancelling a later pick MUST preserve that draft,
even when the original record still has a different value.
When a list editor reuses its input to correct an earlier entry, preserve
any draft already in that input. Verify the identities sent after correction.
Two different recipient sets can have the same count.
Use a real form (Dify UI `Form` or a native `<form>`)
with visible labels, named fields and a primary button of `type="submit"`. Route Enter and
button activation through the same submit handler. While a picker is open, Enter belongs
to the picker, even for a search with no results. Verify this with the parent
submit button enabled and a valid draft already selected. For actions that neither submit nor reset
a form, use `type="button"` (the Dify UI default). Test reusable actions
before the submit button in a real form. Press Enter in a text field with
the first action enabled and disabled. Verify which action ran and which
button submitted the form. A click can change state without submitting.
Press Enter on the secondary action itself. A form-wide key handler
can submit after the button already acted. A delayed `preventDefault`
cannot cancel native activation.
Preserve natural tab order, including links
between fields. Invalid input MUST stop submission before any write. Associate errors with the
fields and focus the first visible invalid input in the submitting form's
field order. For an empty required list, describe the error on its Add
control and focus that control. Keep validation errors out of toasts.
Keep a server field error visible when the user opens its picker or edits an
unrelated field. Clear it when the rejected value changes, including by removal.
For related controls, give the group a shared legend and each input
or action its own accessible name. Associate a visible field label with
its control so clicking the label focuses or toggles that control.
Label popup option groups separately. With the popup open, verify the group name
and the trigger name independently. A misplaced field label can rename the trigger.
Track the invalid field independently of its display label. A legacy field with an
empty label still blocks submission. Use its key to identify it in the error.
Validate equivalent stored and edited values by the same rules. Opening an existing
object and retyping its displayed JSON MUST yield the same validation result (DIFY-ARCH-12).
For text limits, agree on the counting unit across the counter, submit handler and API.
Exercise the boundary with characters outside the basic multilingual plane (DIFY-EXT-10).
For multiline fields, check the aggregate value after joining the lines,
including separators. Limits on each line and the number of lines do
not guarantee that the final value fits. A cutoff MUST leave complete
Unicode characters. Validate the actual submission with the receiving
validator at the limit and one unit above it.
For generated forms, use the same supported field definitions for rendering and submission.
Distinguish an explicit hidden field from a disabled or unsupported field. Verify required
constraints from the original markup through the parser to the submit handler.
Check required values through the normal submit path. A required
yes/no choice accepts either answer. A required multi-select needs
at least one selection. Reading draft values with validation disabled
cannot establish either property.
For editable fields that support autofill, validate and submit the same current form values.
Filling or replacing a value can leave the last input event unchanged. Keep the submit
action available in that case and preserve both fields when revealing a password.
Distinguish account sign-in from third-party secrets. Use `PasswordField` for the Dify
account password and `SecretInput` or its shared props for masked API keys and provider
credentials. Autocomplete hints cannot guarantee what a password manager will do.

Decide separately whether a panel blocks the list behind it and whether outside presses
close it. A persistent inspector lets users select another row without dismissing the panel.
A nested modal MUST block pointer input to both the inspector and the list.
Isolate the application root and let
Dify UI order ordinary overlays by their portal order in `body`. Fix the portal placement if
a parent stays clickable. Never add a call-site `z-index` or force a backdrop to intercept
clicks. A portal mounted inside an application panel can stack locally against its siblings.

**Why.** A stray click outside the dialog discards a half-written draft, and Enter in a field
does nothing because the button is a click handler outside a form.

**Evidence.**

- `0bc4da38fc8` feat: add debounced enter key submission to install
  form (#15445) (#15542) handled Enter from the password visibility
  button too. #30631 moved submission to a native submit button.
- `web/AGENTS.md` › Package Contracts ("Give save and submit flows a real form boundary with
  visible labels and accessible errors"), `packages/dify-ui-docs/content/guides/forms/index.mdx`.
- `a26318a1a1a` chore(web): add explicit button types in plugin detail
  and auth surfaces (#48176) kept log expansion separate from submission.
  `d194326e104` chore(web): add explicit button types in carousel and provider
  fixtures (#48177) did the same for navigation.
- `93b7a810711` fix(dify-ui): align form label guidance (#36510) —
  separated `SelectLabel` from `SelectGroupLabel` and named both the number input
  and slider in compound fields.
- `3552815c894` fix(web): separate app dialog group and control labels
  (#44261) — named the group, icon picker and text field separately.
  Clicking the description label now focuses its textarea.
  `1a415d1e02f` fix(web): correct form labels, validation feedback, and keyboard
  navigation (#42096) scoped focus to the submitting form and gave an empty
  option list a focusable action.
- `753e5f15002` Fix/application configuration preview style (#597) — added the field
  name to required-value errors but also used its truthiness to decide whether to block.
- `8129b04143e` fix(web): enable JSON_OBJECT type support in console UI (#30412) — kept
  the entire schema and checked its root type when supplied as text. The same schema
  received as a decoded object skips this check.
- `4fb3210f9a1` fix: validate conversation variable description length to prevent
  varchar(255) truncation error (#33038) — checked 255 in both the dialog and factory.
  JavaScript counts UTF-16 code units here and Python counts Unicode code points.
- `2fd702a3191` Fix: password check in page of install (#3978) — the validator displayed
  an error but continued into setup. Returning failure stopped the write.
- `75bbb616ea2` refactor: replace react markdown with streamdown (#32971) — the form
  renderer checks supported input types while the serializer iterates every named input.
  The parser also determines which validation attributes reach the renderer.
- `f1b8e7f08bd` fix(web): keep draft dialogs open on backdrop press (#46778) — based outside
  dismissal on the cost of losing the draft.
- `fe86fa31ecb` fix: normalize app icon picker dialog state (#36621) — stopped
  restoring the original icon on dismissal. `bbaaaf980fa` fix(web): align icon
  picker with updated design (#42636) recorded recent choices only on confirmation.
- `ff956cb546d` Fix/retrieval setting weight default value (#9622) — restored saved retrieval
  settings on Cancel. The Escape path still closes without restoring the saved values.
- `1ccba85c91e` fix: modal z-index and cleanup (#4978) centralized a fixed stacking level.
  `0d580fddf7d` fix(dify-ui): let portal order stack overlays so nested modals block clicks
  (#44214) removed it. Even a shared positive `z-index` can lift an earlier popup above the
  later modal's pointer guard. See `packages/dify-ui-docs/content/guides/overlays/index.mdx`.
- `48dfbd60d69` fix: polish tool provider selection and detail drawer (#37940) and
  `5a5b9c6fec1` fix(web): make plugin detail drawer non-modal (#41473) — kept outside
  dismissal disabled, removed the backdrop and restricted pointer handling to the popup.
- `3cf5c1853de` Fix: default button behavior (#2609) — replaced the button with a clickable
  `div`. `51d34f5936a` fix: button component will refresh page (#5420) — defaulted the native
  button's type while allowing a submit override, preserving keyboard interaction.
- `323654afe28` fix: align member invitation flow and API contracts (#38856)
  included an uncommitted address in the submitted list. Editing an invalid
  address still reuses that input and replaces its draft.
- `509a8b14520` fix: align member invitation state and errors (#38885) mapped
  role and quota errors to different fields. Opening the role picker had
  dismissed an error without changing the role.
- `a6a6c03f854` fix(web): standardize the invitation account setup form (#46730) — moved
  timezone search into the shared picker, separate from invitation submission.
  `691b7929b13` fix(web): improve member role selection and pending saves (#44646)
  isolated Enter on a highlighted role. The form can still submit without a match.
- `415e999cef3` refactor(web): migrate console reset password inputs (#41632)
  and `de3f3714ae0` refactor(web): migrate webapp reset password inputs (#41633)
  added identical one-time code hints but kept click handlers. #45599 moved
  the console check to form submission.
- `908f6ada4e4` fix(web): restore webapp password form submission (#40222) — replaced separate
  key and click handlers with native submission and removed positive tab indices that skipped
  the password recovery link.
- `c507e0f623f` fix(web): handle autofilled Web App login credentials (#44474) — used the
  link as the initial email and read both fields at submission. The previous button
  depended on change events that autofill could skip.
- `84d09b8b8a8` fix: API key input uses password type and no autocomplete (#24864)
  checked that an attribute was absent. `f7390acfd6f` fix(web): keep third-party secret
  fields out of the account password autofill (#47884) separated the two field contracts.

**Test case.** Gap: place `web/app/components/base/carousel/index.tsx`
before Save. Enter on the first slide should submit through Save even though
Previous is disabled. Next should move without submitting. Enter on the second
slide should submit through Save without moving back.
`web/app/components/app-sidebar/app-info/__tests__/app-info-dialogs.spec.tsx` ›
"keeps the edit draft after an outside press and still allows explicit cancellation".
`web/app/components/base/icon-picker/__tests__/ownership.browser.spec.tsx` ›
"confirms and dismisses only the nested picker inside a dialog".
Gap: check the recent list too. Cancel writes nothing. Confirm attempts one update.
A failed history write must still let the parent receive the selection without submitting
its form (DIFY-WEB-09).
`web/app/components/app/configuration/debug/__tests__/index.spec.tsx` ›
"validates a required completion input and sends the corrected value".
Gap: in `web/app/components/base/form/components/base/__tests__/base-form.browser.spec.tsx`
› "preserves false and zero schema defaults in submitted values", make
the fields required and call `getFormValues({})`. Zero passes. Both an
initial and a manually selected False currently fail. A required checkbox
group accepts an empty array. See DIFY-WEB-04 for subscription edits.
Gap: set the required text variable's label to `""` and leave its value unset.
`BasicVariablesConfigManager` accepts the label. Debug sends empty inputs.
`web/app/components/share/text-generation/result/result-request.ts` also allows
submission when the next required variable has a name and is missing too.
`web/app/components/app/configuration/config-var/config-modal/__tests__/index.spec.tsx` ›
"should associate option errors and focus an action or input",
"should validate the current JSON draft and associate the error with the editor group".
Gap: use a number-root schema on an object field. Save accepts the stored object but
rejects both its stored text and the same text pasted over the original.
`web/app/components/base/form/components/base/__tests__/validation-accessibility.browser.spec.tsx`
› "focuses the invalid field in the submitting form and associates the error until corrected".
Gap: the same test expects a second copy in a toast after the field is valid.
Assert the field error clears without leaving a stale notification.
`web/app/components/workflow/panel/chat-variable-panel/components/__tests__/use-variable-modal-state.spec.ts`
› "should notify and stop saving when description exceeds the limit".
`api/tests/unit_tests/factories/test_variable_factory.py` ›
`test_conversation_variable_description_cannot_exceed_255_chars`.
Gap: in `web/app/components/base/features/new-feature-panel/moderation/__tests__/moderation-setting-modal.spec.tsx`
› "should handle keyword truncation to 100 chars per line and 100 lines",
pass the published settings to
`api/core/app/app_config/common/sensitive_word_avoidance/manager.py`.
The expected 100 full lines include 99 separators. The 10,099 characters
exceed the keyword validator's 10,000 limit. Also paste 99 ASCII characters
and U+1F30D on one line. The editor keeps only the first surrogate.
Gap: append one U+1FAB7 to 253 and then 254 ASCII characters. Both layers accept the
first description. The factory also accepts the second while the dialog rejects it.
`web/app/components/app/deploy/__tests__/index.spec.tsx` › "keeps deployment configuration and
entered values open after an outside press".
`web/app/(auth)/reset-password/check-code/__tests__/page.browser.spec.tsx`
› "focuses the one-time code field and submits the native form with Enter".
Gap: run the same check on `web/app/(webapp)/webapp-reset-password/check-code/page.tsx`.
With a six-digit value starting in zero, Enter currently sends no request.
Clicking Verify sends one and preserves the zero.
`web/app/(webapp)/webapp-signin/_components/__tests__/mail-and-password-auth.spec.tsx` ›
"submits from the password field through the native form", "submits native autofill values
without input events", "preserves native autofilled values when toggling password visibility".
`web/app/(auth)/signin/invite-settings/__tests__/page.browser.spec.tsx` ›
"keeps Enter in the timezone search until focus returns to the form".
`web/app/components/header/account-setting/__tests__/workspace-role-picker.spec.tsx`
› "keeps keyboard focus in the input and selects a role without submitting (multiple=%s)".
Gap: in the member menu, select a second role and type an unmatched query.
Enter currently sends one role update in both single and multiple modes.
With a highlighted option it changes the selection without a request.
`web/app/components/base/markdown-blocks/__tests__/form.browser.spec.tsx` ›
"blocks chat submission for a cleared required picker and sends the confirmed civil date".
Gap: supply the same required date via `Markdown`. Clearing it currently sends `{}`.
Submit a form containing hidden, disabled and unsupported range inputs. Only the hidden
value belongs in the output. The range currently adds its default despite having no control.
Gap: in `web/app/(auth)/signin/__tests__/normal-form.browser.spec.tsx`, set both inputs'
DOM values without firing input events. Repeat after typing different values first.
Check the submitted request. Console sign-in currently sends the empty or previous pair.
`web/app/components/base/secret-input/__tests__/index.browser.spec.tsx` › "keeps a labeled
secret masked and out of password managers" checks the DOM hints and the submitted value.
It does not run a password manager.
`web/app/(auth)/install/installForm.spec.tsx` › "should enforce the password requirements
before submission", "should reveal and hide the password with an accessible action".
Gap: fill valid fields. Press Enter on password visibility in a
browser. Verify the visibility change and zero setup attempts after
timers drain. Enter in a field must submit once.
`web/app/components/header/account-setting/members-page/invite-modal/__tests__/index.spec.tsx`
› "keeps a role server error visible when the user only opens the selector",
"should clear an email server error when a recipient is removed before retrying".
Change the other field first and check the original error stays visible.
Gap: paste a valid and an invalid recipient, then type a third valid address.
Correct the invalid entry and submit. The third address is missing from the
request unless committed first with Enter. Removing the invalid entry preserves it.
`packages/dify-ui/src/button/__tests__/index.spec.tsx` › "allows type override to submit",
"does not implicitly submit a form through a loading submit button".
`packages/dify-ui/src/popover/__tests__/index.spec.tsx` › "places the backdrop above a parent
menu and below the interactive popup".
`web/app/components/app/configuration/dataset-config/params-config/__tests__/index.spec.tsx`
› "should discard changes when cancel is clicked". Gap: change Top K from 4 to 5 and reopen
after each exit. Cancel restores 4. Escape currently reopens at 5, the same as Save.
Gap: nest a small `DialogContent` inside a larger one without forcing a backdrop. Hit test
an exposed parent button with `document.elementFromPoint`. The button must stay blocked while
an input in the child remains usable. In the provider and plugin lists, verify a second
row is clickable with details open, blocked during modal editing or confirmation, and
clickable again when the child closes.

`web/app/components/app-sidebar/app-info/__tests__/app-info-dialogs.spec.tsx`
› "separates the %s app name and icon within their named group".
`packages/dify-ui/src/select/__tests__/index.spec.tsx` ›
"should render a group label without replacing the trigger name".
Using `SelectLabel` for the group changes the trigger from “city select” to
“Popular cities”. With a separate field label, the trigger keeps its name
but the group still loses its own.
`web/app/components/app/create-app-modal/__tests__/index.browser.spec.tsx`
› "labels the name and description independently and focuses the description from its label".

### DIFY-UI-06 — Split a component by responsibility; the opener owns its dialog

**Rule.** A route or page component composes; it does not fetch, group, decide and render in one
file. Split into data hooks (one per surface), pure logic modules, registries, one component per
item type and one dialog component per variant. A file that needs a second responsibility is
split in the change that adds it. A dialog is owned by the feature (or the list) that opens it,
not registered in a global provider, and a list mounts one dialog for the selected item rather
than a dialog and its mutation per row. If the list and detail views remain mounted together,
only one of them may respond to a given open request. Closing the owner or switching its
target MUST end the child dialog session, including on URL navigation.
When a menu hands off to a dialog and closes, the nearest feature that
survives the handoff MUST own the dialog. A portal alone cannot keep its
React owner mounted. Exercise the dialog after the trigger menu unmounts.
If a dialog renders triggers from its own active payload, keep unchanged
trigger data referentially stable. Copying the selected object on each
render can make the trigger update the dialog that rendered it.
When several features share a dedicated host, give each opening its own identity.
A late save can notify its original caller. Only the matching session in the same
host may close the dialog (DIFY-UI-03).

**Why.** In a page-sized file, state, requests and markup cannot be reviewed separately — that is
where a stale selection, an error on the wrong surface and a per-page grouping bug hid. A dialog
per row multiplies mounted mutations and makes focus return impossible to reason about.

**Evidence.**

- `aeb882288dd` — a page of about 800 lines "is split into data hooks, a settings card, the …
  lists and one dialog per variant"; `56b627899eb` — an 861-line cards file "is split by card
  type"; "A document row mounts its reindex confirmation only when asked".
- `ca8578aca64` refactor(web): move dialog ownership to the features that open them (#46454)
  — replaced the modal registry with local owners and a shared credential host that checks
  the form and session before closing.
  `2c31d9709a5` refactor(web): own list item dialogs at the list (#47100) — regular and
  starred app cards share handles and pass their target to the list (DIFY-UI-03).
- `da59612d4af` fix(web): preserve member row focus and dialog sessions (#44643)
  — the list shares a details dialog. Its triggers receive the original member
  records. A row click delegates to the same trigger unless it targets a separate
  control, comes from a portal or follows text selection.
- `a18d7f51ebc` fix: fixed relative (#36078) moved template publication and its
  dialog from the closing pipeline popup to the publisher.
- `66e9bd90eb8` fix: view logs in prompt, no response when clicked (#10093) — mounted the
  prompt dialog in the list. `53aaf91ce40` fix: show two PromptLogModal when click log button
  (#20115) (#20142) — removed that second owner when one click opened two dialogs.
  `72613846551` fix: close child modal on log drawer close (#10839) — reset the nested log
  state when the containing drawer closed.
- `.agents/skills/how-to-write-component/SKILL.md`.

**Test case.** `web/features/new-rag/documents/__tests__/reindex-call-sites.spec.tsx` › "gives a
row its confirmation, and the action behind it, only once a reindex is asked for".
`web/app/components/app/log/__tests__/list.spec.tsx` › "renders the prompt generated from the
selected answer", "discards a selected log when URL navigation changes or closes the
conversation".
`web/app/components/header/account-setting/model-provider-page/model-modal/__tests__/request.browser.spec.tsx`
› "keeps the replacement credential draft when an earlier request succeeds",
"leaves the new dialog host open when a save from the previous host completes".
`web/app/components/rag-pipeline/components/rag-pipeline-header/publisher/__tests__/index.spec.tsx`
› "publishes the actual template form values and invalidates the template catalog".
`web/app/components/header/account-setting/members-page/__tests__/member-row.spec.tsx`
› "opens the member details from the %s". Gap: drag across the email text,
then click it without selecting. Only the click should open details. Count
distinct payload references while open. The original row supplies one.
As a control, copy the member for eight renders inside the dialog callback,
then reuse the original. The same ID produces nine distinct active payloads.
Gap: no size guard for components (only browser specs are capped, at 500 lines, by
`web/scripts/check-browser-spec-policy.ts`).

### DIFY-UI-07 — One typed registry per concept, checked against the contract type

**Rule.** Everything the UI knows about the members of a set (kinds, statuses, sections,
providers) lives in one registry object declared
`as const satisfies Record<ContractUnion, Entry>`, where the union comes from the generated
contract type. Derive tabs, filters, labels, icons and URL parsers from it. Do not assert
completeness with `as Record`. For a runtime schema, resolve the full field path once and use
the same field type for filtering and saving. Handle absent and union types before applying
string operations. For a nullable type with one non-null alternative, resolve the whole
alternative, including its item schema. Resolve supported Dify shorthand such as
`array[string]` to the same picker and saved type as the equivalent JSON Schema.
Preserve the number of array levels. A file inside a nested collection
does not make the outer value a list of files. If the picker cannot
represent that shape, use its generic fallback or exclude the value.
Match examples to the declared input shape. Check them after dynamic form
validation as well as at the request boundary (DIFY-EXT-04).
Do not infer a homogeneous list from the first member of a mixed tuple.
A bare object needs positive evidence of a
specialised type such as a file. When adding a producer type, check each consumer's
accepted inputs separately. Pin one supported and one rejected type per picker.
Verify the type submitted by a test run, both when the source resolves and when
only the declared type remains available. Include arrays of each supported scalar.
Check the default model for the requested operation. Credentials for
one provider or a default for a different model type do not establish
that speech recognition or embedding is available.
For command suggestions, filter by availability before selecting the first
matching name or alias. If an exact command is unavailable, do not interpret
it as a prefix for a different command. Recheck availability on execution.
Share capability checks across pickers and execution settings. Revealing models outside
a recommended baseline must still enforce required capabilities. Check each suggested
label against the same compatibility policy used to filter the list.
Filtering what may be created MUST NOT remove the validators of supported saved types.
While a required catalog is pending, defer a missing-item warning. A deferred check
MUST NOT count as successful validation for publication.
Decide separately which saved versions remain editable. Test incoming and outgoing
connections with the creation flag off and while defaults for new nodes are loading.
For each supported node version, expose every selectable output path exactly once. Merge
built-in and declared outputs with an explicit collision policy. Check that the panel,
picker, saved selector and type lookup agree with the producer. For same-typed
collisions, use distinct values to prove which output the saved path retrieves.
When several branches
declare outputs, detect conflicts before collapsing names into a map. Retain each
declaration's source for diagnostics, even when two nodes have the same title.
Check defaults against the whole resulting schema, including array members, parent
defaults after child edits and fallback values supplied by node error handling.
Decode defaults using the declared value type before mapping it to a widget. The
initial selection and invocation MUST agree even without an edit.

**Why.** With the values spelled out in several components, a value the API starts returning has
no label or filter entry and such items cannot be reached. With `satisfies`, a member added to
the contract does not compile until it has an entry. A picker can display a nested number
correctly yet save the enclosing object type, changing what downstream nodes accept.

**Evidence.**

- `aeb882288dd` — "Kinds and statuses have one typed registry" (`web/features/new-rag/tidy/kinds.ts`);
  "Agents have one registry" (`web/features/new-rag/agent-access/agents.ts`).
- `33fe3ac7ac3` — named enums in the generated schema give the registry its key type
  (DIFY-ARCH-04).
- `cd452d4752` fix(workflow): collect single-step inputs for Agent V2 (#48399) excluded
  reserved namespaces from task inputs, but the picker still offered them (#47530).
  The picker, validation and debug form now share the same exclusions.
- DIFY-3144 — External Agent help links forced self-hosted guides even when the deployment had
  its own documentation. Use the shared document resolver and generated product availability
  in `web/types/doc-paths.ts` when linking to a guide.
- `5aba1112972` Feat zen mode (#28794) filtered the command list by route,
  but checked prefix matches only after selecting the first candidate.
  An unavailable candidate could hide a valid one. #43136 filtered first.
- `64e395d6cfa` Fix/workflow tool incorrect parameter configurations (#3402) —
  distinguished false strings from true on invocation. The current Web adapter maps
  a boolean to a checkbox before a default converter checks for `boolean`.
- `b43ebf539df` fix: preserve single-run input variable types (#35710) — looked up the
  full system selector and used the declared type for a missing source. Both paths
  share the same partial mapping to form controls.
- `169ce71e59b` fix(web): custom-tool output_schema.properties missing type (#25731)
  — handled missing type names. `74b027c41af` fix: fix mcp output schema is union type
  frontend crash (#31779) — normalized union types before formatting tool outputs.
- `63624dece1c` fix(workflow): tool plugin output_schema array type not
  selectable in subsequent nodes (#29035) mapped array items to workflow
  types. Propagating the file marker through every parent also made a
  nested file array look like a flat one. `285314da1c3` fix: update workflow doc
  (#16251) sent a list for a file-list variable in the Workflow examples.
- `1befd2a602c` fix(web): resolve Dify compact array types in tool output schema (#34804) —
  a workflow used as a tool could expose a typed array as `any`, hiding it from Code.
- `38fa9027c34` fix(web): persist child field VarType for structured_output sub-fields and
  prevent bare object schema false file match (#48339) — passed child metadata through the
  picker and rejected schema matches missing typed properties.
- `06034288be7` fix(web): allow integer variables as code node inputs (#44443) and
  `2911a95bd2d` fix(web): allow integer variables in template transform picker (#48440)
  — both needed integer support. Code accepts files while template interpolation excludes them.
- `b185a70c214` Fix/speech to text button (#947) replaced a vendor check
  for speech and an any-key check for embedding with separate model defaults.
- `42968cb9450` fix: fix cannot select stream-tool-call in agent modal (#17015) — shared
  the tool-call capability check across three consumers. `d4560ac032f` fix(web): allow
  current Qwen flash models in Agent V2 and refresh suggested models (#44873) — updated
  separate exclusion and suggestion patterns keyed by the English model label.
  `1b3e8e9943f` chore(agent-v2): sync daily changes (#38298) had
  already wired both predicates into the same selector. Its tests
  put the same label in both sets.
- `0a2111f33de` Expose agent node usage (#24355) — added `usage` to the legacy Agent
  result, output panel and picker. The picker now combines two sets of built-in fields
  that both declare `json` with different types.
- `fedd097f632` feat: Human Input node (Frontend Part) (#31631) appended built-in
  outputs to user fields. `03e3acfc710` feat(api): Human Input Node (backend part)
  (#31646) wrote action metadata into the same result map. The current node
  renders the form before adding that metadata.
- `d6e4f48526f` fix(web): merge workflow tool outputs from all End nodes (#41517)
  — collected all declarations, grouped conflicts by trimmed name and distinguished
  equally titled sources without sending the display metadata in the tool request.
- `1be72af6619` fix: allow publishing workflows with legacy Agent nodes (#41368)
  — filtered the picker separately from the complete node map used for validation.
- `0ef2566c2a5` fix(hitl): restore legacy workflow editing during migration (#46033)
  — allowed connections to the saved legacy type when the new type was available.
  `f0aa7e6152b` fix(workflow): load Human Input v2 notification defaults (#46672)
  withheld the new type from the picker until its defaults arrived.
- `3964d067322` fix(web): enable New Agent in Chatflow by default (#47929) —
  shared the creation flag across app modes and retained both Agent validators.
- `46f6ce92ce6` fix: validate external agent output defaults (#47719) — checked the
  proposed child in its parent before committing the edit and let the author correct
  the parent default first.
- `41de7e76eca` fix: iteration output array type causes always outputting string array (#11686)
  — added missing array mappings. The current `as Record` still hides missing boolean entries.

**Test case.** `pnpm -C web type-check` (a missing registry entry is a compile error).
`web/app/components/goto-anything/actions/commands/__tests__/registry.spec.ts` ›
"filters unavailable commands and rechecks availability before execution".
Gap: register an unavailable command and an available one sharing a name
prefix and an alias prefix. Type each prefix with an argument. Reverse the
registration order. Only the available command should receive the argument.
`web/features/new-rag/tidy/__tests__/kinds.spec.ts` › "puts every kind on exactly one tab besides
the one that shows everything".
`web/app/components/workflow/nodes/_base/components/variable/__tests__/var-list.browser.spec.tsx`
› "persists child field value_type for LLM structured_output sub-fields in Chromium", "keeps
bare tool object outputs typed as object instead of matching file schema".
`web/app/components/workflow/nodes/code/__tests__/use-config.spec.ts` › "offers integer variables,
such as integer tool outputs, as code inputs while rejecting unsupported types".
`web/app/components/workflow/nodes/template-transform/__tests__/use-config.spec.ts` ›
"accepts scalar and collection values but rejects files for interpolation".
`web/app/components/datasets/create/__tests__/index.spec.tsx` › "uses economical
indexing when no default embedding model is configured".
`web/app/components/base/features/new-feature-panel/__tests__/index.spec.tsx` ›
"should render speech-to-text in chat mode when model is available".
Remove the speech recognition default while leaving its catalog entry
and the text-to-speech default intact. Only recognition should disappear.
`web/features/agent-v2/agent-editor/__tests__/model-compatibility.spec.ts` › "should reject
specifically configured models that do not meet the Agent baseline", "should suggest
configured Agent baseline models by English label". Both include `qwen3-coder-plus`.
`web/app/components/workflow/hooks/__tests__/use-checklist.spec.tsx` › "rejects an invalid
legacy Agent using the real catalog and graph", "reports a default with the wrong item type
on an existing External Agent output".
Gap: delay the provider list for the same legacy Agent. The publication precheck
currently passes before the list arrives, fails on an empty list and passes with a
matching strategy. Check all three states without changing the graph.
`web/app/components/workflow/hooks/__tests__/use-workflow.spec.ts` ›
"connects $source to $target when legacy Human Input is absent from the catalog".
Gap: feed the real catalog from `web/app/components/workflow/__tests__/node-catalog.spec.ts`
into `isValidConnection`. With v2 enabled, both directions between Code and saved legacy
Human Input fail until v2 defaults arrive. For saved Agents in Workflow and Chatflow,
only the version offered for creation currently connects. Verify that editing policy
explicitly for each version.
`web/app/components/workflow-app/components/__tests__/workflow-publishing.spec.tsx`
› "shows outputs from both end nodes and identifies conflicting names in tool configuration".
`web/app/components/tools/workflow-tool/__tests__/index.spec.tsx` › "should combine
reserved-name and duplicate-name issues into one warning per user output".
`web/features/agent-v2/external-agent/workflow-preview/__tests__/output-variables.browser.spec.tsx`
› "keeps the child editor open when changing its type would invalidate the parent default".
`web/app/components/workflow/nodes/_base/components/variable/__tests__/utils.spec.ts`
› "keeps the built-in legacy Agent outputs without an output schema: %s".
Gap: connect that node to End with no custom outputs. The panel lists `usage` once but
the picker omits it. Picking either `json` saves the same path with `array[object]` or
`object`. Looking up the saved path returns `array[object]` for both.
`web/app/components/workflow/nodes/human-input/components/__tests__/form-content.browser.spec.tsx`
› "preserves the shortcut draft and inserts at the editor selection after focus moves into the input form".
`api/tests/unit_tests/core/workflow/nodes/human_input/test_entities.py` ›
`test_replaces_outputs_placeholders_after_submission`.
Gap: try naming a legacy Human Input field `__action_id`. The editor accepts it and
`toNodeAvailableVars` offers the same string path twice. In a separate node run,
submitting `Alice` renders `Name: Alice` but the output holds the action ID `approve`.
Gap: for `scores: array[number]`, compare `[1]` and `["x"]` at both the output declaration
and node error fallback. The Checklist misses the invalid node fallback.
`api/adapters/external_agents/workflow_node.py` rejects it in both locations.
Gap: in `web/app/components/header/account-setting/model-provider-page/model-selector/__tests__/popup.spec.tsx`,
compare `qwen3-coder-plus` and `Qwen 3 Coder Plus` for the same model ID. Both labels earn a
suggestion but the first is currently hidden until incompatible models are revealed. With
vision and tool calls required, verify a streaming tool caller still needs vision after reveal.
`web/app/components/workflow/nodes/tool/__tests__/output-schema-utils.spec.ts` ›
"should resolve Array[string] case-insensitively", "should resolve array of strings to arrayString".
`api/tests/unit_tests/core/tools/entities/test_tool_entities.py` › `test_cast_parameter_by_type`.
Gap: pass output variables from the tool node through the Code input
filter with real file schema definitions. Offer a flat file array as
`array[file]`. Never offer an array of those arrays as the same type.
Repeat with a tuple of a string and a number. The first item alone
currently makes it an `array[string]`.
`api/tests/unit_tests/core/app/apps/test_base_app_generator.py` ›
`test_prepare_user_inputs_converts_files_and_lists`.
Gap: for the same uploaded file, try an object and a one-item array in
`/workflows/run` inputs. The generated description recommends arrays for
file variables. A Start field of type `file` accepts only the object and
`file-list` only the array. The separate top-level `files` is a list.
Gap: open a tool with a boolean setting defaulting to `"false"` or `"0"` in
`web/app/components/workflow/nodes/tool/__tests__/panel.spec.tsx`. Both select True
while the tool receives false. A native `false` selects False correctly.
Gap: in `web/app/components/workflow/nodes/tool/__tests__/panel.spec.tsx`, compare a
nullable array of numbers declared with `type: ['array', 'null']` and with `anyOf` wrapping
the same array schema and null. Both should display and resolve to `array[number]`.
The latter currently displays `array[unknown]` and resolves to a generic array.
`web/app/components/workflow/nodes/_base/hooks/__tests__/use-one-step-run.spec.ts` ›
"uses value_type when the variable cannot be resolved from output vars".
Gap: pass resolved and fallback inputs through `buildSubmitData`. Numeric array text
becomes an array, but boolean array text stays a string in both cases.
Gap: in `web/app/components/workflow/nodes/iteration/use-config.ts`, select a boolean child
with a nonempty path and assert the saved output is `array[boolean]`. It currently falls back
to `array[string]`.

### DIFY-UI-08 — Every user-facing string is a translation key present in every locale

**Rule.** No user-visible text, `aria-label` or title is a string literal — product and feature
names included. A key is added to `web/i18n/locales/en-US/` and, in the same commit, to every
other supported locale with a localised value in that locale's own terminology, in the namespace
that owns the surface. If translation fails, keep the item pending.
A source-language fallback written as a finished translation can satisfy
a key check and prevent the next run from retrying it. Track failures
separately from the text. An intentional empty value or a shared term
can legitimately match the source.
A sync that fills gaps MUST preserve existing translations, including
individual list items. Repeat it on its own output. With no source
changes or pending work, it should issue no translation requests.
For dynamic keys, check the full set of runtime options against
the source catalog too. Translations MAY reorder placeholders and rich-text tags, but MUST retain
each token and its count, including in plural variants. Keep the intended value inside
its link or `translate="no"` span. Give the locale the whole sentence where possible.
Check spacing at fragment boundaries in the rendered text. Let the locale choose the
words and plural form for a quantity. Passing an English noun through a placeholder defeats
key and placeholder checks. Where the wording varies by quantity, pass a numeric
`count` and exercise each applicable plural category. A lookup can return the
right language and still select its singular base string. Regenerate `web/i18n/resources.generated.d.ts`
and remove retired keys everywhere. Derive variable quantities and names in help text from
the same data as the controls they describe. For metrics, trace each label to the actor and
quantity the query measures. Verify the denominator and the interval over which
the query counts distinct values. Summing daily counts measures user-days.
For a reversible action, check each direction separately. A tooltip explains
when to choose the action. The confirmation describes what will change.
Translate a documentation link's label and pass the topic path to `useDocLink`.
Keep language, edition and product fallback in the resolver.
When changing a shared URL builder, replay the paths from the migrated
callers, including locale overrides. Compare the full result with the
expected destination under a custom base ending in a slash. Verify the path
and fragment for the intended topic as well as the host. Generated topic membership
checks only the pathname. Test the section independently, including when two controls
share a page. A fallback to the home page MUST discard the original fragment.
Resolve the pathname before restoring the fragment. When availability
varies by both product and locale, check the requested pair against
the source or an explicit fallback. Independent lists of supported
products and languages can admit combinations that were never published.
For a React text child, interpolate the original value and let React escape
the text. Check the displayed characters and DOM structure. This guarantee
does not apply to an HTML or Markdown parser. When removing translated
HTML, keep the position of an emphasised value under the translator's
control. Supply the emphasis as a component and its content as text.
A safe prefix followed by a fixed text node can still undo the locale's
word order.
Keep field IDs and list keys independent of translated labels.
Two distinct fields can have the same label. Changing languages MUST NOT
change the identity of a field. For an abbreviated option, supply the full
meaning of its stored value and review sibling locales when a mistranslation
is found. Check both the picker and its read-only summary.
If text needs locale-sensitive casing, use the UI language. The browser
or server can have a different default language.
Check short status labels in the control that displays them. Identify
the subject of each state in the translation context. For example,
“disabled” can describe a service that is switched off. Compare both
states against the terminology for that service in the same locale.
When an action's consequences change in the source copy, review every translation
of the retained key. Check promises removed from the message as well as new warnings.
When instructions quote a button, check both
its availability for the current user and its label in each locale.
For emails that follow deployment branding, verify the subject, body,
logo and support address in each locale with custom branding on and off.
Normalize incoming locale tags against supported UI languages. A temporary
language override MUST NOT overwrite saved preferences. Map the UI locale separately for
each metadata provider according to the languages it accepts.
A metadata key such as `en_US` belongs to its provider. Keep the UI
locale for formatting and language selection. Resolve missing labels per
field, including options and placeholders. A fallback label MUST leave
the option's submitted value unchanged.
In configuration examples, translate the surrounding explanation and preserve protocol
tokens the user must enter verbatim. Preserve standard names, filenames and hostnames
in plain-text instructions too. A button can invoke the correct handler and still
name the wrong format in its description. Keep symbolic operators intact on both the menu
and selected value. Compare the accessible name with the operation emitted on selection.
Check the rendered examples independently of the
values the controls submit. Parse copyable examples with the receiving field’s parser. A string
column can require structured content. If translated examples become input, verify the submitted
instruction still has the intended meaning. Keep the declared types of stored text and
model prompts when localising their presentation.
Give translators the quantity a short unit measures. Check a real value
with the localized unit in the visible control and its accessible value
text. A translation key alone cannot distinguish a unit from a title.
Localise date labels while preserving the formatter's tokens. Keep calendar dates distinct
from instants when submitting values. A formatter MUST load the locales it uses or select
a deliberate fallback independently of which other modules have loaded.
Before renaming a key, check each locale for an existing destination.
Reject duplicate properties before parsing can overwrite them. Resolve
the full namespace and key used by the component. Assert the language
that supplied the result as well as the displayed text. A matching leaf
under another parent can leave the UI using its fallback.
Preserve the value type the caller consumes in every locale. Where a
translation supplies a list, check the array and its elements after
lookup. An object with the same numeric keys cannot be mapped as an
array. Distinguish an intentional empty string from a missing or null
value that triggers fallback.
Group translations by where they render. Keep shared validation and accessible
labels available to the parent even when their keys carry a feature prefix. Request optional
copy inside the branch that displays it, after any visibility guard. Reading the locale or
text direction alone MUST track language changes without loading a translation catalog.
Preserve the ordered namespace tuple and required interpolation
arguments when passing a translator to a helper. Use the first namespace
for implicit selectors and specify `ns` for other namespaces. Loading
several catalogs does not give every translator the same lookup order.
Setting a default namespace does not load its resources.
Bind the translator to the namespace where the loader registered
the catalog. Convert the namespace to a file name at the import
boundary. A key prefix selects a subtree inside a namespace.
When a reload supplies a complete catalog, reconcile deleted keys as
well as changed ones. For a shared namespace, replace only the entries
owned by that source. Compare the resolved value and language after a
reload with a fresh load of the same files. Include a previously loaded
language that was inactive during the edit.
Verify fallback on a cold visit. Loading a fallback file when an import
fails does not cover a missing key in a file that loaded successfully.
Visiting the fallback language first can hide this regression.
For errors that stay visible across a language change, keep the reason and parameters in
state. Translate them at render time without resubmitting the form. Take the
reported limit from the structured response. When an optional
error detail is absent, select a complete fallback sentence that does not need it
(DIFY-EXT-03).
An upgrade prompt MUST use the target plan's effective allowance for the
deployment (DIFY-OPS-06). If that allowance is unknown, omit the number
and any unverified promise of an increase.
Clear a failed attempt's message when the retry succeeds. A locale
change alone should not reload language-independent data just to
translate the same error.
Before retiring a key, check all final build environments. Within a build, cache syntax by
source text and resolve imports and translation usage separately for each environment.

**Why.** A hard-coded name shows English in every language. A missing key falls back silently.
Even a fully translated message can display a literal placeholder or lose a link if the
translator changed the names the caller supplies. An implicit namespace can make a layout wait
for translations it never displays. Reusing one build's resolved imports can hide the only
reference to a key in another build.

**Evidence.**

- `web/AGENTS.md` — "When adding or renaming a key, update every supported locale with the correct
  localized value."
- `a366de26c4d` feat: performance optimization (#22810) loaded one
  locale on demand. A fresh German session displayed a missing key
  literally. `a8f09ad43fb` refactor(i18next): streamline fallback
  translation handling and initi… (#22894) registered English at startup.
- `06649f6c217` Update email templates to improve clarity and consistency in messagin…
  (#26970) removed default account branding and the support address from unbranded messages.
- `2429b757d87` fix(web): add missing i18n for CLI device flow login page
  (#38282) translated approval failures before handing the message to the
  page. The page retained the resulting string across view changes.
- `031a0b576d4` fix: i18n typo (#8077) renamed a Hindi error key
  to an existing name. The later value replaced the unknown-error
  message with the unavailable-app message until #23597.
- `572a2bbe53c` fix(i18n): Complete missing translations and clean up
  legacy keys in app-debug across all locales (#23062) (#23065) added
  the Hindi upload labels under `agent`. The source checks passed.
  The caller read `feature.audioUpload.title` and got English until #23344.
- `f4df759ba62` refactor: generalize method for getting doc link respecting
  locale and fix error link paths (#20801) removed the last character
  of paths starting with a slash. This left a doubled slash and
  truncated the topic or fragment. #21048 removed the leading slash.
- `3ecc1e02285` Fix: update docs link (#19278) pointed the Thai API extension
  help link to a website import guide. #20801 and #21112 moved documentation
  targets out of translation values.
- `061feebd870` fix: check and update doc links (#30849) keyed the
  translation table by API pathname. Appending a fragment before lookup
  bypassed every Chinese mapping and all 60 Japanese mappings. #31390
  and #31910 changed prefixes. #38591 retired the lookup.
- `85b4626ac69` fix(web): route Agent V2 documentation links correctly (#41353) —
  checked the path before `#` against the generated product map, preserving the
  section that distinguishes two nodes on the same page.
- `54c8bd29ee3` security: Fix XSS vulnerability in authentication check-code
  pages (#23295) rendered the address as text on four pages. A fixed
  prefix moved the Korean address from the beginning to the end. The
  regression tests rendered local copies with an English prefix.
- `54921844bb3` fix(web): disable HTML escaping for form field validation
  messages (#31292) removed a second escaping pass that displayed entities
  in React text. The setting applies to all interpolated messages.
- `a857467ca94` fix(web): clarify Switch to Custom Evaluator tooltip and
  confirmation copy (#48367) distinguished the initial choice, switching to
  evaluation and returning to a standard workflow.
- `1c91736a6db` fix: auto translate failed when there is a new file in
  english (#19671) created numeric objects for plan feature lists.
  The pricing component called `.map()` on the translation result.
  `a3ef869db69` fix(i18n): clean up unused keys and fix nesting &
  placeholder issues (#23123) restored arrays in German, Spanish and
  Korean. French still returned an object until #28631.
- `3474c179e69` fix: enhance dataset menu and add service API translations (#26931)
  supplied missing keys. Several translations of the inactive API state
  described a person with a disability. #30347 corrected the Korean value.
- `cb660e81044` fix(i18n): standardize template variable names across all languages {{count}}
  (#22670) — restored the caller's count variable where translators had localised its name.
  `ee0efe0bdba` fix(i18n): check placeholder and tag parity in i18n:check (#42532) — added
  value checks for keys that already exist in both locales.
- `3b6a76b580b` refactor(web): resolve app, workflow and agent request errors by code
  (#47334) — the concurrency message takes a limit from the error details. The generated
  response schema also accepts the error without details.
- `cfd7e8a8292` fix: missing action value to `tools.includeToolNum` lang for custom t…
  (#15239) — supplied the missing token but chose between “action” and “actions” for
  every locale. `bc1cfd43730` hotfix: fix translation (#23757) added search
  counts with base and `_other` keys. `6bd114285c0` fix: i18n: exexutions translation
  (#28610) supplied a fixed plural with `{{num}}` for batch runs.
- `dd988d42c21` feat: enhance quota panel to support additional model providers and integrate
  trial models feature (#31443) — used the trial list for the provider icons and the names
  in their tooltip. `f3eb3ab4dd7` fix: mismatched button label in prefilled WebApp launch
  description (#35964) — the Japanese instructions named a different action from the button.
- `8d189311257` fix: refine access point copy and remove undeploy state warning (#40886)
  removed the warning key across locales. Only some translations of the description
  dropped the separate promise that the deployed version would be kept.
- `071bdc64b14` fix(web): clarify Agent logs admin rating column label (#45469) —
  `operation_rate` is the share of positive administrator ratings. The Chinese heading
  had described a rate of operations. `703f6d17801` fix(web): align agent v2
  monitoring translations (#41161) changed the explanation from likes per
  thousand messages to the percentage of replies liked by users.
- `e97bdc74b5d` fix(explore): remove hardcoded sample app trial message limit (#43970) —
  removed a fixed quota and named the action to take after the trial.
- `f371979eba1` fix: report the Sandbox trigger node limit from the publish API
  (#46821) — the server reports the count and limit. The publisher retains only
  the fact that the limit was exceeded.
- `c00770708c1` feat(tidy): call the feature 内容体检 in Chinese and translate its name in other
  languages — a product name hard-coded in three places.
- `3065c411754` fix(web): translate the Evaluation copy in every locale (#47147) —
  translated the entire drop instruction and kept `true` literal in sample spreadsheet cells.
  `3d66c3a25d2` fix(web): use 评测 consistently for Evaluation in Chinese (#47161).
- `7ae3af472c7` fix(i18n/zh-Hant): use Taiwan terminology and fix Simplified strings (#44175)
  — restored Markdown in a sample instruction passed to workflow generation.
- `16c722d1d87` fix: move hardcoded text to language settings (#16990) (#17133) — translated
  picker labels but also assigned a locale object to the dataset description.
  `3e698074e76` Fix/17466 cannot create a knowledge base by adding files (#17470)
  restored text for both storage and retrieval.
- `5539bf87880` fix: add Slovenian and Tunisian Arabic translations across multiple language
  files (#29759) — supplied voice language labels missing even in English.
- `8218f624785` chore : fix translation Typo in ko-KR localization
  (#11509) distinguished token usage from elapsed time. The later
  metadata list in #16063 used the translated labels as row IDs.
  Replaying the previous labels gives seven rows only six distinct keys.
- `478150e850b` chore: fix typo in zh-Hant localization (#12329)
  corrected the file category `doc` from a physician to a document.
  The stored value is `document`. Other catalogs still use the occupation.
- `0f897bc1f92` feat: add missing workflow i18n keys (#3309) translated
  the run headings, then uppercased them in the host locale. The Turkish
  input heading changes when the host language changes.
- `6824eda1c64` fix(i18n): fix critical errors and overhaul Persian
  (fa-IR) translations in workflow.json (#32342) corrected the retry
  interval unit from a form of address to milliseconds.
- `32b610710b9` fix(i18n): repair broken tr-TR date formats and glued fragments (#41484)
  restored date tokens and spaces around inline links. `667d66c4dcf` fix(skills):
  align management UI accessibility and localization (#41180) added import instructions
  and translated date tokens. The Turkish fix restored the Skills pattern but other
  locales still lose the year.
- `0caa94bd1c6` fix: add Indonesian (id-ID) language support and improve language
  selector (#24951) — the Indonesian catalog lost the plus sign in the `+=` label.
  The operation still adds to the existing value.
- `4342e34171f` fix(i18n): keep HTTP header literals untranslated in ja-JP tools locale
  (#47415) — restored `Authorization` and `Bearer` in Japanese field examples.
- `0be3b4e7a64` fix: Add internationalization support for date input formatting Fixes
  #23266 (#23678) — separated a translated picker display from the date and date-time
  values sent by Markdown forms.
- `b8504ac7d05` refactor(dayjs): Refactor internationalized time formatting feature (#22870)
  (#22872) — centralised relative time. `9dd42b024e0` fix(web): load Arabic and Lao date
  locales (#45571) — registered locales in the absolute formatter, which also affects
  relative labels in the same runtime.
- `712f601dff3` fix(api): add zh-Hans account deletion success template (#43504).
- `e58c3ac374e` Fix/language support (#2154) — mapped tool labels to
  metadata keys. Comparing the resulting `en_US` with `en-US` in the
  API key dialog also made the English date branch unreachable.
  #2529 restored the locale comparison.
- `eeaa3c16431` Fix/2969 add model provider ollama not work (#2973)
  — kept option values stable and used English when individual model
  labels and placeholders were absent in the selected language.
- `6024141c268` fix(i18n): normalize locale inputs before language selection (#42466) —
  kept temporary overrides out of the preference cookie. `24f9f077526` fix(web): map pt-BR
  to pt_BR for tool metadata (#41745) — plugin metadata uses a narrower set of languages than
  model metadata. See `web/i18n/metadata.ts`.
- `d91182a2748` refactor(web): resolve account, member and contact request errors by code
  (#47336) — kept the upload failure in the contact dialog so a language change updates it.
- `58be008676d` chore: refactor i18n scripts and remove extra keys
  (#28618) used `Array.isArray` on a Magicast wrapper. It rebuilt
  all 16 German plan items on a second run even though the catalog
  passed the key check. The same generator wrote source text on failure.
- `20944e7e1a9` chore: i18n namespace refactor in package.json and add
  missing translations (#30324) reverted the generated batch from
  #30325 before merging the replacements. The generator copied the
  source on failure and skipped any existing key on retry. #30692
  removed that generator.
- `a4373d8b7b0` chore: i18n hmr support, fix hmr for app context (#32997)
  sent the entire edited file during development. The client merged it
  into the active language. That retained deleted keys and skipped edits
  to a cached language while another one was active.
- `1e3823e6056` chore: fix type check for i18n (#30058) loaded
  `dataset-settings` on the server but bound the translator to
  `translation` with a `datasetSettings` prefix. The catalog check
  passed while the page title resolved to `datasetSettings.title`.
  #30171 bound the translator to the loaded namespace.
- `5f899e428a6` fix(web): declare translation namespace dependencies
  (#42784) passed the requested tuple to the server translator.
  `16100f839f1` fix(web): preserve i18n translation type safety (#42839)
  retained the translator signature through helpers and supplied the
  provider name in four connection messages.
- `b9f1ddaff49` perf(web): avoid implicit i18n namespace loading (#42873) — subscribed to locale
  changes with an empty namespace list and required explicit namespaces on the server.
- `ddb9f1ba8ca` perf(web): split shared translation namespaces by feature (#42874) — the
  tour controller stays mounted, but only the visible tour or recovery prompt requests its
  copy. `24c68158894` perf(web): split workflow translations by rendering boundary (#42877)
  — the canvas still needs validation messages while node panels are closed.
- `bba6aad6524` perf(web): streamline vinext i18n build analysis (#42902) — reused import
  syntax within a build, analysed environments in separate workers and skipped only explicit
  reference scans. A failed worker still fails the build.

**Test case.** `pnpm -C web i18n:check` (`web/scripts/generate-i18n-types.ts --check` and
`web/scripts/check-i18n.js`); CI "Check generated i18n types"; lint rules
`dify/require-i18n-namespace` and `dify/require-t-function-namespace`.
`web/i18n/__tests__/streamed-resources.spec.ts` ›
“collects only reported namespaces and active fallback languages, once per stream”.
Gap: add a list entry beside an existing translation. Read back the
generated catalog, rerun the command and check both the retained value
and the translator call count on each run.
Gap: fail translation of one new sentence next to an intentionally
empty label and an existing translation. Repeat the same sync with a
working translator. Verify the sentence is retried even if the English
source did not change and both neighbouring values stay intact.
Gap: exercise `web/plugins/vite/custom-i18n-hmr.ts` with an updated
label, an intentionally empty value and a deleted key. A fresh load
uses the fallback for the last one. A hot update still returns the old
translation. Edit the cached fallback file too, then switch languages.
Gap: use a fresh instance with a partially translated namespace. Look up
a missing key before and after switching to English and back. Check
the resolved text and language both times. Keep a translated sibling
and an intentionally empty value as controls.
`web/app/components/datasets/metadata/hooks/__tests__/use-metadata-document.spec.ts`
› "formats actual readonly fields, including hit counts, zero values, and missing values".
Gap: give duration and token usage the same label. Keep both rows with
distinct stable IDs, switch locale and recheck each value. Today the
row IDs follow the translated names.
`web/app/components/workflow/nodes/if-else/components/__tests__/condition-value.spec.tsx`
› "keeps transfer method array labels localized".
Gap: select `document` and render the saved condition. German, French,
Hindi, Italian, Russian and Turkish currently describe a physician.
Compare the submitted value and label in both views.
`web/app/components/workflow/run/__tests__/result-panel.spec.tsx`
› "should render status, editors, alerts, error strategy tip, and metadata".
Gap: choose Turkish with an English host. The input heading is `GIRDI`
instead of `GİRDİ`. Check the process and output headings too.
`web/app/components/workflow/nodes/_base/components/retry/__tests__/retry-on-panel.spec.tsx`
› “persists retry edits and restores them after disabling and enabling retry”.
Gap: load the German, Spanish, Hindi and Persian catalogs at 500 ms. The
first three currently render “Frau”, “Sra.” and “सुश्री” respectively,
including in the slider's accessible value. Persian renders “ms”.
Gap: render `web/app/components/datasets/extra-info/api-access/card.tsx` with
the actual German and Spanish catalogs and API access off. The current
values “Behindert” and “Discapacitado” do not describe a deactivated API.
Check the switch's accessible name too. It is currently empty in both locales.
`web/context/i18n.spec.ts` › "should remove trailing slash from base URL",
"should use path from pathMap when locale matches".
Gap: combine a base ending in `/platform/` with a locale override
ending in `#mcp`. Assert the complete URL, including the last
character of the fragment. Repeat with the default topic.
`web/context/i18n.spec.ts` › "should map use documentation without product prefixes
and preserve anchors". Resolve the API extension modal's link with Thai selected
in each edition. Check the API extension path after the edition and language prefixes.
Gap: feed the “both products” fixture in
`web/scripts/__tests__/gen-doc-paths.spec.ts` to the resolver. The fixture
declares English cloud and Chinese self-host. The generated map also
admits Chinese cloud and English self-host. Check the destination for
each pair, with and without a fragment.
`web/app/components/workflow/__tests__/node-catalog.spec.ts` › “offers New Agent and
retains both validators in %s when the global flag is enabled”. Check `#new-agent` and
`#classic-agent` against the target sections. The path guard also accepts a made-up section.
`web/app/components/app/app-publisher/__tests__/sections.spec.tsx` ›
"should expose $expectedLabel for a published $workflowKind workflow" and
`web/app/components/app/app-publisher/__tests__/workflow-kind-change-dialog.spec.tsx`
› "confirms switching to a $targetKind workflow".
`web/service/__tests__/request-error-message.spec.ts` › "translates the evaluation
concurrency limit with the limit from its details".
Gap: repeat with the same code and no `details`. The English sentence currently starts
with a space in place of the number even when a fallback is available.
`web/app/components/workflow-app/components/__tests__/workflow-publishing.spec.tsx`
› "shows the plan upgrade hint when publishing exceeds the trigger node limit".
Gap: vary the reported limit from two to seven, then omit `details`. Both English
and Chinese messages still say two, the current server limit.
`api/tests/unit_tests/libs/test_email_i18n.py` › `test_all_builtin_emails_render`
checks the logo policy by template and locale. `test_pilot_tasks_render_localized_subject_and_html`
checks translated login and invitation messages.
Gap: in `web/app/components/datasets/create/step-one/upgrade-card.tsx`,
compare the Cloud sandbox offer with the effective paid file limit at
15, 50 and 100 MB. English and Chinese currently promise 50 MB in every case.
`web/app/(auth)/signin/check-code/__tests__/page.spec.tsx` ›
"associates one localized error with an incomplete verification code".
Gap: render that page with the German and Korean login resources.
Assert the whole sentence and one literal address inside the emphasis.
German currently joins `an` directly to the address. Include a locale
that places the address first.
Gap: interpolate `A & B / <i>quoted</i>` in `appDebug`'s `varKeyError.canNoBeEmpty`
using `getInitOptions`. Render as a React text child. Assert the exact visible
label and that no italic element was created.
`web/i18n/__tests__/settings.spec.ts` › "keeps intentionally empty tooltips blank instead of displaying translation keys".
Gap: give one locale a numeric object in place of a source array. The
key and marker checks pass, but lookup with `returnObjects: true` returns
the object. Also compare a plain label translated as `null` with one
intentionally translated as an empty string. Only the former falls back.
`web/scripts/__tests__/check-i18n-values.spec.ts` › "checks placeholders and tags in
locale-specific plural variants", "should accept placeholders reordered by the target language
word order".
`api/tests/unit_tests/services/knowledge/test_document_creation_policy.py` ›
`test_initialized_dataset_identity_preserves_existing_name_policy`.
Gap: repeat "asks for confirmation before undeploying an environment" in
`web/app/components/app/deploy/__tests__/index.spec.tsx` with real catalogs.
The German description still promises version retention. The English one no
longer does. The keys and placeholders match.
Gap: render `web/app/components/evaluation/components/batch-test-panel/input-fields/upload-run-popover.tsx`
in English and Simplified Chinese. Feed the sample cells into `EvaluationService._parse_dataset`.
Both locales show a valid boolean. An Agent evaluator mapped to `expected_tool_calls_json`
gets the column name `expected_tool_calls` as its sample. The parser requires a JSON array.
See `api/tests/unit_tests/services/test_evaluation_service.py` ›
`test_agent_custom_evaluator_adds_referenced_dataset_columns` and
`test_parse_dataset_rejects_invalid_expected_tool_calls`.
Gap: in `web/app/components/workflow/workflow-generator/__tests__/index.spec.tsx`, select
the static knowledge-base example and inspect the outgoing instruction. Traditional Chinese
preserves Markdown. Indonesian sends “Penurunan harga” (a price reduction).
Gap: in `web/app/components/base/features/new-feature-panel/text-to-speech/__tests__/voice-settings.browser.spec.tsx`,
check every language option against `voice.language.*`. All catalogs currently lack keys
for `lo-LA`, `nl-NL` and `az-AZ`, so English shows their native names.
`api/tests/unit_tests/repositories/agent/test_agent_observability_repository.py` ›
`test_list_conversation_feedback_rates_maps_user_and_admin_sources`.
Gap: render `web/features/agent-v2/agent-detail/logs/components/logs-table.tsx` with
50% user and 100% administrator approval. Match each value to its translated header.
Chinese names both actors. English still abbreviates the latter to “Op. Rate”.
`web/features/contacts/management/__tests__/external-contact-dialog.spec.tsx` ›
"explains an avatar upload rejected for $name".
Gap: give a locale two definitions of the same key with different
messages, then move just one definition to the wrong parent. The key
checker detects the extra path but currently accepts the duplicate
after JSON parsing. Check each lookup with fallback enabled.
`web/app/(auth)/device/_components/__tests__/authorize-sso.browser.spec.tsx`
› “retains the SSO identity on approval failure and succeeds after retry”.
Gap: switch from English to Chinese between attempts. The action changes
language, the page fetches the same context again, and the English failure
remains visible even on the success screen. Also retry without switching.
Gap: trigger a duplicate email and a rejected avatar upload in the same dialog. Switch
from English to Simplified Chinese without remounting it. The avatar message updates.
The duplicate email stays in English.
`web/i18n/__tests__/client-locale.spec.ts` › "normalizes a share-app override without
persisting console preferences". `web/i18n/__tests__/metadata.spec.ts` › "preserves separate
plugin and model language support".
`web/app/components/header/account-setting/model-provider-page/model-modal/__tests__/Form.spec.tsx`
› "falls back to English labels, placeholders and explanatory text".
Give one option a French label and another only English. In French,
choose the English option by name in both a select and a radio group.
Check the raw option value in the form callback.
`web/i18n/__tests__/route-loading.spec.tsx` › "reads and updates the locale without loading any
translation namespace", "loads an optional feature only when opened and keeps the shell visible
while loading". `web/i18n/__tests__/feature-resources.spec.tsx` › "loads model search copy
without dataset settings or app resources and switches its locale".
`web/i18n/__tests__/server.spec.ts` › "does not preload the complete
catalog for namespaced server metadata".
`web/i18n/__tests__/server.spec.ts` › "loads only the requested tuple and translates across its namespaces".
Gap: call `getTranslation('zh-Hans', 'datasetSettings')` with the
real loader. Check the title against `zh-Hans/dataset-settings.json`
and assert the resolved language and namespace via `returnDetails`.
Gap: load `['app', 'common']` and compare the server translator and the
client hook on the same instance. Explicitly selecting `common` resolves
`operation.save` in both. With the namespace omitted, the server finds
the label and the client returns the key. Keep the negative type case
and repeat with the ordered tuple reversed.
`web/plugins/vite/__tests__/i18n-analysis.spec.ts` › "resolves imported selectors in their own
environments (%s first)", "propagates analysis worker failures to the build".
`web/app/components/base/markdown-blocks/__tests__/form.spec.tsx` › "should format date and
datetime values before sending". `web/utils/format.spec.ts` › "formats month names in %s".
Gap: exercise `web/hooks/use-format-time-from-now.spec.ts` in isolation and after importing
`web/utils/format.ts`. Arabic and Lao currently switch from English to localised text.
In `web/hooks/use-timestamp.spec.ts`, vary the year, month and day separately at a fixed
time. The Thai `metadata.dateTimeFormat` in `dataset-documents.json` currently renders all
three date components as literal text. Also check `skillManagement.dateTimeFormat`.
Spanish renders `AAAA` as four copies of the AM or PM marker.
Gap: repeat "shows package requirements from the %s import entry" in
`web/features/skills/__tests__/page.spec.tsx` with real catalogs. Check the empty-state
button's accessible name for `SKILL.md` and `agentskills.io`. Seven locales change
the hostname in the description. It is plain text. In the upload conflict dialog,
check the label against the decision too. Traditional Chinese says “船” (ship) for `skip`.
Gap: render `web/app/components/tools/mcp/headers-input.tsx` with English, Japanese and
German catalogs. The German examples currently translate the header name and scheme.
Verify the examples retain `Authorization` and `Bearer` and both input values stay empty.
For command examples, pass each name in `createSlashAction(context).description` through
the registry in `web/app/components/goto-anything/actions/commands/__tests__/commands.spec.tsx`.
Four catalogs suggest `/tema` and a translated language alias. Both return no results.
This checks the action metadata. The command list currently shows only titles.
`web/app/components/workflow/nodes/assigner/components/__tests__/operation-selector.spec.tsx`
› "shows numeric write modes and emits the selected operation".
Gap: load `workflowLogic` in English and Indonesian. The increment menu item is named
`+=` in English and `=` in Indonesian. Both emit `+=`.
`web/i18n/__tests__/plural-selector.spec.ts` › "renders localized references and version gaps in $locale for count $count".
Gap: compare Russian search results for 1, 2 and 5. All three currently
use the base `gotoAnything.resultCount`. Import a single-row batch in
`web/app/components/share/text-generation/text-generation-result-panel.tsx`.
The English heading reads “1 runs”.
Gap: render `web/features/agent-v2/agent-detail/monitoring/chart.tsx` from
the Web App statistics query with two replies and one administrator like.
English and German describe user likes but show 50% (DIFY-DATA-09).
One user active on two days currently appears as two unique users.
Gap: render `web/app/components/tools/provider/detail.tsx` with real English and Chinese
catalogs and one or two actions. The Chinese count currently reads “包含 2 个 ACTIONS”.
Gap: render `web/app/components/explore/try-app/index.tsx` with trial access and no creation
access. Both English and Chinese trial messages still direct the user to a hidden button.
Gap: in `web/app/components/app/delete-app-form.tsx`, move `<appName>` onto the verb
and leave `{{appName}}` outside. The checker accepts this fixture and the accessible name
stays the same. Assert the actual name remains inside `[translate=no]`.
Gap: render the external knowledge connection hint in English, Turkish and Chinese.
Turkish still joins the first two fragments as “Şu anda,yalnızca”. Adding a space in JSX
for all locales would change the Chinese sentence too.
Gap: compare the provider names in the credit tooltip with the visible providers after a
configuration change. In the hidden-input dialog, check that the bold instruction identifies
the launch button. Tag parity alone cannot verify the wording. No lint rule forbids string
literals in JSX text or `aria-label`.

### DIFY-UI-09 — Interactive things are real controls built from Dify UI primitives

**Rule.** Anything the user can activate is a `button`, link or a `@langgenius/dify-ui`
primitive with an accessible name — not a `div` with `onClick`. Menus, popovers, dialogs and
tooltips use the Dify UI primitive that owns that behaviour; a hand-built look-alike (a popover
acting as a menu, a wrapper that recreates overlay behaviour, a redundant controlled `open`
state) is not allowed. Colours come from design tokens so every theme works, and the final
focusable element keeps a visible focus indicator. For compound controls, the native input
may be clipped. Show focus on the visible part that owns the next keystroke. Move the
indicator when keyboard navigation changes that target. Let the primitive
draw it once, outside any scrolling mask. In nested regions only the owner of
the focused viewport should show that ring. On an enabled invalid field,
hover and focus MUST preserve visible error styling. Show focus independently so
users can see both states at once.
When the checked fill matches the outline, separate them with a visible gap.
Read-only fields still take focus. A read-only picker opens for inspection and submits its committed
value. Block edits and clearing. If it becomes read-only mid-edit, make clear which
value is committed and decide whether the draft can resume (DIFY-WEB-11).
A disabled field uses its disabled
appearance even when invalid. Keep the error description associated and check
that Tab skips the disabled control.
In a keyboard-driven picker, check that an option is available before removing
the typed query. Disabling a button does not guard the editor's Enter or Tab handler.
Keep focus and disabled styles consistent across text and icon buttons.
Disable the hover treatment for unavailable and pending actions. In a
browser, verify that the pointer actually reached the button and that
an enabled sibling changes appearance under the same interaction.
For controls drawn over user content, verify contrast on the composited surface. Place
both light and dark content underneath and check the actual hit target after zooming.
If a handle supports both click and drag, test both at the same port. Revealing the
click action MUST NOT take the initial pointer event away from the drag handler.
Pages keep one `main` landmark from the
layout. Reveal an off-screen skip link as soon as it receives keyboard focus. Do not make
users wait for motion to see where Tab moved.
After activating a skip link, the next Tab MUST reach an available control
in the destination. Check the keyboard path and click an empty part of the
landmark after focusing an input. The landmark must not take pointer focus.
On a card, keep independent controls outside the primary link or button. Expanding its
hit area MUST leave those controls reachable by keyboard and pointer. An action revealed on
hover must also be available on focus and on devices without hover. While hidden, its hit area
must not intercept clicks.
If a help icon opens an explanation, give it its own named Infotip trigger
beside the action. Opening help MUST NOT activate the action. Use a Tooltip
for a hint on an existing action. Name the help button while the popup is
closed. A short visible topic can name both button and dialog. Keep
the explanation and any links in the body.
For a trigger with a pointer target larger than its layout box, reserve
space for the full target. Check hit testing over adjacent text in the
actual container, including wrapped labels. A pseudo-element can cover
part of the adjacent action even when the two boxes do not overlap.
Style an open trigger using the state the primitive exposes on that element.
If a tooltip shares the trigger, verify which popup owns that state (DIFY-UI-10).
Check the computed style with the pointer elsewhere before opening, while
open and after Escape. Hover can produce the same colour as the open state.
A custom trigger MUST match the primitive's native button setting. Reaching a
trigger with Tab cannot establish that it activates with Enter and Space.
For navigation with button styling, apply `buttonVariants` to the link. Rendering an anchor
through `Button` with `nativeButton={false}` still gives it button behaviour.
Supply `href` only for a usable destination. A source type or feature
flag alone cannot establish that the current item has one. Derive the
menu row, separator and trigger from the actions that can actually run.
Check the destination and Tab order before and after the response. For a scripted
new tab, verify the resulting page. With `noopener`, a null handle alone cannot
prove the browser blocked navigation.
Match accessibility state to the action. Do not mark a working control or its ancestor
`aria-disabled`, even if its only action is to explain an access restriction. If a genuinely
disabled action explains its prerequisite on hover, make the explanation available on
keyboard focus too. Activation MUST still do nothing. Give a toggle
with `aria-pressed` a stable name. If its label names the next action, omit `aria-pressed`.
For rotating content, track user intent separately from actual playback. A temporary
hover pause may end on pointer exit. Leaving the control or changing the system
motion preference MUST NOT undo an explicit pause. Base live announcements on
whether the content is actually moving.
For a set of items that open one detail view, expose the item currently shown
with `aria-current`. Move that state when switching items and clear it on close.
Use independent toggles for choices that can stay selected together.
Derive tabs and panels from the same available sections. A single form
needs no tab roles. Switching panels MUST preserve the dialog name
and any draft the user can return to.
Expose expansion independently of the action label. A button that opens
a group of other buttons MUST NOT advertise a listbox. If the interaction
requires a listbox, use the matching primitive, options and keyboard model.
Reserve options for selectable values. Put creation, management and page
controls outside the listbox. Keep them reachable by Tab and through pointer release.
When a disclosure uses `aria-controls`, the referenced ID MUST identify exactly one region
in that mounted view. Check its visibility against `aria-expanded` after each toggle.
Keep the visible label in the accessible name, including localised digits on
a button. Where a control exposes a separate value, keep the name stable as
the value changes. When adjacent controls act on and explain the same
object, distinguish the actions without losing the displayed label to inflection.
For repeated actions, include the target in the accessible name. Keep it when
the action label changes during loading. Use stable references to the visible
action and target. If one pending operation blocks other actions, expose
those actions as unavailable too (DIFY-UI-02). If two display labels
can coincide, add a non-sensitive distinction and carry it into the confirmation.
If the target name is optional, supply a meaningful fallback. A valid
`aria-labelledby` reference can point to an empty heading.
Announce the outcome separately, with the same target label and without reading
out a copied secret. Preserve identifying punctuation when splitting the visible
label into styled parts.
Associate a status badge with the specific card or tab it describes. Preserve any existing
accessible description when adding the status. Keep a selection count's status region
mounted when the count returns to zero, even if the bulk action bar disappears.
Announce a new operation’s outcome independently of the resource’s current state.
An update can fail while the previous version is still running. Keep incidental
changes such as relative time outside the live region.
A duplicate used only to measure layout MUST be absent from the accessibility tree and
contain no focusable elements. Opacity alone leaves its text exposed.

**Why.** A click-only `div` cannot be reached or operated with a keyboard and is invisible to
assistive technology; a hand-built menu has no arrow-key navigation or focus return; a hard-coded
colour is unreadable in dark mode.

**Evidence.**

- `web/AGENTS.md` › Package Contracts; `web/docs/landmarks.md`.
- `a4047a3880a` feat: connect external A2A agents (#47361) — app links in a popover lacked
  menu navigation and a modal test drawer blocked interaction with the agent overview.
- `750075c8590` style: fix provider card dropdown menu seperator margin
  (#38422) replaced a mocked menu with real link assertions. One test
  expected `href=""` for a GitHub installation without repository metadata.
  #45027 derived the destination in the menu and omitted that link.
- `1b4ae3bcd2e` fix(button): align loading accessibility contract (#41823) —
  named each install button from its changing label and its provider.
  Checking the active row alone misses the other buttons blocked by the parent.
- `b0a7756f555` fix(dify-ui): share button variant styles and align IconButton
  primary focus separator (#48336) restored the contrast band for icon actions.
  `3bacbbe5008` fix(dify-ui): suppress hover background on disabled ghost
  buttons (#48360) fixed both controls in the same variants.
- `018fe7a9d3d` fix(dify-ui): preserve link semantics in button story (#39430) —
  exported button styles separately so the destination retained its link role and `href`.
- `ec3a52f012d` Fix immediate window open defaults and error handling (#29417)
  treated a null handle as failure even with `noopener`.
  `b8330df96e4` refactor(web): simplify billing portal link (#40131) — replaced
  that opener at the billing portal with an anchor populated from the query.
- `efd1fb09671` fix(web): migrate legacy plain tabs to Dify UI (#42620)
  paired the settings and parameter tabs with their panels. The plugin
  selector renders a lone form directly.
- `30ca836e030` fix(web): make the citation toggle a button (#40204) exposed
  the current expansion state and named the next action.
- `9d396524b95` fix(web): improve a11y of dataset clickable divs with native
  buttons (#41319) announced a listbox but tested a set of buttons.
  `bf64390d7cd` revert(web): revert dataset button a11y changes (#41493)
  removed the change and those tests. #41813 restored the buttons in the
  API picker. The revert does not document a reason.
  `facb60abfea` fix(web): align combobox interaction semantics (#40826)
  separated Agent choices from Start from Scratch and the management link.
- `0bf3416431c` fix(web): remove misleading ARIA states (#40015) — kept an Add button outside
  disabled semantics and removed pressed state from a button whose name switched actions.
- `34abf3aeeb9` fix: explain why app creation is disabled for external agents (#47693)
  — kept the disabled button focusable with its description and mounted the creation
  menu only when enabled.
- `0c8dec33153` fix: update node handle opacity and pointer events behavior in
  components and tests (#35525) — made the add trigger visible on hover without
  intercepting the pointer that starts a connection.
- `77cdee1f5b7` chore: improve accessibility on the datasets list page (#42512) — separated
  the named link, tags and footer buttons. `bcba1fb482f` fix(web): align knowledge cards with
  app card actions, status badge and skeleton (SNP-1314) (#47464) — kept the stretched link
  reachable underneath a hidden action and the action reachable when revealed.
- `4f763a859d0` fix(web): improve app deploy accessibility (#44378) separated
  the operation result from runtime status and named both with the environment.
- `963a28b497c` fix: improve accessibility in legacy knowledge creation (#42726)
  added the original file name to preview announcements. The visible label
  retained a separate formatter that joins parts of the name with commas.
- `6bc7f012613` fix(web): announce agent draft status (#41595) — composed the draft and
  description IDs. `fa9cf02ebd1` fix: move the Agent beta badge to the External Agents tab
  (#47809) — narrowed the status to one source and kept the picker tab name stable.
- `509ea9afc4f` fix(web): name secret key delete action (#40297) used the masked key.
  `1828cc6a10c` fix(web): name MCP header delete actions (#40300) included the row number
  so duplicate or empty names were distinguishable. `984045190c8` fix(web):
  improve home accessibility (#39938) labelled Learn Dify buttons from card
  headings. Later, the catalogue allowed a missing app summary.
- `409314a4a15` fix(web,dify-ui-docs): remove tabIndex=-1 from main landmarks
  (#47830) used fragment navigation and tested the next Tab instead of
  forcing focus onto the container.
- `dfb269c1520` fix(web): remove skip link animation (#46906) — a focused link could
  remain outside the viewport while the transition brought it into view.
- `cc4bf22d077` fix(web): expose workflow parallel toggle state (#40282) — named the
  toggle and linked it to its branch using an execution ID.
- `5de4e5b3c02` fix(web): name dataset configuration actions (#40254) — named Edit and
  Remove. Locating them with `hidden: true` cannot show they are reachable with Tab.
- `adfda1a67bf` fix(dify-ui): make text and checked control focus indicators
  distinguishable (#43747) separated the outline from the checked fill.
  `fddcb252501` fix(dify-ui): align invalid and disabled control styles (#43767)
  restricted error colours to enabled controls.
- `4a8eaf16127` fix(web): expose selection state that was shown by color alone
  (#43995) distinguished the plugin being inspected from the days in a schedule.
- `1dcfe38171d` fix(dify-ui): preserve invalid focus colors and remove shadow
  transitions (#42108) — kept the error border and fill while showing focus on the group.
- `290acf1b735` fix(ui): keep scroll area focus indicator visible (#41404)
  drew the ring on the root while leaving focus on the viewport.
  `972924bb829` fix(web): enforce focus style ownership and simplify invite
  recipients (#44504) guarded primitive focus styles against caller overrides.
- `be57462a401` fix(ui): preserve visible labels in accessible names (#44589)
  kept the day number alongside the spoken date. `eac329a614f` fix(ui): align sort
  controls and stabilize overlay handles (#43864) named the combobox from its
  visible prefix and kept the selected order in the value.
  `c835e4a1fd3` fix(web): unify Custom Evaluator terminology and clarify publish copy
  (#48062) gave the add button an action name distinct from the help trigger.
- `a8f009a9656` fix(ui): align form control focus rings (#37069) — the hidden input takes
  focus and the slider thumb shows it. `0f07f46a085` fix(dify-ui): add inset focus ring to
  ComboboxChip (#47790) — ArrowLeft can move focus from the input to a selected chip.
- `47b92be2c68` fix(web): drop redundant cursor-pointer and turn click-only divs into buttons
  (SNP-1321) (#47478).
- `945503523bd` fix(web): improve debug plugin copy accessibility (#40035) — grouped each
  field with its copy button and gave the status message the same field label.
- `e7f789f185a` fix(web): hide citation measurement items from assistive tech (#40203) —
  hid the text copies used for sizing while keeping the actual references accessible.
- `764f1721b45` refactor(dify-ui): size Infotip trigger with one prop
  and 24px target (#46834) sized the icon and box together and extended
  the target with a pseudo-element. The monthly schedule places this
  trigger over the end of the last-day toggle.
- `c9e59a55908` fix(web): use concise accessible names for infotips (#42751)
  replaced text extracted from React children with references to visible labels.
- `bd0d10ac5c0` fix: use infotip for help glyphs (#36008) separated
  the last-day button from the adjacent help trigger.
- `7f633622aaa` fix(web): use popup-open selectors for trigger styles (#36471)
  switched triggers and their descendant indicators to `data-popup-open`.
  Its method selector test supplied that attribute through a mock.
- `add8fce5c59` fix(dify-ui): align read-only controls with Base UI (#45375) —
  separated opening from editing and removed commit actions while browsing.
- `ac7364bef46` refactor(web): replace fake-menu popovers with Menu and drop redundant open state
  (#47630); `c42ecb4fc60` fix(web): migrate explanatory info/question tooltips to Infotip (#47633).
- `e4f5153090f` fix(web): eliminate all jsx-a11y oxlint suppressions (#47670);
  `c04a9ae2383` fix(web): eliminate hardcoded light-only colors and fix keyboard accessibility
  (#47603) — put preview actions on a translucent dark surface. A white image can
  cover the surrounding dark backdrop when enlarged.
- `54298abf2d4` fix: improve home page accessibility (#41310) separated the
  carousel's rotation setting from the player's state during hover and focus.
- `518bd238f5d` fix: improve document list accessibility (#42826) — announced the count
  outside the conditional toolbar and named metadata actions with their target fields.
- `6b8e067e669` fix(web): stabilize IP policy dialog keyboard and focus (#46779).

**Test case.** `web/app/components/app/deploy/__tests__/index.spec.tsx` ›
"announces a failed deployment while the previous version stays running".
`web/app/components/plugins/plugin-detail-panel/__tests__/operation-menu.spec.tsx`
› "should not render the trigger when every action is unavailable".
Gap: open a GitHub menu before the repository is known, supply it, then
remove it again. Expect no detail link, one usable link, then none. Keep
the independent information action reachable throughout.
`web/app/components/app/deploy/environment-table/__tests__/activity-cell.browser.spec.tsx`
› "keeps relative time updates outside the live region".
`packages/dify-ui/src/infotip/__tests__/index.spec.tsx` ›
"keeps the %s layout box while accepting a 24px pointer target".
`web/app/components/workflow/nodes/_base/components/__tests__/field.spec.tsx`
› "names each explanation from its visible topic and keeps rich content in the dialog".
`web/app/__tests__/home-banner.browser.spec.tsx` › "keeps the whole carousel paused while the
pointer moves between slides and controls", "keeps autoplay initialized but stopped for reduced
motion so Play remains safe".
Gap: switch reduced motion on and off while mounted. With no user override the carousel
resumes. Repeat after Pause. Play must remain available and `aria-live` must stay `polite`.
Gap: in `web/app/components/workflow/nodes/trigger-schedule/components/monthly-days-selector.tsx`,
click the last-day label in German at 240px and Persian at 300px.
In Chromium a click on part of the text opens help without changing
the selection. Verify the label and the help icon separately.

Lint `jsx-a11y/interactive-supports-focus` and
`jsx-a11y/no-static-element-interactions` (`packages/tooling/lint/a11y.ts`),
`dify/no-redundant-cursor-pointer` (`packages/tooling/lint/react.ts`).
`.github/workflows/accessibility-e2e.yml`.
`web/app/components/plugins/plugin-detail-panel/tool-selector/components/__tests__/tool-settings-panel.spec.tsx`
› "switches the controlled settings and params panels with the keyboard",
"renders a settings-only real form without an orphaned tab panel".
Gap: in `web/app/components/app/configuration/config/agent/agent-tools/__tests__/setting-built-in-tool.browser.spec.tsx`,
activate Parameters with the keyboard. With only form settings the tab still opens
an empty, zero-height panel. Add one LLM parameter and check that it appears.
Gap: Tab to `AgentStrategySelector` before choosing a strategy (DIFY-UI-03).
The current popover trigger renders a focusable `div` in native button mode.
In Chromium only the pointer opens it. Verify Enter and Space separately.
`web/app/components/header/account-setting/model-provider-page/model-selector/__tests__/marketplace-section.spec.tsx`
› "keeps the install action named and focused while preventing repeat installation".
Gap: extend `web/app/components/header/account-setting/model-provider-page/model-selector/__tests__/popup.spec.tsx`
› "blocks another install while polling and refreshes only after a successful task".
During OpenAI installation the Anthropic button still appears enabled.
Clicking it does nothing until polling finishes.
`packages/dify-ui/src/input/__tests__/index.spec.tsx` › "should show keyboard focus when read-only".
`packages/dify-ui/src/date-time/date-picker/__tests__/behavior.spec.tsx` ›
"keeps read-only values in form data while allowing browsing without edits".
Gap: in `packages/dify-ui/src/date-time/time-picker/__tests__/index.spec.tsx`, edit
09:30 to 10:30 and set read-only while open. The popup shows 10 while the trigger
and form retain 09:30. Re-enable editing and confirm with and without reopening.
Only the uninterrupted session currently commits 10:30.
`packages/dify-ui/src/number-field/__tests__/index.spec.tsx` › "should surface field
invalid state on the visual group".
`web/app/components/plugins/plugin-page/__tests__/plugins-panel.spec.tsx` › "switches
between builtin and installed plugin details and clears the selection when closed".
`web/app/components/workflow/nodes/trigger-schedule/components/__tests__/monthly-days-selector.spec.tsx`
› "toggles monthly days and shows the day-31 warning".
`packages/dify-ui/src/icon-button/__tests__/index.spec.tsx` › "paints the 1px inner
contrast separator on focused primary and destructive primary icon buttons".
`packages/dify-ui/src/button/__tests__/index.spec.tsx` › "does not apply hover
styles when disabled or loading ($name)".
Gap: extend `web/app/components/app/configuration/config-prompt/__tests__/advanced-prompt-input.spec.tsx`
in a browser. With context already set, type `keep /abc`. The context option is
disabled and no option is selected. Enter and Tab currently remove `/abc` from
the parent value. Escape preserves it. Repeat with context available and verify
that accepting the suggestion inserts the token.
`web/app/components/workflow/nodes/_base/components/__tests__/node-handle.browser.spec.tsx`
› "adds and connects the intended human input branch at 25% zoom".
`web/app/components/base/image-uploader/__tests__/image-preview.browser.spec.tsx` › "keeps
action and close controls high-contrast over an enlarged white image in %s mode".
`web/app/components/billing/billing-page/__tests__/index.spec.tsx` › "enables the
manager billing link only after its URL becomes available".
Gap: return an empty or whitespace-only URL. Both currently make the anchor tabbable
in Chromium and resolve to the current page. In `web/hooks/use-async-window-open.spec.ts`,
also exercise the immediate path in a browser. The hook can report failure even when
the new tab reaches the intended URL.
`web/app/components/main-nav/__tests__/layout.browser.spec.tsx` › "skips navigation into main
via fragment navigation without capturing pointer focus on main".
`packages/dify-ui-docs/src/ui/__tests__/layout.spec.tsx` › "skips navigation
into main without letting main capture pointer focus from inputs".
Gap: record the skip link’s rectangle in the focus event. Tab and Enter still work with a
150 ms transition even when the link is entirely above the viewport at that instant.
`web/app/components/datasets/list/dataset-card/__tests__/index.browser.spec.tsx` ›
"makes the whole card the entry while footer details and tags stay separate controls".
`web/app/components/base/features/new-feature-panel/conversation-opener/__tests__/drawer.browser.spec.tsx`
› "returns keyboard focus to the edit button in the open drawer after Escape".
Gap: mount the enabled file, image and text-to-speech cards in the drawer. With
the pointer outside the card, Tab from the switch and open Settings.
All three currently mount the trigger only on hover or while open.
`web/features/agent-v2/external-agent/overview/__tests__/page.browser.spec.tsx` ›
"explains why app creation is disabled on hover and keyboard focus",
"offers workflow and chatflow creation when the agent is enabled".
`web/features/new-rag/list/__tests__/knowledge-space-card.browser.spec.tsx` › "keeps the
shared card height and tag row and hides actions from the pointer until revealed".
`web/features/agent-v2/roster/components/__tests__/agent-roster-list.spec.tsx` › "exposes each
agent card with its name, draft status, and description".
`web/app/components/workflow/block-selector/__tests__/workflow-agent-selector.browser.spec.tsx`
› "filters the active source while sharing the search and avoiding Dify requests on External".
`web/features/home/continue-work/__tests__/item.browser.spec.tsx` › "explains preview-only
access through the real notification for pointer, Enter and Space".
`web/app/components/apps/__tests__/index.spec.tsx` › "keeps nullable template
metadata editable in the real creation form". Gap: supply two templates with
different IDs and `app: null`. Each button currently has an empty name even
though the second starts a distinct request. Select it by its fallback name.
`packages/dify-ui/src/button/__tests__/index.spec.tsx` › "styles native links via
buttonVariants without changing anchor semantics".
`web/app/components/base/chat/chat/citation/__tests__/index.browser.spec.tsx`
› "fits actual citation text and the overflow control, recalculating when data and
available width change" uses Enter to expand and Space to collapse.
`web/app/components/datasets/external-knowledge-base/create/__tests__/ExternalApiSelection.browser.spec.tsx`
› "defaults to the first API and keeps the chosen API while entering the knowledge ID".
Gap: Tab to the trigger and open with Enter. No expanded state is exposed.
Escape leaves the choices open. Selecting the second API with Space updates
the name but drops focus to the body.
`web/app/components/workflow/nodes/trigger-schedule/components/__tests__/monthly-days-selector.spec.tsx`
› "toggles monthly days and shows the day-31 warning". Tab to help, open it
and dismiss it. Verify focus returns to help and the selected days never change.
Repeat while the day toggle is disabled.
`web/app/components/tools/workflow-tool/__tests__/method-selector.spec.tsx`
› "selects %s from the open menu". Also open the real menu with Enter.
Check that the background changes with `data-popup-open` and resets on
Escape without changing the selected method.
`packages/dify-ui/src/scroll-area/__tests__/index.spec.tsx` › "should isolate focus-visible
ring and scrollbar reveal across nested scroll areas".
`packages/tooling/plugins/eslint/hint-content.test.ts` › "keeps focus styling owned
by scroll areas, buttons and visible input surfaces".
`packages/dify-ui/src/date-time/__tests__/localization.spec.tsx` › "uses consistent
numerals across date, year and time views for $0.code".
`web/app/components/evaluation/components/metric-selector/__tests__/selector-footer.spec.tsx`
› "explains custom evaluators and opens workflow creation separately from adding one".
Gap: use the German catalog. Only the help trigger currently has the visible words
`Benutzerdefinierter Evaluator` in its name. The add button uses
`Benutzerdefinierten Evaluator hinzufügen`.
`web/app/components/apps/__tests__/list.spec.tsx` › "resolves URL sort %s for the control and query".
`web/app/components/datasets/metadata/metadata-dataset/__tests__/dataset-metadata-picker.spec.tsx`
› "should keep footer actions interactive until their click completes".
`packages/dify-ui/src/combobox/__tests__/index.spec.tsx` › "should transfer the focus ring
from the input group to a chip on ArrowLeft".
`packages/dify-ui/src/input-group/__tests__/index.spec.tsx` and
`packages/dify-ui/src/number-field/__tests__/index.spec.tsx` › "preserves error colors
through keyboard and pointer focus in %s". In each theme, compare against a valid
field first. Identical colors before and after focus alone can miss a lost error state.
Gap: in `packages/dify-ui/src/slider/__tests__/index.spec.tsx`, Tab to the input and check
the thumb's computed outline. The input can still receive arrow keys with the outline gone.
`packages/dify-ui/src/password-field/__tests__/index.spec.tsx` › "should reveal and mask the
value through a toggle with a constant name".
`web/app/components/datasets/metadata/edit-metadata-batch/__tests__/edit-row.spec.tsx`
› "lets keyboard users delete a named field", "allows resetting a changed field without hovering".
`web/app/components/datasets/create/file-preview/__tests__/index.spec.tsx`
› "loads the selected file through the generated endpoint and announces success".
Gap: preview `my.document.v2.txt` and `my,document,v2.txt`. Both display
as the latter name, while the two status messages preserve distinct names.
Gap: in `web/app/components/datasets/documents/__tests__/index.spec.tsx`, select two rows,
then clear selection. Check that the same atomic status region reports 0 → 2 → 0.
Check the actual bulk request separately (DIFY-WEB-08).
`web/app/components/plugins/base/__tests__/key-value-item.spec.tsx` › "associates the label
with the copy action and announces the result".
`web/app/components/tools/mcp/__tests__/headers-input.spec.tsx` › "adds and edits headers
independently and removes the intended duplicate key".
`web/app/components/workflow/run/__tests__/tracing-panel.spec.tsx` › "formats parallel
branches and supports keyboard collapse without bubbling to its parent".
Gap: mount two `TracingList` instances with the same trace and collapse the second branch.
Both region IDs currently match. Looking up the second button’s target by ID finds the
first branch, which is still visible.
Gap: in `web/__tests__/api-key-management.spec.tsx`, use two synthetic keys with the same
masked form. Both delete buttons and their confirmations currently describe the same
target. Distinguish them without exposing more of either key.
Gap: in Chromium, place `web/app/components/app/configuration/dataset-config/card-item/index.tsx`
between two buttons. Without hovering, tab through Edit and Remove and activate Remove.
Today Tab skips both actions while hovering the row makes them clickable.
Gap: make the write pending, then resolve it with `false`. Neither state should announce
success (DIFY-WEB-13). `web/app/components/plugins/base/key-value-item.tsx` currently sets
the copied state immediately.
Gap: In `web/app/components/base/chat/chat/citation/__tests__/index.browser.spec.tsx`,
check the accessibility tree before and after expanding. Each visible reference should
occur once and collapsed reference names should be absent. The existing test checks
buttons and focus, which cannot detect duplicate plain text.

### DIFY-UI-10 — Respect public module boundaries and keep component exports narrow

**Rule.** Across features, import a public entry point. Only route composition and explicitly
shared paths may reach deeper into another feature. Shared platform modules and base components
MUST NOT import product features. Pass product behaviour in through props or callbacks. Production
code MUST NOT import test helpers. Within a Web TypeScript domain, use `./` for files
in the same directory or below it. Use `@/` when a parent path would leave the domain.
The alias alone does not make a private target public.
Keep file-local helpers private. Modules MUST NOT import
each other in a cycle or re-export through barrel files. Export only components from a component
file. Define shared commands and contexts once in a module both sides can import. Pass
recursive renderers to child components as callbacks. Keep state that must survive detail
navigation above the component that unmounts.
A component shared between hosts MUST work with the providers each host supplies.
Keep a feature-specific hook in a child mounted only under that feature's
provider. Hiding the result of an unconditional hook call is too late.
Keep shared option data independent of renderer imports so a consumer can read it without
loading the component registry. Use a boolean JSX condition so a falsy number cannot render as text.
Expose collections owned by a control as `readonly` in display callbacks and selector
hooks. Sort a copy when the view needs a different order. Keep the change callback's
value type independent of the display type.
Derive passthrough props from the wrapped component. Preserve relationships between
props when narrowing them. Picking a variant and a tone separately can admit a pair
that no branch accepts. Document defaults the wrapper changes, including exceptions.
Forward the original change details so consumers can cancel a pending change.
Resolve style callbacks with the state of the part that owns them.
On a shared trigger, `data-popup-open` alone cannot distinguish an open tooltip
from an open popover. Merge the resulting classes with the defaults and
resolve conflicting utilities on every public path, including style helpers
used directly on native elements. Class order in markup cannot settle these conflicts.
Adapt UI events explicitly at a business action boundary. Passing a function
through a `() => void` prop does not strip arguments at runtime. A click event can
silently replace the default value of an optional action parameter.
Merge public and internal refs and clear both when their target goes away (DIFY-UI-14).
For selection controls, preserve the value type through the group,
its wrappers and each option. JSX children do not inherit the parent's
generic argument. Type the items explicitly or derive them from a typed
collection. At a string boundary, look up an allowed option or validate
the value before dispatch. Represent an empty selection outside the set of valid
options. A reserved string can also be a user-defined option.
When a fixed list defines the allowed values, infer their type from
the list alone. A selected value or a broadly typed callback must not
widen it. Verify that the callback accepts every item. Encode transport
conventions such as a leading minus sign at the caller.

Scope third-party style overrides to the owning component. A globally loaded adapter
MUST NOT target a shared utility class alone, even under a theme selector.

**Why.** A shared control that imports a feature pulls that feature into unrelated screens and
makes an internal rename break its callers. A cycle makes load order decide which value is
`undefined`. A numeric `{value && <X/>}` prints a stray `0`.

**Evidence.**

- `33fe3ac7ac3` — "Web: exports nobody imports are no longer exported; one conditional render no
  longer risks leaking a value".
- `ba88f8a6f08` fix: code full screen in web app cause error (#3935) moved
  the panel width subscription from a shared expansion hook to the workflow
  node wrapper. The Web App editor has no workflow provider.
- `f86b6658c9a` perf(web): split constant files to improve web performance (#26794) — moved the
  node and panel registries out of the file options module. Reading the options no longer
  brings in 42 static renderer imports. `web/docs/bundle-size.md` explains how to trace eager
  dependencies through shared helpers.
- `fb10acdf221` refactor(web): eliminate circular dependencies in workflow components
  (#47538) — injected tracing renderers into detail panels. The parent retained collapsed
  groups across navigation. A standalone list still owned its own state.
- `c47eb0d56ec` refactor(web): eliminate circular dependencies in prompt-editor (#47534)
  — moved command identity out of plugin implementations. Each plugin now opts in to
  notifications for range deletion.
- `8414caa4cb9` refactor(web): eliminate circular dependencies in datasets, model-auth, and
  plugins service (#47536) extracted a refresh function independent of React hooks.
  `2c1ba703248` refactor(web): eliminate circular dependencies in base form components (#47531).
- `c9380bc12af` refactor(web): clear react/only-export-components and no-barrel-files
  suppressions (#47671).
- `4afde06050d` feat(tooling,web): enforce no-test-imports-in-prod, prefer-relative-child-imports,
  and no-cross-domain-parent-imports (#48092) — guarded production imports and kept relative paths
  inside their domain.
- `74cfe776744` fix(web): remove unwanted border on sticky elements in dark mode
  (#31699) — limited a Monaco override to the editor. The previous selector had added a
  background and border to unrelated sticky elements throughout the app.
- `226e50fc28f` docs(dify-ui): document Dify-owned props for generated API tables
  (#47760) — kept separate button variant branches when declaring the confirmation
  button's own defaults. See `packages/dify-ui-docs/content/contributing/authoring/index.mdx`.
- `6dff7c0a856` fix(dify-ui): preserve radio value generics (#38429)
  passed the value type through each wrapper and typed the individual items.
  `a643b053688` fix(web): remove unsafe select value casts (#36007) checked
  values against the available choices before updating the model.
- `9f75925578e` fix: improve sort control accessibility and type safety
  (#44564) derived the field union from items and kept the direction
  separate. The log and document filters encode the prefix on submission.
- `55423295546` fix(dataset): fix dataset list overlay issue (#35244) —
  bound the export action directly to a menu click. The intermediate prop
  declared zero arguments but the action accepted an optional boolean.
  #35278 restored an explicit call without arguments.
- `22aff66cc0e` fix(dify-ui): preserve state-aware styling callbacks (#42631)
  forwarded popup state through both popover wrappers before merging classes.
  `dec1cb37985` fix(ui): align button spacing with design (#39990) added
  a compound size override. Only the button component resolves its conflicts.
- `a78f716216b` fix(ui): preserve Base UI callback and ref contracts (#42721) —
  forwarded switch change details and kept the page-jump button ref live across editing.
- `e742e0ec170` fix(dify-ui): improve picker type inference (#38428) —
  preserved numeric zero in segment filters. The string default picker retained
  an existing sentinel that can collide with a saved option.
- `a2acf62bf14` fix: align select and autocomplete collection contracts (#41829) —
  protected a potentially shared frozen empty selection and Autocomplete’s internal
  filter results from mutation in renderers.
- `ddfd04bf63c` feat(tooling): add dify/feature-boundary lint rule for vertical module boundaries
  (#48103) — blocked private cross-feature imports and dependencies from shared code to product
  features. `packages/tooling/plugins/eslint/rules/feature-boundary.ts` owns the exceptions.

**Test case.** `pnpm knip`, `pnpm knip:cycles`, `pnpm knip:production` from the repository root
(CI "Web and packages dead code check", "Web and packages circular dependency check", "Web dead
code check production"); lint `no-barrel-files/no-barrel-files` and
`react/only-export-components`. `dify/feature-boundary`, `dify/no-test-imports-in-prod`,
`dify/no-cross-domain-parent-imports` and `dify/prefer-relative-child-imports` run from
`packages/tooling/lint.config.ts`.
`web/app/components/workflow/store/__tests__/workflow-store.spec.ts` ›
"rejects a selector without a workflow provider".
Gap: in `web/app/components/workflow/run/__tests__/output-panel.spec.tsx`, expand
and collapse structured output without a workflow provider. Compare with a node
editor under its real store and verify that only the node reads the panel width.
`web/app/components/workflow/run/__tests__/tracing-panel.spec.tsx` › "preserves parallel-group
collapse state across iteration and retry detail navigation", "supports uncontrolled parallel
collapse when TracingList is rendered standalone".
`web/app/components/base/prompt-editor/__tests__/hooks.spec.tsx` › "does not notify the
plugin on range selection unless notifyOnRangeDelete is enabled".
`web/app/components/workflow/nodes/__tests__/panel-agent-routing.spec.tsx` › "loads only the
Agent panel variant selected by the node".
`web/app/components/base/sort/__tests__/types.test-d.tsx` checks an
unknown field with a broad callback and a callback accepting only one
field. `web/app/components/base/sort/__tests__/index.browser.spec.tsx` ›
"retains numeric identifiers through both selection and direction changes".
`packages/dify-ui/src/switch/__tests__/index.spec.tsx` ›
"lets event details cancel an uncontrolled change".
Gap: extend "should show export pipeline when runtime_mode is rag_pipeline" in
`web/app/components/datasets/list/dataset-card/components/__tests__/operations-menu.spec.tsx`.
Activate the item by pointer and Enter with `useDatasetCardActions` mounted.
Both send `include_secret: "false"`. Restoring the direct binding yields
`"[object Object]"` in both requests.
`packages/dify-ui/src/pagination/__tests__/index.spec.tsx` ›
"keeps the public page-jump ref usable after editing and focus restoration".
`web/app/components/datasets/documents/detail/completed/components/__tests__/menu-bar.spec.tsx` ›
"changes the status filter using the full status option, including numeric zero".
Gap: in `web/app/components/app/configuration/config-var/config-modal/__tests__/index.spec.tsx`,
select `__empty__` as a default and save. The option survives but the default clears.
The similar option `__empty_` round-trips.
`packages/dify-ui/src/textarea/__tests__/index.spec.tsx` ›
"should update callback styles from field state while preserving textarea variants".
`packages/dify-ui/src/popover/__tests__/index.spec.tsx` › "should provide the default popover surface".
Gap: compose one tooltip and popover trigger. Hover, then click. Only
the click should apply the popover's open style. Both set `data-popup-open`.
Gap: compare the small primary Update link in
`web/app/components/main-nav/components/help-menu/account-about-dialog.tsx`
with the matching button. In Chromium the raw `buttonVariants` result gives
9px inline padding on the link. Passing it through `cn` matches the button's 8px.
`packages/dify-ui/src/radio-group/__tests__/types.tsx` › `radioGroupInvalidTypeContract`.
In a boolean group, compare an untyped child with `value="false"` and a
typed child with `value={false}`. Both compile. Only the second produces a
boolean at the callback. The first produces a truthy string.
`packages/dify-ui/src/select/__tests__/types.tsx` › `selectMultipleModeTypeContract`
rejects writes to display values and checks the change callback separately.
`packages/dify-ui/src/autocomplete/__tests__/types.tsx` › `AutocompleteFilteredGroupsList`
checks the read-only result of `useAutocompleteFilteredItems` during package type checking.
`packages/dify-ui-docs/src/pipeline/api/__tests__/extract.spec.ts`
› "lists the branches of a discriminated union".
Gap: check `AlertDialogConfirmButton` too. With no props it should render as primary
and destructive. An accent variant should keep the default tone and reject an
explicit destructive tone at type check time.
Gap: load `web/app/styles/monaco-sticky-fix.css` with a sticky editor widget and an
unrelated `.sticky` sidebar. Toggle the theme. Only the editor should gain the dark
background and border from this stylesheet.
Gap: no enabled lint rule reports a leaked conditional render of a number.

### DIFY-UI-11 — Heavy widgets load on demand and are not in the initial bundle

**Rule.** A large dependency used on some screens only (code editor, chart library, per-node
configuration panels) MUST be loaded lazily behind a skeleton, and MUST NOT be imported
statically from a module that every route or a public page loads. Keep loading and failure
fallbacks local to the optional widget and render its latest inputs when the module arrives.
In a dialog or drawer, put the loading boundary around the deferred body so the title and
close control work even if the body never resolves. A modal must contain keyboard focus
from the moment it opens, including while its editor loads.
Trace runtime imports from every opener. A tab enum or a utility
imported from the deferred module can keep it in the initial graph.
Keep shared values in a small independent module and verify both the
initial dependency graph and the first open.
Isolate nested loads too, including a translation namespace requested only when a
picker opens. Loading the picker MUST NOT replace the surrounding form.
Keep the lazy component's identity stable across input updates. When retrying a failed import,
replace the cached rejection so later mounts share the recovered component.
Test a second activation in the same mounted view. A restored button
alone does not show that the loader can run again.
A browser can retain a failed module evaluation after application code
clears its promise. Fail a dependency of the built module once, restore
it and retry in the same page. If recovery requires a reload, preserve
unsaved work and tell the user before reloading.
For a shared runtime, check concurrent first use. One module evaluation can still
produce several instances if each caller constructs one after the import resolves.
Updating an optional integration's settings MUST NOT start its SDK. Apply the latest settings
before the first use. Distinguish a loaded module, a client that queues commands and
successful SDK setup. Settle every waiting caller if setup fails, including a queued
setting that throws. Cache a setting as applied only after its command succeeds.
Revoking consent MUST invalidate events still waiting for the SDK, including persisted
events whose deletion failed. A later grant starts a new delivery period. Check its
identity before sending, retrying or acting on an acknowledgement (DIFY-OPS-08).
To compare entry sizes, count each static dependency once per entry.
Entries can overlap, so measure the full build separately.
Check the assets a widget actually loads. An SVG can contain a
raster much larger than its display area. Compare encoded bytes,
intrinsic pixel dimensions and the rendered size at supported
display densities. A compression check measures potential savings
at the current dimensions. Check cropping, clarity and placement
in the widget after resizing or lossy encoding.
For streamed diagrams, coalesce updates before parsing. Let the supported
parser decide which inputs form a diagram, subject to the rendering policy
and resource limits. A shortcut that counts brackets or rewrites keywords
can change valid input. Update the drawing and the source available for
preview together after a successful render.
If a generated lookup replaces a runtime library, verify it against the library across the
supported range and test the fallback outside that range. When trimming a runtime's
registrations, exercise each consumer's actual renderer. A fallback can preserve the
picture while silently changing the rendering backend. A change that moves client bundle
size past the reporting thresholds explains why in the pull request.

**Why.** One static import puts megabytes of editor code into the first load of pages that never
show an editor, including the public web app. Moving that import to render time can make a
whole message disappear on a network error or leave a preview showing an earlier revision.

**Evidence.**

- `5dfd83e9abd` feat: optimize integrations initial loading (#40118)
  shared an import promise across model rows. Failure cleared the
  loading dialog but left the rejected promise in module scope.
- `ef188564f30` Mermaid analysis optimization (#18089) rewrote
  `graph TD` to `graph TDTD`. #19024 removed the rewrite and #20227
  brought it back while adding mind maps. `ba5eebf3a23` feat(mermaid):
  Rearchitect component for robustness, security, and theming (#21281)
  removed it and the bracket check that rejected `A>Next]`. A label
  containing `undefined` still prevented rendering. Since #44293 the
  widget parses the source with Pele.
- `126dee3da65` chore(web): optimize in-site notification header
  background asset (#42479) reduced the embedded PNG from 4096 × 1625
  to 720 × 285 pixels and adjusted the transform to keep its bounds.
  `57c140144ab` ci(web): check image compression savings and support
  local fixes (#42618) reports embedded dimensions. On the old header,
  a lossless trial still leaves a 2.87 MB SVG which passes a second
  compression check. The resized SVG is about 38 KB.
- `b035f3f8849` feat: convert components to dynamic imports for improved
  performance (#22614) still imported a tab enum from the DSL dialog.
  `0c3d11f9200` refactor: lazy load large modules (#33888) deferred the
  analytics provider but left a static SDK import in its utilities.
  #42857 deferred SDK loading until consent.
- `b1fbb695b2a` perf(web): lazy-load Monaco CodeEditor to drop it from public initial bundles
  (#47589) — deferred the loader configuration along with the editor in both consumers.
- `5f6bb5e6d38` perf(workflow): lazy load node configuration panels (#42970) — kept edits
  across prop updates and replaced the failed lazy component only on an explicit retry.
- `093194376f1` refactor(web): use native WASM loading for Loro (#43786)
  removed the Base64 alias. In a browser build, the collaboration runtime
  now needs a separate WebAssembly asset during module evaluation.
- `bf41e733bab` fix(workflow): preserve inline agent dialog during suspense (#43273) and
  `3febcf30519` fix(web): isolate Agent detail drawer loading (#47037) — gave each panel
  body its own Suspense boundary to keep the surrounding controls available.
- `2748769d40f` fix(web): isolate Suspense inside auto-update dialog and tool picker (#47774)
  — separate boundaries protect the page during `time` loading and the form during `pluginTags` loading.
- `ca8578aca64` refactor(web): move dialog ownership to the features that open them (#46454)
  — the external API editor defers the form. The conversation opener defers the entire dialog.
- `51940eac9c1` perf(web): lazy-load SVG code block previews (#42951) — deferred the renderer
  inside the block's error boundary and checked for edits while the import was pending.
- `e9550e50d00` fix(web): reduce chart and syntax highlighting bundles (#42845) — registered
  only the line chart features needed by Overview and Agent monitoring. Their drawing
  backends differ. The general Markdown chart renderer still loads separately.
- `8300811b8c7` perf(web): replace runtime pinyin with provider initials lookup (#42861) —
  moved the library to generation and tests, comparing every supported character's group
  against the original function and checking that the fallback group still sorts last.
- `aad0b3c157b` build: include vinext in docker build (#34535) — moved ELK out of the
  shared utilities export and constructed it on first layout. Child layouts run in parallel.
- `bc716020c71` perf(web): load Zendesk on support intent (#41653) — queued the latest value
  per field without loading the script. Concurrent opens share one request and apply the
  fields before showing the widget.
- `26de7464123` fix(web): match Zendesk widget to the Console theme (#46743) and
  `e7546cb18c2` fix(web): sync Zendesk widget locale with Console language (#47611)
  — a failed theme or locale command leaves that setting retryable and still allows opening.
- `7feebe34050` fix(web): defer Amplitude SDK loading until analytics consent (#42857)
  — rechecked consent after import and shared setup across callers. The ready flag
  records that initialization was requested.
- `dfe396fb649` fix: separate WebApp analytics from console page tracking (#41251)
  — isolated the WebApp client and checked the opt-out flag on both sides of its import.
- `c6ca3950421` fix(web): make registration tracking consent-safe and retryable (#41365)
  — invalidated old registration retries and acknowledgements by generation and
  removed the pending marker on denial.
- `c4668ced47f` perf(web): reduce eager loading of feature dependencies (#46145) — split
  calendar locales and the CSV parser, then grouped virtual client references by source path
  to avoid counting shared chunks twice. See `web/docs/bundle-size.md`.

**Test case.** `.github/workflows/web-bundle-size.yml` (compares client JS and CSS of the base
and merge commits and comments past the thresholds);
`web/scripts/__tests__/bundle-analysis.spec.ts` ›
“deduplicates cycles and shared dependencies without following dynamic edges”.
`web/app/components/base/markdown-blocks/mermaid-diagram/__tests__/rendering.browser.spec.tsx`
› "coalesces source updates and keeps the last valid diagram through an incomplete update",
"recovers from invalid initial input and previews the last successful source".
Gap: render `graph TD` with `A-->B`, then `graph LR` with `A>Next] --> B`,
then label A with the literal word `undefined`. Verify the requested direction,
edge and visible label after each change. A stale drawing can still contain B.
`packages/image-resources/check-image-resources.test.ts` ›
"large incompressible PNG passes regardless of absolute size" and
"keeps declared SVG units and missing dimensions distinct from raster pixels".
Gap: render `web/public/in-site-message/header-bg.svg` in the
notification at normal and double pixel density. Verify the visible
crop and inspect the embedded dimensions even if the checker passes.
`web/app/components/header/account-setting/model-provider-page/provider-added-card/__tests__/model-list.dynamic-import.spec.tsx`
› "clears the loading dialog and reports an error when the modal module cannot load".
Gap: replace the failing loader with a working one and click the enabled
action again. The second click reports the old failure without calling
the replacement. A fresh import in the same test reaches it.
Gap: reach one dialog through a dynamic import and a static value
import. Verify the static path disappears when the value moves out.
Open the dialog on each tab and check the selected tab.
`web/app/components/workflow/nodes/__tests__/lazy-panel.spec.tsx` › "loads only when selected
and preserves an unsaved edit when node props update", "retains a successful import retry across
a panel reopen".
`web/app/components/workflow/nodes/agent-v2/components/__tests__/agent-roster-field.spec.tsx`
› "keeps the inline dialog close control available before its workspace loads".
`web/app/components/workflow/nodes/agent-v2/components/__tests__/agent-roster-field.browser.spec.tsx`
› "keeps Agent settings and drawer controls visible while drawer content loads".
`web/app/components/header/account-setting/__tests__/update-setting-dialog-suspense.browser.spec.tsx`
› "keeps the background page visible while the time namespace loads on dialog open",
"keeps the auto-update form visible while the pluginTags namespace loads on tool picker open".
`web/app/components/datasets/external-api/external-api-modal/__tests__/loading.spec.tsx`
› "keeps focus inside the dialog while the editor code is loading".
`web/app/components/workflow/collaboration/core/__tests__/collaboration-manager.runtime-loading.spec.ts`
› "does not open a socket after a runtime import failure and can retry a successful import"
replaces the failing module mock. Gap: return 503 for only the first WASM
request in a Chromium build test. Retrying with the same manager and then
a new one made no second request and opened no socket. Reloading the page
retried the asset and reached the transport.
Gap: in `web/app/components/base/features/new-feature-panel/conversation-opener/__tests__/drawer.browser.spec.tsx`,
delay the first editor import. Press Enter on Edit opener, then Shift+Tab and Space.
The drawer switch turns off. Resolving the import still opens the editor.
`web/app/components/base/markdown-blocks/__tests__/code-block-loading.browser.spec.tsx` ›
"loads rich runtimes on demand and renders the latest message received while each chunk was pending".
`web/app/components/base/markdown-blocks/__tests__/code-block-load-error.browser.spec.tsx` ›
"contains a failed %s runtime without losing the surrounding message".
`web/app/components/base/line-chart/__tests__/echarts.spec.ts` ›
"renders the %s dataset with the registered line-chart runtime".
Gap: both cases explicitly select SVG. Removing `CanvasRenderer` still passes both.
Mount `web/features/agent-v2/agent-detail/monitoring/chart.tsx` in a browser and check
that the line is drawn on canvas. Without the registration it falls back to SVG.
`web/app/components/workflow/block-selector/__tests__/utils.spec.ts` › "preserves the pinyin-pro
grouping of every supported Chinese character", "sorts letters alphabetically and places the
fallback group last".
`web/app/components/base/zendesk/__tests__/script.spec.tsx` › "does not insert the SDK script
until loading is requested". `web/app/components/base/zendesk/__tests__/runtime.spec.ts` ›
"flushes only the latest pending value for each field", "opens the widget even when
applying the initial locale throws".
Gap: queue a field and throw on `conversationFields` during opening. The runtime
already says ready. The first open stays pending and a second returns the same promise.
`web/app/components/base/amplitude/__tests__/init.spec.ts` › "allows a later initialization
attempt after SDK setup fails" covers a synchronous exception.
Gap: return a pending SDK initialization handle and reject its promise later. Subscribers
currently see ready before settlement and the next request skips setup.
`web/app/components/base/amplitude/__tests__/web-app-client.spec.ts` ›
"drops a pending event when consent is withdrawn before initialization completes".
`web/app/components/base/amplitude/__tests__/registration-tracking.spec.ts` ›
"isolates a new registration flush after %s while the old SDK acknowledgement %s".
Gap: revoke consent and grant it again before the WebApp import resolves. The SDK
receives both the old event and the new one. Repeat for a pending registration,
making storage unavailable only during revocation. The next flush also replays
the old marker. With successful removal only the new registration reaches the SDK.
Gap: in `web/app/components/workflow/hooks/__tests__/use-workflow-organize.spec.tsx`
use the real engine with three nonempty loops. Cold layout currently constructs three
instances. Verify one shared instance, all three child layouts and the parent layout.
`web/scripts/__tests__/bundle-analysis.spec.ts` › "groups feature client references by source
path and counts their shared chunks once".

### DIFY-UI-12 — Use one component tree across widths and reading directions

**Rule.** A responsive surface renders one component tree; CSS decides how it looks at each
breakpoint. JavaScript reads the width only for behaviour CSS cannot express, through
`@langgenius/dify-ui/use-media-query` at the Tailwind breakpoints. Do not render a different
tree per breakpoint, copy the media query into state, or use width as a device check
(`isMobile`). Preserve the identity of a running operation across breakpoints. Replacing
its component can replay a start command even if both layouts look identical.
When adding a panel changes the number of rows, keep each existing session under
the same parent with its own stable key. Match physical transforms to the direction
of the layout when a logical inset moves the origin.
If results move into a drawer, verify that every submission path still exposes the
result and a visible error on failure (DIFY-WEB-07). A screen reader announcement
alone can leave the visible page unchanged.
For fields in a resizable panel, choose the layout from the panel's available
width. Test just below and at the switch with longer labels and larger text.
Minimum widths and controls must fit together in the new layout.
If a pixel breakpoint changes a layout sized in `rem`, verify that wrapped
text still clears any absolutely positioned controls at a larger root font size.
For a warning or address that must remain readable, check every line
against the box that clips the content. After replacing a wrapper with
a shared component, the text's immediate parent may grow while an
outer panel still clips the last lines.
A grid column's minimum MUST fit the space left after padding, even for a single
card. Measure the outer scroll area and the action at the card’s far edge too.
Measure the container that owns the content. Resolve it from the mounted instance.
A document-wide selector can attach every observer to the first copy of the panel.
When collapsing a selection into a count, reserve room for the count at its actual
digit width. Keep hidden items measurable as the container grows, and keep the full
selection available to the picker and its accessible name.
For adjacent resizable panels, use the same bounds for opening, dragging and keyboard
resizing. Include gaps in the space budget. Decide which region yields when the sum
of the minimum widths exceeds the container.
Directional controls MUST use the effective reading direction for positioning,
arrows and gestures. Verify a local direction override within the opposite direction.
A mapping arrow MUST point from source to destination in the rendered layout.
Isolate left-to-right identifiers such as email addresses and URLs
from the surrounding direction. Check their visual order during entry,
after selection and in the saved row. A correct accessible name and
request value do not establish the order of the displayed characters.
Prefer logical inline start and end for spacing and alignment.
When spacing animates, match the transition to the edge that changes.
Check the motion as well as the final positions in both directions.
A shared CSS default MUST preserve explicit alignment from content. Check
both HTML attributes and the styles emitted by the renderer. They have
different priority in the cascade.
An overflow fade should become opaque towards the clipped edge. Match its end colour
to the underlying surface as focus and theme change.
Safe-area insets describe physical edges. When a control moves from
right to left, use the inset of its new edge. Verify both reading
directions with unequal left and right insets.
Keep generated content inside its container. Wrap prose at word boundaries where possible
and allow a long token to break. If a formula or code block still needs more width, give
that block its own horizontal scroll area. In a height-constrained dialog or picker, reserve
space for fixed controls and let the body scroll within the remaining height. Account for
warnings that appear after opening. Verify both ends of the content are reachable.
Centering an oversized child can place the first lines before the scroll origin.
Check the text inside each control too. Wrapping a list of buttons does not wrap their labels.
For a virtual list, match each row’s position to its rendered height and gap, including
separators and loading rows. Check the hit target after a font size change. If the
height limit comes from a parent, provide a fallback for hosts that omit it.
Preserve page zoom. Scope edge-to-edge rendering to routes that account for safe areas
on every edge. Check both default and expanded overlays against the available viewport.
When centering a canvas target, resolve its position in canvas coordinates
before applying zoom and the viewport translation. Use the measured absolute
position or accumulate parent offsets once. Check the resulting target bounds
inside the unobscured area from every navigation entry point.
For panning, compare the transformed image and container in viewport pixels.
`getBoundingClientRect()` already includes the scale. Apply pointer movement
in those same units and clamp travel to zero on each axis that fits.
For a draggable launcher, reserve room for the button and the gap on the
chosen side of its current position. After dragging and expanding, check
the settled rectangles and which element receives a click.
A portal escapes its parent’s clipping. It still needs a placement that fits when a
neighboring panel leaves less room than the popup’s width.
A minimum size can override a responsive maximum. Keep scrolling local to the content
that needs it. If a shell must never scroll, use `overflow: clip` once its controls fit.
An `overflow: hidden` box can still scroll programmatically. Cap auto-growing fields
before they crowd out adjacent controls. Keep the entire value editable and scrollable.
When a table overflows, give its scroll region a name and keyboard access.
Verify that arrow keys move the viewport and that the region adds no extra
Tab stop once all columns fit.
When scrolling clips an ordinary popup's anchor completely, hide the popup and disable
pointer input until the anchor returns. Keep an independent exit such as Skip reachable
if the overlay owns a longer interaction that continues without the target.
A dismissed notification MUST release its hit area when the exit starts. Check any
pseudo-element bridging the gap between stacked items as well as the card itself.
Limit these bridges to actual gaps. Test beyond both ends, even for a single item.
When panels overlap, contain each region's stacking context. Check the hit target
inside the actual intersection while both are open and after the top one closes.
Keep the empty space around a floating toolbar transparent to clicks.
Reserve space for overlay scrollbars and test the exposed edge of adjacent
controls while the scrollbar is active. A click at the centre can still work.

**Why.** Swapping subtrees at a breakpoint drops focus and local state when the user zooms.
Mirroring only the layout can leave a menu opening off screen or a swipe going the wrong way.

**Evidence.**

- `web/docs/responsive-layout.md`.
- `445497cf892` add svg render & Image preview optimization (#8387)
  multiplied the measured image dimensions by the zoom again and scaled
  the translation too. #44274 fixed both while adding a real drag test.
- `276c02f341b` feat: Variable click jumps to source node (#13623)
  used the node's local position in three jump handlers. #47264 accounted
  for ancestors in `setupScrollToNodeListener`. Variable tags still set
  the viewport directly, bypassing that correction.
- `14d8eecea62` fix: improve dataset settings accessibility (#42796)
  replaced a fixed-height warning and measured each rendered line in
  a narrow column. The shared Alert introduced in #45268 puts another
  wrapper between the title and the clipping boundary.
- `3a37b0884e2` fix: collapse overflowing tags on agent and app cards (#47647) —
  measured each chip and possible count width. A narrower viewport could give
  a card more space when the grid lost a column.
- `befe7ec269e` fix(web): improve card grid responsiveness (#38263) — moved to
  auto-fill with a fixed minimum. `b5982927de9` fix: align main navigation card grids
  (#41167) capped that minimum at the available width in the shared navigation grid.
- `7d92097526f` fix(dify-ui): improve select and status dot accessibility
  (#39971) bounded the popup's minimum width by the space available, even
  when the trigger was wider.
- `79e962d6647` fix: improve retrieval testing accessibility (#42785) — announced the
  current result or error and removed stale counts. Only one success path opens the drawer.
- `2ba89d0deba` fix: chatbot not show all in small screen (#765) — capped the bubble to
  the viewport. `f0ca828544b` fix: fix embedded chatbot styles on a relatively wide screen
  (#19030) — capped the expanded width at 40rem but retained a 24rem minimum.
- `2bc0fad3de6` fix(web): float embedded bubble above toggle button and add
  chat action tooltips (SNP-1412) (#47948) reserved the configured button height
  and gap. The frame cannot inherit the offset set on its sibling during a drag.
- `a88c15c906f` fix(web): align viewport and overlay accessibility (#37142) — removed the
  global zoom restriction. `88a564d20cb` fix(web): scope viewport-fit=cover to human-input
  pages (#45624) — limited the opt-in to forms with padding for all four safe-area insets.
- `c39d8f954e9` fix: word break in en and other languages (#385) — stopped splitting ordinary
  words in Markdown. `422bb4d4bb2` fix: fix https://github.com/langgenius/dify/issues/27939
  (#27985) — allowed inline math to wrap and kept overflow inside display equations.
- `a616bf3129e` Fix/long more suggestion not see all (#272) — centered suggestions only
  when the list fit. Otherwise the start of the first item was unreachable.
- `0b11d34d4ba` fix(web): align web app sidebar spacing (#41425) — changed the rendered
  app and skeleton heights together with virtual row spacing and the separator estimate.
- `28818f2e2a0` fix(web): constrain dialog overflow layouts (#36302)
  — reserved the model dialog's footer and let the selector list shrink.
  The GitHub installer still centred an oversized child inside the scroller.
- `491061b8f42` fix(web): keep Add model dialog footer visible when form overflows (#35490)
  — let the form body shrink. `49e74e2f58a` fix: prevent the model selector footer from covering
  options (#39668) — moved the credit warning into the scrollable list area.
- `283df2c8339` fix(web): clip settings dialog overflow so it cannot scroll sideways
  (#46714) — prevented horizontal scrolling on the dialog shell. `50dd80c6d0f` fix(web):
  prevent horizontal overflow on agent access page (#48211) — let the page shrink and
  kept horizontal scrolling on the wide references table.
  `6634ed6366f` fix: improve IP Policies accessibility (#44548) labelled the
  scrolling viewport and tested it inside Settings at two widths.
- `d5c0e927c6d` fix(web): stop chunk length/overlap inputs collapsing to an unusable
  width in narrow containers (#39600) — stacked the fields below a container threshold
  and reserved a minimum width for each numeric input.
  `81c3aa2d7e5` fix(web): improve explore banner responsiveness (#38899)
  switched to container queries and shared pagination across slides.
- `32a2d81a6cb` fix(web): prevent long segment summaries from shrinking the editor (#40780)
  — let a summary scroll inside six lines while retaining the full text.
- `edeaac5d4ec` fix(web): style issue of add input field panel in human
  input form co… (#37102) — the host measured space beside the workflow
  panel. The field editor used that limit for its scrollable body.
- `267b34caaf6` fix(web): keep HITL input-field save button visible in the edit dialog (#38007)
  — added a viewport fallback outside the shortcut popup that supplies the height variable.
- `52e9bcbfdb7` fix(web): improve floating UI positioning when scrolling (#24595) (#24782)
  — tracked clipping inside the workflow container. `6af1bb709b7` fix(dify-ui): hide
  positioners while their anchor is hidden (#43935) — shared the visibility and pointer
  guards across primitives.
- `f193e9764ef` fix: Optimize the workspace panel width calculation (#22195)
  moved preview width into shared state so opening the node panel could shrink it.
  Both panels have a lower bound, even when the canvas cannot keep its own reserve.
- `23917c7b3ed` fix: agent app log detail modal not display well (#38014) — the log
  detail page opens a viewport-bounded dialog. Debug still computes the inspector's
  position from the space beside the chat.
- `ead7709a8a3` fix(web): keep docked workflow panels above the minimap (#47919)
  — isolated the toolbar, bottom controls and side panels. At narrow widths a
  minimap inside the controls could otherwise intercept input over a docked panel.
- `879869d3e35` fix(web): fix checkbox unselectable bug & optimize document-list/app-annotation
  styles (#28244) — confined pointer input to the action bar within its full-width wrapper.
  `0efc98213af` fix(web): make document metadata panel scrollable (#43621)
  reserved a gutter for the scrollbar beside Remove and Save.
- `484633d261c` fix: prevent exiting toasts from blocking page clicks (#38063) —
  disabled pointer events on the exiting card and its `::after` bridge.
  `6fa9c14490e` fix(ui): stabilize toast stack interactions (#40970) moved
  the bridge above each card to free the space below the stack.
- `765e6338d21` fix(plugin): prevent install dialog error overflow (#41561) — wrapped
  long errors and reserved the footer, but the scrollable body still centers the message.
- `fe54b2ab67d` fix(dify-ui): draw the drawer hairline as a ring and drop
  DrawerContent padding (#45651) moved spacing into callers. Two task drawers
  changed to logical padding but kept the left inset on inline start even
  when that side was on the right.
- `40955e72a9a` fix(web): align card tag masks with design tokens (#42074) — made
  gradient stops follow the card surface. Both themes kept a physical gradient angle.
  `25914c1bfaf` fix(dify-ui): mirror Alert halo gradient in RTL (#48335) — reflected
  the angle around the vertical axis when the icon changed sides.
- `1d50d75d182` fix(web): swap evaluator mapping sides and show metric infotip
  on cards (#46537) placed the output before the evaluator input in a flex row.
  The arrow between them remained a right-pointing glyph.
- `84975556f39` fix(web): inherit text-align on th in preflight (SNP-1319)
  (#47469) — aligned plain headers with their cells but overrode `align`.
  `e386d70e7ee` fix(web): preserve th align attribute and inherit font-weight
  in preflight (SNP-1331) (#47521) limited alignment inheritance to headers
  without that attribute. Streamdown emits inline styles that already won.
- `a82b55005b8` fix: resolve sidebar animation glitches and layout shifts in app
  detail page (#23216) (#23221) — kept labels mounted during collapse. The
  current label uses inline-start spacing but transitions only the left margin.
- `84f15414698` refactor(web): normalize logical CSS in member and token
  forms (#44638) isolated addresses and links inside direction-aware
  layouts. The recipient chip in the invitation form still inherits
  the surrounding direction.
- `53c998abd7b` fix(web): synchronize locale direction and support RTL primary pages (#44621) —
  synchronised document direction with the component provider and carousel gestures.
- `30b564aa68a` feat(dify-ui): support RTL in Toast and drop physical offset.right (#47913) —
  placed the notification at the inline end and mirrored its dismissal gesture.
- `891218615ed` fix: window size changed causes result regeneration (#1908) — kept one
  text generation result mounted as its presentation changed between panel and overlay.
  `68406b9906a` fix: multiple model configuration clear conversation by rerender (#2286)
  kept the same keyed model list when a fourth panel required a second row.
- `4fdf900f2a0` fix(web): keep marketplace catalog focus when the header slot hides on resize
  (#47097) — focus was lost when a breakpoint swapped the element that held it.

**Test case.**
`web/app/components/base/image-uploader/__tests__/image-preview.browser.spec.tsx`
› "zooms and pans without exposing blank edges, then recenters when zoomed out".
Gap: zoom until only the width exceeds the frame. Drag diagonally and verify
the vertical center stays fixed while the horizontal edge stops at the frame.
`web/app/components/workflow/utils/__tests__/node-navigation.spec.ts`
› "locates a nested source using canvas coordinates: $positionAbsolute".
Gap: Ctrl-click `VariableTag` in a 1000 × 800 canvas at zoom 2 with 400px
reserved on the right. A 200 × 100 source at (50, 80) centers at (300, 400).
Put it inside a parent at (450, 450). Its center now projects to (1200, 1300)
because the viewport transform stays the same. Repeat through the reference
picker and prompt editor, before and after measurement.
`web/app/components/datasets/settings/form/components/__tests__/reflow.browser.spec.tsx`
› "keeps the full upgrade warning inside its panel after selecting High Quality".
Gap: restore a 40px height on the outer warning at a 220px column width.
The title still fits its immediate parent. Check all four lines against
the warning itself and verify the test detects clipping.
Gap: render three long slides in `web/features/home/banner/banner.tsx` at
995px and 996px. With an 18px root font, the wider layout wraps the description
under the controls. Chromium hit tests on its text reach Pause and all three
page buttons. At 16px both widths keep the description clear.
`web/app/components/header/account-setting/members-page/__tests__/invited-members.browser.spec.tsx`
› "lists everyone who has not joined yet as invited in the members table".
Gap: enter `123@example.com` and press Enter in a right-to-left layout.
Chromium displays the chip as `example.com@123`. The submitted value
and the resulting row both retain the original order.
`web/app/styles/__tests__/preflight.browser.spec.tsx` › "preserves explicit HTML
align attributes on th while still allowing utility overrides", "follows RTL document
direction like body cells".
`web/app/components/rag-pipeline/components/panel/input-field/__tests__/overlay.browser.spec.tsx`
› "keeps docked side panels above the minimap at a narrow width".
`web/app/components/workflow/panel/__tests__/panel-width-integration.spec.tsx`
› "reserves room for the selected node, releases it when closed, and clamps the preview
when the canvas shrinks".
`web/features/agent-v2/roster/__tests__/external-roster-tags.browser.spec.tsx` ›
"collapses tags that do not fit and keeps all five selected in the picker".
Gap: also resize past the transition from +9 to +10 and back. Verify the entire
count fits and the last visible chip returns.
Gap: in `web/app/components/datasets/create-from-pipeline/list/__tests__/customized-list.browser.spec.tsx`,
render the 320px fixture with English messages. The template grids have 192px available.
Their 296px tracks push More 23px past the visible edge. Applying the shared grid rule
to both grids keeps the button inside and the scroll width at 320px.
Gap: extend `web/app/components/base/chat/chat/citation/__tests__/index.browser.spec.tsx`
with two chats. Resize each independently. A 90px answer shows three rows of citations
when the first answer is 560px wide. With the widths swapped the wide answer hides
all three behind the overflow button.
Gap: in `web/app/components/base/agent-log-modal/__tests__/index.browser.spec.tsx`,
use a 700px viewport and the width Debug computes for a 350px chat. The inspector
starts at −146px. Tracing passes the visibility assertion but its center is outside
the viewport. The floating dialog starts at 8px and the same hit test reaches Tracing.
Gap: keep both panels open while shrinking the editor. At 1200px two 400px panels
occupy 804px together. At 1000px only 196px remain. Check the exposed canvas and
its controls in a browser as well as the separator values.
`packages/dify-ui/src/select/__tests__/index.spec.tsx` › "should keep long options
inside a narrow viewport", "should preserve an explicit popup width when the
viewport has enough space".
Gap: in `web/app/components/base/chat/chat/try-to-ask.tsx`, render a 120-character
unbroken suggestion in 280px. Its button fits but clips both ends of the submitted text.
`web/features/new-rag/documents/detail/__tests__/page.spec.tsx` › "virtualizes long trees
and bounds their accessible labels" uses a virtualizer double.
Gap: render `web/features/new-rag/documents/detail/chunk-tree.tsx` in a browser at 16px
and 20px root font sizes. With 80 rows the buttons stay separate. With 81 at 20px the
35px rows start 30px apart. Clicking near the bottom of the first hits the second.
`web/app/components/plugins/marketplace/home/__tests__/home-catalog-handoff.browser.spec.tsx` ›
"keeps real catalog links keyboard-operable as the mobile header appears and disappears".
`web/app/components/share/text-generation/__tests__/text-generation-result-panel.spec.tsx` ›
"renders the single execution for the current inputs without batch controls".
Gap: cross the breakpoint and back while the original stream is pending. Expect one start
and display that stream’s result. Keying the panel by width starts three requests.
`web/app/components/app/configuration/debug/debug-with-multiple-model/__tests__/index.spec.tsx`
› "sends one question to both configured models and keeps their streamed answers and conversations separate".
Gap: duplicate a model twice, then send again. Expect two original conversation IDs and two
new sessions. At 1100px, also check that the second column is reachable. The current
positive horizontal transform moves it outside the scrollable area in RTL.
`packages/dify-ui/src/toast/__tests__/index.spec.tsx` › "should anchor to the inline-end edge,
mirror chrome, and dismiss leftward in RTL", "should let pointer events pass through a
toast while it is exiting", "should not intercept pointer events below a collapsed
top-anchored stack".
Gap: hit-test 4px above and below one toast and a collapsed or expanded pair.
The upper point still hits a toast. Disabling only the front card's bridge
frees that point while keeping the gap between expanded cards interactive.
`web/app/components/base/markdown-blocks/mermaid-diagram/__tests__/diagram.browser.spec.tsx` ›
"contains diagrams even when source configuration requests a fixed width".
`web/app/components/datasets/documents/detail/completed/common/__tests__/summary-text.browser.spec.tsx`
› "bounds long summaries to six lines while keeping their full content scrollable".
`packages/dify-ui/src/dialog/__tests__/index.spec.tsx` › "should scroll long content inside
DialogBody while keeping the dialog surface fixed".
`packages/dify-ui/src/coachmark/__tests__/index.spec.tsx` › "follows a target inside a
scroll container and keeps Skip reachable after it scrolls away".
Gap: in `web/features/new-rag/documents/tasks/documents-drawer.tsx` and
`web/features/new-rag/documents/detail/tasks/drawer.tsx`, set left and right
insets to 40 and 8 pixels with 24 pixels of base spacing. Check that the
physical padding stays 64 and 32 pixels respectively when direction changes.
The close button's inline-end offset should change from 32 to 64 pixels.
`packages/dify-ui/src/alert/__tests__/index.spec.tsx`
› "mirrors the background halo gradient direction in RTL".
Gap: render `web/app/components/evaluation/components/custom-metric-editor/mapping-row.tsx`
with an agent output. Switching to RTL reverses the fields but leaves the arrow
pointing back at the source. Verify the painted direction as well as field positions.
Gap: put the LTR alert inside an RTL section. Its layout returns to LTR but its
halo stays at 252° instead of 108°.
Gap: in `web/app/components/datasets/create/step-two/components/general-chunking-options.tsx`,
switch the fields' container from 551 to 552px at a 24px root font size. In German
the overlap stepper moves outside the card. In English it stays inside.
Gap: in `web/app/components/datasets/list/dataset-card/__tests__/index.browser.spec.tsx`,
overflow the tags, then Tab onto the card link. In both themes the gradient tracks the
surface colour but still fades to the right when the mask moves to the left in RTL.
Gap: collapse a link in `web/app/components/app-sidebar/nav-link/__tests__/index.browser.spec.tsx`
with motion enabled. The label currently animates opacity in both directions
but only animates spacing in LTR. Inspect the running transitions in Chromium.
Gap: repeat the toast swipe test with `dir="rtl"` on the document alone. Without
`DirectionProvider`, the card sits on the left but accepts a rightward dismissal. Also hit
test just above an exiting card without injecting test styles for `pointer-events`. The
card centre stays clickable through the overlay even if its `::after` still blocks the gap.
`web/app/components/datasets/hit-testing/__tests__/index.spec.tsx` › "submits external
retrieval settings and renders external results". Gap: run both providers at 390px. A
failure currently leaves only a visually hidden status. Retry with one result. Only
internal retrieval opens the drawer. Widening the viewport reveals the external result.
Gap: in `web/app/components/plugins/install-plugin/install-from-github/__tests__/background-update.browser.spec.tsx`,
return a multiline upload error longer than the dialog. Check its first line at minimum
scroll and last line at maximum scroll. Chromium currently cannot reach the first line.
Gap: in `web/app/components/header/account-setting/__tests__/billing-focus-obscured.browser.spec.tsx`,
set the outer shell's `scrollLeft` to 200 at a 320px viewport. Expect zero, and verify the
inner viewport can still reach its last control. On the Agent access page, scroll the
references table to its last column without moving the page.
`web/app/components/header/account-setting/ip-policies-page/__tests__/index.browser.spec.tsx`
› "keeps policy data readable and keyboard scrollable inside Settings at 320 px",
"keeps Add clear of Settings Close at 320 px and preserves the desktop action order".
`web/app/components/datasets/documents/detail/__tests__/metadata-panel.browser.spec.tsx`
› "keeps edit controls clickable beside the metadata scrollbar and reaches the last field".
Gap: scroll a row checkbox under the blank part of the floating action bar.
Activate the checkbox, then use Cancel on the bar. Verify both targets in a browser.
Gap: scroll a popover trigger fully out of its container, verify the popup is invisible and
its positioner has `pointer-events: none`, then scroll back and activate its button.
`web/__tests__/embed.spec.ts` › "should position the bubble window above the toggle button"
checks inline styles. In a 1280 × 800 viewport the initial gap is 12px. Drag the
button centre to y=350 before opening. The frame ends at y=966. At y=450 the
frame overlaps the button, which still receives clicks at its centre.
Gap: At 360 × 600 CSS pixels open and expand the bubble with both `web/public/embed.js`
and `web/public/embed.min.js`. Its controls MUST remain reachable. The expanded iframe
currently starts 40px left of and 56px above the viewport.
`web/app/components/base/prompt-editor/plugins/shortcuts-popup-plugin/__tests__/index.browser.spec.tsx`
› "keeps panel-adjacent actions inside the viewport and clear of the workflow panel".
Repeat with the field editor and a narrower window. Check the hit targets
for Cancel and Insert as well as the outer rectangle.
Gap: open the same long human input form from both the shortcut popup and edit dialog.
Scroll to the last option and save without moving the footer off screen.
Gap: open the picker in a short viewport, show the credit warning and select the last option
above the footer. Check a narrow Markdown container with ordinary words, one long token and an unbreakable
equation. Only the equation should need horizontal scrolling. No lint rule flags conditional
rendering on a media-query hook.

### DIFY-UI-13 — Give the focused control first use of keyboard and clipboard events

**Rule.** A shortcut MUST be scoped to its owning surface and invoke the same action as its
visible control. If a field commits on blur, compare the submitted values with
focus still in that field. A shortcut can reach the same handler without
committing the pending edit. Commit or validate it before either submission.
A parent MUST respect events already consumed by a child and leave native
editing commands to the editor. Only suppress the browser default for events the handler owns.
While a modal owns the keyboard, suspend background shortcuts and handle its opener
inside the modal. Check a different background shortcut before, during and after the
modal session. Consuming the opener alone cannot establish isolation.
In a chat editor, preserve native text paste even when the clipboard also offers a file.
File-only paste, drop and browse MUST respect the same limits for that input. Use the
configured limit for each file type in every mode. Count pending reads against the
total before starting asynchronous work. Release that capacity if reading fails.
Disabling a drop area invalidates unfinished directory reads, even if
it is enabled again before they finish. For a still active drop, apply
the current limits when the files arrive.
Disabling uploads MUST also block retrying a failed file. Check the
uploader on its own and inside a disabled fieldset, which can block
the click even when the uploader still accepts it.
Apply the same policy to default attachments and replacements. Wait for
the applicable upload settings before accepting a file or rejecting it
for size. Preserve the last valid selection when a replacement fails.
The server still enforces its own limit before storage.
Route each accepted file through the same processing path regardless
of how it was selected. When the input supports both cropping and
preserving animation, represent the selection as either the original
file or a crop of the current image. Only one may reach the upload.
Scope capability checks to the feature
they govern. An image capability check MUST NOT discard an accepted document on send.
When choosing a file starts an action, capture
the `File` and reset the native picker so choosing the same file again can retry the action.
For Copy, speech and annotation, derive the public answer once. When a
stream stops early, use only message parts intended for the user. Keep
these actions unavailable if only internal activity is present.
When suppressing duplicate text for display, preserve the public source
for these actions. Equal text does not make an internal field public.
For an action restricted to completed output, check completion
and content independently. Verify availability for empty and
nonempty output in each state. A clipboard helper can resolve to
`false`. Wait for a positive result before announcing success
(DIFY-WEB-13).
Tie copy feedback to the value sent to the clipboard. Clear it when
the value changes. Ignore a late success for a previous value.
A direct command such as Duplicate MUST act on its explicit target or current selection.
Pass that snapshot directly to the operation. Do not reacquire it from the system clipboard.
If a nested popup handles its own keyboard navigation, stop its keys at the popup boundary
without cancelling native text input. Scope that isolation to the nested use.
During input method editor (IME) composition, leave Enter, Escape and Backspace to
the IME. Suppress competing actions in the underlying control too, such as deleting
a selected recipient when the text input is empty. A pending callback from a previous composition MUST NOT enable
submission during a new one. A search field can display intermediate text locally and commit the
whole field value once composition ends. Outside composition, a clearable search field owns
Escape while it has text and leaves the key to the enclosing surface when empty. Clearing by
pointer or keyboard MUST keep the field focused.
For an editor that commits on Enter or blur, keep keyboard steps provisional until
commit. Commit a valid final value once, including when Enter triggers blur. Escape
or disabling the editor cancels the edit. Leave an outside click and its focus intact.
A pause in typing does not confirm a draft. If confirmation schedules
work, settle the editor immediately or make cancellation invalidate
that work. Restoring the old text alone leaves the callback live.
For keyboard reordering, keep a preview tied to the source list. Cancel it on replacement.
When a pointer action ends the preview, preserve its target through pointer release.
Restoring the original order on blur can move the pressed button before the click.

**Why.** The same key can format text and toggle a sidebar, or accept a candidate and submit a
half-written form. Committing just the composed fragment loses the text already in the field.
A clipboard write can fail or still be pending when a following read returns a previous copy.

**Evidence.**

- `web/docs/hotkeys.md` › Ownership and registration, Scopes and event consumption.
- `ee53f98d8cc` Hide the copy button when there is no content to
  copy (#4546) inverted both conditions. #4683 restored Copy for
  completed text. After #35673 upgraded the clipboard helper, the
  workflow preview still reports success before the promise settles.
- `88529a0dcdd` fix(web): upgrade TanStack Hotkeys and isolate search commands (#44401)
  — registered the repeated search shortcut inside an exclusive scope that lasts
  for the mounted search session.
- `b577502a9b3` fix: make sortable lists keyboard accessible (#41974) — previewed a permutation
  of source indices, disabled pointer sorting during preview and committed on confirmation.
- `5789d76582f` fix(web): reserve default copy behavior (#1693) — the uploader had blocked text
  paste. `0587eb49567` FIX:microsoft word text copy and paste error (#14905) — a file on the
  clipboard can accompany the plain text the user intends to paste.
- `a669c0930c7` fix(web): harden FileDrop drag state, async drops, and
  types (#47525) invalidated outstanding drops on disable or unmount
  while reading the latest acceptance policy for active ones.
- `a8f3061b3c9` fix: all upload files are disabled if upload file feature disabled (#29681) —
  a chat-specific switch had disabled independent file inputs using the shared uploader.
- `d813edb945f` fix(agent-v2): stop dropping non-vision attachments from agent chat (#40179)
  — removed the vision check from document submission. `004ece0d9a9` fix: honor configured
  upload limits in Agent Build and Preview (#48086) — both modes now wait for the upload
  settings query before offering attachments.
- `ef90101c13e` fix(web): honor upload limits for default files (#45700)
  passed server limits into the default file picker. Until the query
  resolves, a document is still checked against the 15 MiB fallback.
- `266d32bd779` fix: cannot upload animated webp image as app icon (#11453)
  combined separate upload and crop states. A drop still bypassed animation
  detection. The current icon picker handles both paths in `selectFile`.
- `14d1b3f9b35` feat: multimodal support (image) (#27793) — the chunk uploader checked
  capacity before reading each batch but added files to the count only after reading.
- `f746c7bdf2d` fix(plugin): handle file input reset and improve local installer close
  functionality (#35506) — kept the file input outside the transient menu content and
  cleared it separately from the installer’s file state.
- `1b04382a9b4` fix: chat agent mode content copy (#2418) concatenated
  thought text whenever present. `b721e7a32d6` fix(web): align agent activity
  disclosure (#38999) switched to public message parts and legacy answer fields.
  The legacy completion path can still clear a matching public answer.
- `0a7ab9a47dc` fix: incorrect duplication when no target node is selected (#7539) — passed
  the menu target ID to Duplicate. `f980d5d3bef` feat: copy nodes cross apps (#33273) — Paste
  gained a system clipboard source. Duplicate still calls Copy followed by Paste.
- `31e6ef77a61` feat: optimize the page jump logic to prevent unnecessary
  jumps. (#26481) moved the page change from typing to confirmation.
  Enter still left the editor open for 500 ms. Escape restored the old
  number while the pending change could still run.
- `18424dd82f3` fix: prevent onChange during IME composition (#10059) — deferred search changes.
  `9b360592920` fix(search-input): ensure proper value extraction in composition end handler
  (#26147) — read the complete input value instead of the event's last fragment.
- `d2842b020ef` refactor(web): keep the search input as the only tab stop and own Escape
  (#43861) — made the clear button a pointer shortcut for the same keyboard action.
- `bce802c61f9` fix: prevent note bold shortcut from toggling the sidebar (#42078) — excluded
  editing fields from the sidebar binding.
- `6ab1dd06ac7` fix: isolate node selector keyboard events (#37998) — the context menu opts
  into stopping propagation from the selector so typing can filter results without driving
  the parent menu.
- `10239f05a8a` fix(dify-ui): polish PaginationPageJump keyboard commit, narrow layout,
  disabled states, and page-size label a11y (#47785) — distinguished a step from a
  commit and discarded the pending step when typing replaced it.
- `e59087762fc` fix(web): resolve HITL IM and contact management regressions (#45293)
  — delegated chip removal to the combobox. Returning early from the input's
  composition guard still lets the combobox handle Backspace.
- `b30bbb5b2f5` fix(web): keep workflow node titles editable during IME confirmation (#46444) —
  guarded Enter even when the browser reports the composition as already ended.
  `36fad7256d4` fix(web): improve chat edit input behavior and shortcuts (#32757) —
  cancelled the previous release timer when a new composition began.

**Test case.** `web/app/components/workflow/hooks/__tests__/use-node-keyboard-interactions.spec.tsx`
› "leaves editor and independent button keys to their controls".
`web/app/components/workflow/panel/__tests__/workflow-preview.spec.tsx` ›
"copies the completed output from the result tab".
Gap: keep the clipboard promise pending after clicking Copy. Check
for no success message, then resolve to false and check again.
Repeat with true and require exactly one success after resolution.
The preview currently reports success immediately in both runs.
`web/app/components/datasets/documents/detail/completed/common/__tests__/action-buttons.spec.tsx`
› "saves and cancels through the same actions as the buttons inside its editor".
Gap: type a new economy keyword in the segment editor. Clicking Save includes
it in the PATCH. Pressing the Save shortcut with focus still in the field
omits it. Pressing Enter or Tab first preserves it. Compare the stored
keywords and the search index for each path.
`web/app/components/goto-anything/__tests__/index.spec.tsx` ›
"suspends background commands while search is open and restores them after closing".
Removing only `exclusive` lets the background Save handler run from the search input.
`web/app/components/base/search-input/__tests__/index.spec.tsx` › "handles composition events",
"leaves Escape to the IME during composition", "clears on Escape and keeps the key from the
owning dialog while it has a value", "lets Escape reach the owning dialog when the searchbox
is empty", "keeps focus in the searchbox while the clear button is pressed".
`web/app/components/workflow/nodes/_base/components/__tests__/title-input.browser.spec.tsx` ›
"keeps editing the node title when Enter confirms an IME candidate (%o)".
`web/app/components/workflow/nodes/human-input-v2/__tests__/recipients.spec.tsx` ›
"Backspace in an empty input immediately removes only the preceding recipient".
Gap: repeat during composition. A synthetic composing Backspace in Chromium still
removes a chip. Suppressing the primitive's handler during composition preserves
both chips and leaves ordinary Backspace working.
`web/app/components/base/chat/chat/answer/__tests__/operation.spec.tsx`
› "copies $name without exposing internal reasoning", "hides content actions with $name".
Gap: pass the result of `web/app/components/base/chat/chat/__tests__/hooks.spec.tsx`
› "should handle onCompleted using agent thought when thought matches answer"
to the legacy answer controls. With no per-step answer, the text still renders
but Copy disappears. The history formatter retains Copy for the same input.
`web/app/components/base/chat/chat/__tests__/question.spec.tsx` › "should keep text unchanged
and suppress Enter if a new composition starts before previous composition-end timer finishes".
`web/app/components/workflow/block-selector/__tests__/index.spec.tsx` › "isolates popup keyboard
events when opened from another keyboard-managed overlay".
`web/app/components/base/chat/chat/chat-input-area/__tests__/index.spec.tsx` › "should handle
pasted text", "uploads only as many dropped files as the remaining attachment slots".
`web/app/components/plugins/plugin-page/__tests__/install-plugin-menu.spec.tsx` › "passes
the selected file to the real installer and permits selecting the same file after closing".
`web/features/agent-v2/agent-editor/preview/__tests__/chat.spec.tsx` › "applies the system file
size limits in %s", "sends an uploaded document in Build even when the selected model has
no vision capability".
`packages/dify-ui/src/pagination/__tests__/index.spec.tsx` › "commits typed input after
keyboard stepping and ignores invalid partial input", "commits a keyboard-stepped page
on outside button click without interrupting the click",
"cancels the page input editing mode with Escape".
Gap: pause after typing a new page, then confirm and immediately press
Escape. Check that focus and the reported page agree after timers
drain. Pressing Escape before confirmation must report no change.
`web/app/components/base/keyboard-sortable/__tests__/keyboard-sortable.browser.spec.tsx`
› "keeps native focus on reordered options and preserves pointer sorting".
Gap: move Alpha below Beta with the keyboard and click Alpha's Delete before confirming.
The press lands on Alpha and the release on Beta. Neither row is removed.
Cancel first and the same action removes Alpha.
`web/app/components/app/configuration/config-var/config-modal/__tests__/file-default.browser.spec.tsx`
› "checks each document in a default file list against the configured size limit".
`packages/dify-ui/src/file-drop/__tests__/index.spec.tsx`
› "ignores async directory expansion if unmounted or disabled before it resolves".
Also change accepted extensions during the read and try a fresh drop after re-enabling.
`web/app/components/base/file-uploader/file-uploader-in-attachment/__tests__/index.spec.tsx`
› "shows existing files without upload or delete actions when disabled".
Gap: repeat with a failed local upload. Retry still submits the original
file in the standalone component. The disabled fieldset in the Builder
form prevents this click.
Gap: start with an empty cache and hold the settings response. Select
a 2 MiB document under a 1 MiB policy and a 16 MiB document under a
20 MiB policy in separate runs. Check the request count and saved file
IDs. Neither decision should depend on when the settings arrive.
`web/app/components/datasets/common/image-uploader/image-uploader-in-chunk/__tests__/upload.spec.tsx`
› "rejects a batch that would exceed the total attachment limit". Gap: with one slot
left, select two files separately before the first read finishes. Both currently upload.
`web/app/components/base/icon-picker/__tests__/image-input.browser.spec.tsx`
› "preserves a GIF as the original decodable file without cropping".
Gap: select and drop the same animated WebP in separate runs. In each
case check one upload, byte equality and two distinct decoded frames.
Gap: Paste text with an accompanying file and verify only text is inserted. With all slots
full, paste a file alone and verify no upload starts.
Gap: in `web/app/components/base/form/components/base/__tests__/base-field-values.browser.spec.tsx`,
replace only the clipboard write. Copy One, edit the field to Two and
complete the write. The control still announces Copied for the changed
field. Repeat with the edit immediately after the write succeeds.
Gap: in `web/app/components/workflow/hooks/use-nodes-interactions.ts`, put A on the clipboard,
delay or reject writes and duplicate B. Expect only a clone of B. A missing target must add nothing.

### DIFY-UI-14 — Release browser resources when their owner changes or unmounts

**Rule.** An effect or callback ref that attaches a listener, starts an observer or allocates an
object URL MUST release that same resource on replacement and unmount. Capture the actual
target at setup so cleanup still reaches it after a ref changes. On a shared
emitter, unregister only the handlers you installed, including wildcard handlers. Replacing a callback ref
can require cleanup even when the DOM element stays the same. During render, restrict
ref initialization to work safe to discard. Publish changes to callbacks or completion
flags shared with the mounted view only after commit. Initializing an incoming view
MUST NOT redirect actions in the mounted view to a different owner. If descendants need
an owner during render, isolate that state from the live store.
Cancel pending frames and component timers before their callbacks can touch a disposed element. Removing a listener
does not revoke work already queued. When a library offers no way to cancel that work,
ensure the queued callback can no longer reach the disposed resource. Use the shared timeout
hook for component timers. Start elapsed-time updates only for an active operation. Completion
or cancellation MUST stop them even if the view stays mounted. Replaying a historical result
MUST NOT start a new timer. For a server cooldown, the mounted row owns the
interval but the operation owns the expiry. On remount, reuse the original deadline
or refresh the remaining time. A callback change alone cannot renew that deadline.
When consumers share asynchronous setup, recheck the owner and its
generation after the wait, before opening the resource. Clear only the failed attempt on error
so the next attempt can retry. Give each consumer a distinct release handle. A release MUST
NOT close a replacement or a resource still in use. A component MUST NOT toggle shared
library settings for its own lifetime. Keep mutable stream buffers separate from published
snapshots so consumers with different lifetimes can share the default settings.
A single element can serve several attempts. Invalidate a pending
operation when the user cancels it. A late rejection MUST NOT reset the
controls for a newer operation, even if the element and URL are unchanged.
When an owner disposes of a streaming response, cancel the reader
if reading has begun. If the response arrives after disposal, cancel
its unconsumed body. For a buffered fallback, distinguish the end of
an empty stream from playable content. Reset the end marker and buffers
before retrying on the same instance.

End temporary document-wide changes with the interaction that owns them, even on unmount.
A cancelled gesture MUST release every listener installed for the drag, including listeners
for other input types.
An unrelated release event MUST leave another consumer's changes alone.
Keep persistent document metadata under one owner. A temporary override MUST add and
remove its own element without deleting matching elements supplied by the framework.
Let the route supply the document title. The same view embedded in settings
leaves the host title alone. Hand the title to a detail page only when that
page actually renders, including when the shell still shows a loading state.
Repeated setup of a singleton widget MUST also reuse or release its hidden resources
and message listeners. Guarding only the visible trigger allows duplicate work.
Preserve the host's load handler. Test both initial page load and
injection after load. Closing by keyboard MUST release the same
temporary listeners as closing with the trigger.
An embedded widget MUST update only its own elements. Keep references to the nodes
it creates or scope selectors to its root. The host may already use the same IDs.
When acquiring an optional resource would displace another consumer, defer acquisition
until the first usable payload and reuse it for that stream. An empty end marker may
finalise an existing resource but MUST NOT acquire one.

**Why.** A drag can keep moving a panel after it closes. A queued resize can call into an
editor that no longer exists. A slow import can reopen a connection after navigation, and late
cleanup from the old screen can disconnect the new one.

**Evidence.**

- `web/AGENTS.md` › Package Contracts, `packages/dify-ui-docs/content/utilities/use-timeout/index.mdx`.
- `29918c498c0` fixed the issue of missing cleanup function in the AudioBtn component (#3133) —
  captured the audio element, detached its listeners and revoked its object URL on cleanup.
- `00fe96325d1` fix(web): support TTS playback in Safari and Firefox
  (#39444) buffered a complete recording when streaming playback was
  unavailable. The manager delegated teardown to the player.
- `7c060fc35c2` fix: lazy init audioplayer to fix no tts message also switch audio source bug
  (#28433) — moved player acquisition from request setup into the audio callbacks. Creating
  a player for a different message destroys the previous one.
- `301e0496ff5` fix: chatbot support agent (#2201) — disabled Immer auto-freezing while
  mounted to keep appending to a thought after publishing it. Unmounting one chat
  restores freezing for every chat using the same instance.
- `cf05e9cf784` Fix: iframe mount delay of embedded chatbot (#17167) — preloaded a hidden
  frame before checking for an existing toggle. The frame can navigate before first use.
- `aa208d2dd72` fix(web): give the favicon a single owner in root metadata (#41433) —
  moved the branded icon to the root layout. The title hook had removed every matching
  icon in the document head.
  `0ac005eb980` fix: add semantic document titles across pages (#40396)
  made Integrations write a title only when used as a route and delegated
  document titles from the knowledge space shell to the detail page.
- `279f1c986f2` embed.js add esc exit and fix avoid infinite nesting (#6360)
  ran dynamic setup directly. Static setup still replaced the host's
  load handler. Escape hid the frame without releasing the key listener.
- `c285441233a` fix: refactor SVG icon handling logic and optimize event listener management
  in embed.js to support mobile browsers #16719 (#16717) — scoped mouse and touch handlers
  to a drag but only removed them on `mouseup` and `touchend`.
- `8ff51a58fde` refactor(web): remove mouseup listener in use-resize-panel cleanup (#32636) —
  closing the panel mid-drag had left a document listener behind.
- `307b3b8ecfa` refactor(web): align plugin search composition and ref utilities
  (#43820) — combined the search field’s internal and caller refs, preserving cleanup
  when only the caller changed.
- `b206e691ca6` fix(web): keep shared ref updates out of render (#40427) — computed
  timer completion for the current render and recorded it in an effect.
  `48451f5adf1` fix(web): keep agent ref updates out of render (#40429) — moved
  autosave settings and emitter replacement into effects. Replacement retained
  a blanket removal of wildcard listeners from the old emitter.
- `b56e5f74e79` fix(web): stabilize deployment state hydration (#37818) — the former
  route bridge forced atom hydration during render to supply current route values to
  descendants. Check the previous view too when both renders share a store.
- `f1da874b53a` fix(web): remove local search delay and clean up component
  lifecycles (#42102) — kept the latest completion callback without restarting
  the countdown. Recreating the row still starts from the original duration.
- `40eacf8f325` fix: stop think block timer in historical conversations (#33083) — a missing
  completion marker alone could keep a replay counting after the response had ended.
- `557aa82dfc4` fix(web): cancel code editor resize on unmount (#46705) — cancelled a pending
  content measurement before disposal.
- `b4a654992a1` refactor(web): remove unnecessary inline eslint-react/set-state-in-effect
  disables (#47681) — the PDF adapter detached the viewer from its highlighter instance
  because a debounced scale update could still run after observer cleanup.
- `b6dea7b2baf` fix(workflow): preserve latest collaboration session (#39646) — shared a pending
  runtime import, allowed retry on failure and checked the connection generation before opening
  a socket. Only the last active consumer's release disconnects it.

**Test case.** `web/app/components/base/prompt-editor/plugins/draggable-plugin/__tests__/index.spec.tsx`
› "follows root replacement and detaches listeners when the plugin unmounts".
Gap: in `web/app/components/app/configuration/debug/debug-with-multiple-model/__tests__/index.spec.tsx`,
send to three Agent models. Remove the third, then deliver `onThought` and `onData` to
the first. Appending currently throws on the frozen thought. Keeping all three or sending
plain text after removal succeeds.
Gap: load each bundle in `web/__tests__/embed.spec.ts` twice with the same dynamic
configuration. Expect one button, one frame navigation and one configuration reply to
a single ready message. Both bundles currently produce one button but two navigations
and two replies. Count document key listeners after Escape and after
closing with the trigger. With two dynamic loads, two and one remain
respectively. In static mode, register a host load callback first and
verify that it still runs once.
Gap: drag the embedded button by touch, cancel the gesture, then move the mouse without
pressing a button. Both bundles still move the button after `touchcancel`. It stays put
after `touchend`.
Gap: place host elements named `openIcon` and `closeIcon` before either embed script.
Open the bubble and press Escape. The frame toggles, but the script changes the host
elements’ visibility and leaves its own icon unchanged.
`web/app/__tests__/layout.spec.tsx` › "points the icons at the branding favicon when one
is configured". `web/hooks/use-app-favicon.spec.ts` › "leaves the framework favicon
untouched and cleans up only its own icon".
`web/app/components/integrations/__tests__/page.spec.tsx` ›
"preserves the host title in settings and updates it for route navigation".
Gap: in `web/features/new-rag/space/__tests__/shell.spec.tsx`, open a document
with a cached provisioning space. The shell yields title ownership before the
child mounts, leaving the incoming title unchanged until the space is ready.
`web/app/components/workflow/nodes/_base/components/editor/code-editor/__tests__/index.spec.tsx`
› "does not measure content after the editor unmounts with a resize pending".
Gap: unmount `useResizePanel` mid-drag and verify the original body selection style returns.
It currently leaves `user-select: none`. A mouseup without a drag can also overwrite a later
style set by another component.
Gap: extend `web/app/components/base/file-uploader/__tests__/pdf-preview.browser.spec.tsx`.
Trigger a resize on a loaded PDF. Verify the scale update while open and no write to a
detached viewer after closing within the library's 500 ms debounce period.
`web/app/components/base/search-input/__tests__/index.spec.tsx` › "cleans up callback
refs when the owner replaces the ref or unmounts".
`web/features/agent-v2/agent-editor/__tests__/use-agent-configure-sync.spec.tsx` ›
"should autosave only the latest committed Agent configuration".
Gap: extend "moves subscriptions to a new external emitter" in `web/hooks/use-mitt.spec.ts`.
Attach independent named and wildcard listeners to A. Switch the hook to B and
emit on A. Only the independent named listener still runs.
Gap: suspend a transition after `useElapsedTimer(true)` has rendered. Discard it and
keep the live response. Elapsed time must still advance. Once completion commits, the
same change back to a live flag must leave the timer frozen.
Gap: in `web/app/components/app/app-publisher/__tests__/state.spec.tsx`, suspend app B
below `AppPublisherStateBoundary` while A remains interactive. Select an environment in
A, discard the transition, rerender A and then open B. A shared store currently records
the choice for B. Separate stores leave it with A.
`web/app/components/base/markdown-blocks/__tests__/think-block.browser.spec.tsx` ›
"freezes elapsed time after the public stop action and keeps the completed thought operable".
`web/app/components/base/chat/chat/answer/__tests__/reasoning-panel.browser.spec.tsx` ›
"keeps historical reasoning collapsed without starting a timer".
`web/app/components/header/account-setting/model-provider-page/provider-added-card/__tests__/cooldown-timer.spec.tsx`
› "uses the latest completion callback without restarting the cooldown".
Gap: in the same directory’s `model-load-balancing-modal.spec.tsx`, start with
30 seconds left, switch to provider management after 22 seconds and back at
30 without saving. The indicator restarts at 30. Keeping the row visible
clears it on time. Check the display independently of server enforcement.
`web/app/components/workflow/collaboration/core/__tests__/collaboration-manager.runtime-loading.spec.ts`
› "shares one session between consumers awaiting the same runtime import", "opens only the
latest workflow when the app changes while importing the runtime", "does not open a pending
session after the manager is destroyed", "does not open a socket after a runtime import
failure and can retry a successful import".
`web/app/components/workflow-app/hooks/__tests__/use-workflow-run.spec.tsx` ›
"creates the $url audio player only when streamed audio arrives" covers trigger debugging.
Gap: repeat on ordinary runs. In `use-workflow-run-callbacks.ts` the final handlers capture
a null player and can relabel the previous player without playing the chunk. The base end
handler can acquire a new player for an empty stream. Verify both paths preserve prior
playback on an end-only stream and acquire once on the first non-empty chunk.

`web/app/components/base/audio-btn/__tests__/audio.spec.ts` ›
"should ignore a pending HTTP response after destroy".
Gap: observe cancellation at the source both before and after the
first read. Only the latter cancels today. In
`web/app/components/base/audio-btn/__tests__/index.browser.spec.tsx`,
return an empty WAV then a playable one for the same message. The
second request succeeds but the button stays disabled. Replacing the
player allows the same recording to play.

`web/app/components/base/audio-gallery/__tests__/AudioPlayer.browser.spec.tsx`
› “plays, pauses and finishes real audio through the keyboard controls”.
Gap: on one source, pause the first attempt and start a second. Reject
the first play promise only after the second has advanced. Verify the
control still offers Pause and the next activation actually pauses the
element. Repeat with
`web/app/components/base/video-gallery/__tests__/VideoPlayer.browser.spec.tsx`
› "keeps a rejected playback attempt retryable". Both players call play
a third time while the media is already advancing. As a control, deliver
the rejection before restarting.

### DIFY-UI-15 — Hydrate from the same inputs the server rendered

**Rule.** The first client render MUST reproduce server markup, including labels and accessible
names. Pass request-derived values through hydration. For values available only in the browser,
use a deterministic initial value or a local fallback until the client can read them. Keep the
rest of the page visible while a child waits for translations or browser storage.
Test hydration separately from recovery after an early update. Retain
a reference to a server-rendered control and check its identity after
the child resolves. Capture recoverable errors. The same text can
survive a full client render that replaces the original control.
Distinguish reads that decide the route from those that only update its controls.
Check each wait on the server and again on the client. A pending client query
cannot show how long the server held back the form.
Render a status and its actions from the same authoritative snapshot.
If that snapshot is already available, another query’s loading flag MUST NOT
hide it. Preserve a missing value when a different query has a default.
Within a server render, share in-flight locale resolution and initialize the translator once
per requested language. Request preferences and mutable instances MUST stay request-local.
Use an initial preference to seed each new client store once. A cached layout can
mount again with that old value after the user has changed it. Verify both the
live view and the next request's markup after that replay.
Resources delivered for the document must still be available if React rebuilds the root.
Key that stream independently of the mount. A DOM control ID has a different lifetime
(DIFY-UI-09).

**Why.** When the browser and server disagree on the first render, React can discard the
server-rendered subtree. Hiding the whole page to avoid the mismatch leaves users staring at a
blank screen even when the navigation is ready.

**Evidence.**

- `01460f681eb` fix(web): render workspace plan badge during SSR (#40581) — took
  the badge from the workspace summary and removed its dependency on the
  separately loaded provider context. A missing plan differs from Sandbox.
- `1f0744c2ef5` fix(web): render auth pages without waiting on client status probes
  (#45634) — kept ordinary sign-in controls visible during the client profile check.
  With a server API prefix the page still waits for the profile to decide whether
  to redirect to installation or initialization.
- `1d2cc1e475b` feat: add hydration support and fallback for Countdown component (#37943) —
  deferred reading the stored countdown until the client could replace a local fallback.
- `10658e428b3` fix(web): deduplicate server i18next initialization (#42183) — keyed the
  pending initialization by language. `0cdb9e82c07` fix(web): deduplicate server locale
  resolution (#42187) shared the pending cookie and header lookup within the render.
- `b63ed037d09` fix(web): prevent workflow hydration from stalling on cold loads (#46005)
  — gave the document’s translation stream a stable key so a new root could reuse the
  namespaces already delivered. It also removed a competing app-detail prefetch.
- `1dfa8733a51` fix(i18n): avoid hiding the app during hydration (#42647) — kept server-rendered
  navigation visible while a client module loaded.
- `2d813b2a874` fix(web): preserve detail sidebar state during SSR (#42936) —
  read the request cookie and seeded the sidebar atom once per store. A forced
  hydration can reopen a collapsed sidebar while its cookie still says collapsed.
- `d78546bfcd3` fix(web): unify root HotkeysProvider SSR platform and simplify MainNav (SNP-1313)
  (#47459) — shared the request's platform with the client so key labels and shortcut attributes
  agree on first render.

**Test case.** `web/app/components/signin/__tests__/countdown.spec.tsx` › "restores the stored
time after hydrating server markup".
`web/app/(auth)/signin/__tests__/normal-form.browser.spec.tsx` › "renders the native sign-in
controls while the login probe is pending".
`web/app/(auth)/__tests__/server-gates.spec.ts` › "sends a %s instance to %s".
`web/app/components/main-nav/components/__tests__/workspace-card.spec.tsx` ›
"uses the current workspace query for billing plan UI". Gap: render Cloud markup
with a Team summary and no features, then Sandbox features. Both show Team
and the same action. Reverse the disagreement and test a null summary plan,
which hides both the plan and the upgrade action. Check hydration separately.
Gap: defer the profile in `SignIn` with a server API prefix. Check that the page stays
pending until the redirect decision. Without the prefix the page skips that read.
`web/i18n/__tests__/server.spec.ts` › "initializes the requested language independently of an earlier consumer".
`web/app/components/provider/__tests__/i18n-hydration.browser.spec.tsx` › "hydrates the menu
from automatically collected SSR resources before the first click".
Gap: count calls to `loadI18nResource` for delivered namespaces after rebuilding the root.
With a mount-specific key the menu still appears after loading the translations again.
Gap: render concurrent server component requests with different cookies. Check one lookup per
request, shared instances for concurrent same-language consumers and isolation across requests.
An ordinary unit render does not exercise the server cache.
`web/i18n/__tests__/route-loading.spec.tsx` › "keeps server-rendered navigation visible while a
client module hydrates".
Gap: keep the original navigation element and record `onRecoverableError`.
The immediate rerender in this case switches the root to client rendering.
The navigation is visible throughout but its element changes. Without
the early update the element survives and no recovery is reported.
`web/app/components/main-nav/__tests__/layout.spec.tsx` › "uses the request preference in
server-rendered sidebar markup", "keeps an interactive change when a cached layout
supplies the earlier initial value".
Gap: hydrate expanded markup, collapse, then remount the cached layout within the
same store. Check both the sidebar and a fresh server render using the new cookie.
`web/app/components/main-nav/components/__tests__/search-button.spec.tsx` › "hydrates missing
userAgent on $platform without aria-keyshortcuts or mismatch".

### DIFY-UI-16 — Subscribe only the components that render each high-frequency update

**Rule.** A component reading a frequently changing store or context MUST subscribe to the
smallest value that determines its output. A store selector compared by identity MUST return
the same reference on repeated reads of an unchanged snapshot. Select fields individually
or cache a composite result by its inputs. Separate stable configuration from rapidly changing
content. If the display changes in steps, subscribe to the displayed value, such as the visible
character count, instead of every clock tick. When testing skipped renders, also verify that
the changing output advances. A memo comparator MUST account for every prop affecting
output or behaviour, including callbacks. A completed row may still receive edits.
When narrowing query subscriptions, preserve the conditions for each
action. A failed refresh can leave cached data available. A successful
empty result can be refreshing. Subscribe to the status fields that
affect the decision, even if the displayed rows never change.
A stable function that reads a mutable store is not a subscription to its
result. Invalidate a derived list when its inputs change. For a graph,
reconnecting two existing nodes can change the available variables
without changing any node data. Check both the open picker and a later
render. A forced render can hide a missing subscription.
When removing unused state, trace both the computation that produced
it and the consumers of the remaining values. Remove a traversal whose
only result was discarded. Check whether a new array forces a second
pass on every unrelated render. Measure both unchanged inputs and a
change that should invalidate the result.
For an expensive initial snapshot, pass a pure initializer to
`useState`. Calling it before the hook repeats the work on every
render even when React keeps the original state. If the result
must follow changing props, derive it from the current inputs.
Keep a frequently rendered provider's value stable while its inputs
are unchanged. Include callbacks in those inputs. Measure the
consumer when the parent alone updates and when the action changes.
If an optional collection is a dependency of a store factory, use a
stable empty default and treat it as immutable. Check omitted props and
explicit empty collections separately. A caller that allocates on every
render bypasses the default. Count store creations and verify that an
actual input change still reaches the consumer.
A stable handler MUST invoke the latest committed action even if the row never
renders again. For a live form, define field components outside the render
and pass changing configuration as props. A stable key alone cannot preserve
focus if the component type changes (DIFY-TEST-04).
A new chunk or pointer position MUST NOT invalidate every
historical row or schedule layout work for an unchanged dimension. Observe the relevant
dimensions and coalesce pending measurements into a single frame. If the last measurement
returns to the published value before that frame, keep the store snapshot unchanged.
Cancel queued measurements when the observed element is detached.
Use an explicit sentinel for an absent frame handle. A handle of zero
still represents pending work during both scheduling and cancellation.
If a timer and a frame race, test each in isolation too. A pending
timer can mask duplicate frame requests.
Reuse one measurement for visibility and placement within a layout
pass. Remeasure after an operation that can move the target. When
the target stays still, changes to other highlighted elements must
still move overlays that depend on their combined bounds.
In a live list, distinguish
automatic scrolling from manual movement. Respect a reader who has scrolled away during
updates and reset that preference when the owning list changes.
If a frame ends a temporary suppression of input events, cancelling the
frame MUST also end the suppression. A replacement view may already be
at the target position and never schedule another reset.

**Why.** If every update renders the full history and measures the layout again, typing and
scrolling slow down as the page grows, even though only one row changes. Allocating a fresh
object on each snapshot read can keep the component rendering even when the store is idle.

**Evidence.**

- `df43c6ab8a0` [Chore/Refactor] Implement lazy initialization for
  useState calls to prevent re-computation (#26252) deferred building
  the workflow preview graph. The preview still owns its initial
  snapshot until it unmounts or updates its local state.
- `fbaacc704ca` chore(web): memoize context values flagged by
  react/jsx-no-constructed-context-values (#48152) keyed list
  navigation on the pending URL writer and the router. A replacement
  writer must still finish before navigation.
- `a8903dda47e` refactor(dify-ui): harden Coachmark API, accessibility,
  and geometry performance (#47414) reused the measured target for
  visibility and removed the follower's fallback timer. With a first
  frame handle of zero, a second notification now queues another
  frame and cleanup cancels only the latter.
- `c798a9ba1d8` chore(web): use stable defaults in dataset and prompt
  editor props (#48230) also hoisted two empty arrays in the published
  graph picker. Omitting both had rebuilt its workflow store on every
  parent render. The metric editor already supplies memoised arrays.
- `75f722a959f` lint: fix issue of no-unused-vars (#23375) removed an
  upstream graph walk on every loop panel render. The output variables
  used only the loop and its children.
- `ea502d36a98` lint: fix sonarjs/no-dead-store issues (#23653) removed
  an unused type filter. The new category filter returned a fresh array
  each render, so the search ran again even with identical inputs.
  #30102 restored a stable result between changes.
- `4d9c22bfc67` refactor: optimize-the-performance-of-var-reference-picker
  (#5918) cached the upstream nodes by getter identity. Rewiring an edge
  changed the getter's result while the cached list survived a render.
  #8259 recomputed it on render.
- `5308b95aff8` refactor(web): reduce query atom subscriptions (#38521)
  isolated deployment data from fetch notifications. One readiness
  check also switched from query success to data presence. The two
  diverge after a failed refresh. #40593 retired those pages.
- `9a3acdcff81` Fix: agent app debug re-rendering issue (#18389) — treated any two
  answers with `responding={false}` as equal. `eb26dc32139` fix: Remove the custom comparison function
  from the memo HOC(#19679) (#20197) — removed that shortcut. The later comparator in
  #47588 skips changes to the unrendered child tree and checks the other props.
- `d9d4b726695` fix(web): extract static React components and eliminate static-components
  suppressions (#47663) moved `withForm` out of field loops and keyed base fields by variable.
- `299bd351fdb` perf: reduce reRender in candidate node (#28776) — moved pointer and zoom
  subscriptions into the mounted preview so an empty canvas overlay stopped following the mouse.
- `626d4f3e356` fix(web): use atomic selectors to fix Zustand v5 infinite loop (#28977) —
  selected the inputs and setter separately to stop returning a new object on every read.
- `8a4015722dc` prevent auto scrolling down to bottom when user already
  scrolled up (#2813) retained the reader's position as messages arrived.
  The later frame cleanup in #47588 can cancel the reset while leaving
  the hook in automatic scrolling mode.
- `6b8c6498769` fix: prevent auto-scrolling from stopping in chat (#28690) — ignored scroll
  events from the view's own writes. `04ad68de702` fix(chat): reset scroll state when switching
  conversations (#29984) — stopped carrying the previous conversation's scroll choice forward.
- `787ad5ab38f` feat: Refactor panel component, add adaptive width
  observer to optimize panel width management (#21576) published the
  initial measurement and each observer entry synchronously.
  `271019006e1` fix: prevent workflow preview resize observer loop
  (#35936) coalesced measurements but skipped cancellation for frame
  zero. #47085 scoped cleanup to the element and checked for an
  absent handle explicitly.
- `f2b2effc4b3` fix: typing delay (#2200) — stabilised annotation callbacks
  with empty dependency lists while still reading the initial chat list.
  #2968 restored the list dependency.
  `b70a0688a55` perf(web): split chat streaming context and eliminate layout rAF thrashing
  (#47588) — isolated the changing answer, updated callback targets after commit
  and measured only when observed dimensions changed.
- `719f5106c91` perf(web): make workflow graph traversals linear and narrow streaming selectors
  (#48034) — read-only controls now observe execution status without subscribing to every chunk.
- `9ec63476c3a` perf(web): drive the collaboration demo from an external playback clock
  (#48057) — moved the cursor each frame and updated text as characters appeared, leaving
  the surrounding canvas untouched.

**Test case.** `web/app/components/base/chat/chat/__tests__/streaming-rerender.spec.tsx` ›
"causes 0 historical Question and Answer re-renders across streaming chunks in full Chat".
`web/app/components/base/chat/chat/answer/__tests__/content.browser.spec.tsx` › "replaces
the visible answer with saved annotations, including an intentionally empty answer".
Gap: in `web/app/components/datasets/documents/create-from-pipeline/process-documents/form.tsx`,
change the preview status and relabel an edited field. Check that the new label appears
and the same input retains focus and its selection. A replacement can show the same draft.
Gap: in `web/app/components/workflow/nodes/_base/components/variable/__tests__/var-reference-picker.spec.tsx`,
open the picker, change only the incoming edge from Source to Other branch
and check that `answer` disappears and `excluded` becomes selectable.
Verify the submitted selector. Repeat with a parent render after rewiring.
Gap: extend the same-reference refetch case in
`web/features/new-rag/documents/__tests__/use-query-data-update-count.spec.tsx`.
Repeat with a rejected refresh and with a cached empty list. Count
notifications to the data reader separately from the status reader.
Verify the visible rows, error state and available actions in each case.
Gap: Keep `responding={false}` explicit across both renders. Change only `switchSibling`
and select a sibling. The latest callback must run.
`web/app/components/workflow/workflow-preview/__tests__/index.spec.tsx` ›
"renders a portable Agent v2 node with its title and description".
Gap: after mount, pass a different graph to the same preview. Neither
initializer should run again. Check that a fresh mount displays the
second graph. Count calls relative to the end of each mount.
`web/app/components/apps/__tests__/list-navigation.spec.tsx` ›
"finishes pending URL writes before navigating to the editor".
Gap: count renders of a memoized navigation consumer while the
provider rerenders with unchanged dependencies. Expect no extra
renders. Replace only the writer, click and resolve the old writer.
Navigation must still wait for the new one.
`web/app/components/base/chat/chat/__tests__/use-chat-layout.spec.tsx` › "schedules 0 redundant
rAF or handleWindowResize updates on unrelated re-renders and same-width streaming tokens".
`web/app/components/evaluation/components/custom-metric-editor/__tests__/published-graph-variable-picker.spec.tsx`
› "maps an output from the published workflow graph".
Gap: rerender five times with both variable lists omitted. Check that
the picker keeps its store, then supply a changed variable and verify
the new store and output selection. Passing a fresh empty array each
time still creates five extra stores.
Gap: in `web/app/components/workflow/panel/__tests__/panel-width-integration.spec.tsx`,
publish 640, then deliver 650 and 640 before the next frame. Expect no store notification.
End at 650 in a separate frame and expect one. Give the initial
scheduled frame handle zero and detach before delivery. Draining
the frame queue must not publish the detached element's width.
`packages/dify-ui/src/coachmark/__tests__/index.spec.tsx` ›
"repositions the popup when a highlight part grows vertically while the target stays still".
Gap: isolate the follower in `packages/dify-ui/src/coachmark/step.ts`.
Deliver ten scroll events before one frame. Expect one target read
and no publication for unchanged bounds. Repeat with frame handles
starting at zero, detach before delivery and expect no further reads
or publications.
`web/app/components/base/chat/chat/__tests__/layout.browser.spec.tsx` › "respects manual scroll
during updates and resumes auto-scroll for a different conversation".
Gap: in a browser, switch from several messages to one and back before
the next frame. Keep the scroll range unchanged. After several frames,
scroll up by hand and grow the final message. The viewport must stay put.
Repeat with a frame before the switch. A mock that still runs cancelled
callbacks misses the difference.
`web/app/components/workflow/nodes/loop/__tests__/use-config.spec.tsx` ›
"derives loop variables from the actual loop node".
`web/features/home/home-content/__tests__/home-content.spec.tsx` ›
"should keep selected category when clearing search text".
Gap: count graph reads and list passes on unrelated renders, then change
a child variable or the selected category and check the resulting rows.
`web/app/components/workflow/hooks/__tests__/use-workflow.spec.ts` › "does not re-render
useWorkflowReadOnly or useNodesReadOnly when streaming text chunks while Running, and updates
when status finishes".
`web/features/collaboration-demo/components/__tests__/demo-stage.spec.tsx` › "plays without
rendering the canvas again while the cursors and messages move".

### DIFY-UI-17 — Preserve literal text when processing mixed content

**Rule.** Identify which syntax owns each part of a document before transforming it. A
cleaner, formatter or incomplete-input repair MUST leave literal regions and values owned by
another parser unchanged. Decode at the layer that knows the encoding. A downstream consumer
MUST NOT guess a second encoding from the resulting text. Treat loading
a saved value and editing its displayed escape sequences as separate
operations. An unchanged save MUST preserve every supported literal.
If two stored values display identically, test that both survive a save.
For a stream, changing the split
between answer deltas MUST preserve the assembled value. Apply any documented legacy decoding
consistently to a replacement of the same text.
A parse failure on a prefix MUST NOT prevent parsing a later complete value.
Use the format's parser or an explicit end signal to decide when to report a
terminal error. Delimiters inside a quoted string do not close the document.
Keep protected regions separate by
node or source range. Restore extracted text in place without interpreting replacement
syntax or reserving a string the input could contain. Apply destination-specific validation
separately (DIFY-SEC-11). For a structured output, give one layer responsibility for JSON
serialization. Parsing the displayed JSON once MUST recover the original value and type.
Extract typed actions such as file downloads from the original data. When a
specialized view and a generic renderer share a result, assign each action to
one of them. Check the same file alone and alongside a scalar field.
When a renderer handles the first child specially, preserve its
siblings in order and handle a single child without assuming the
renderer received an array. A nested image belongs to its wrapper.
Do not apply streaming repairs to a complete value displayed after submission.
When detecting complete JSON in a stream, ignore delimiters inside strings. Test valid
input with unpaired literal braces alongside a genuinely incomplete fragment.
Balancing an incomplete block for display MUST NOT signal completion. Carry that state
separately from any text the author could supply.
For generated code, find the real entry point outside comments and strings. Split only
at top-level separators. Resolve the input key separately from local aliases, annotations
and defaults before matching bindings (DIFY-WEB-19).
Use the declared field type when converting editor text for submission. Identical text
can be an object in one field and a literal in another. Preserve the editable source.
When only the first delimiter separates a name from its value, preserve later occurrences
in the value across editing, import and migration. Serialize paragraph boundaries from the
editor tree so that adjacent line breaks inside one paragraph survive.
Before suppressing apparently empty content, use the parser's indentation rules to
distinguish formatting from literal code.
An automatic editor command MUST match a delimiter at the current caret and
replace that same range. A selection elsewhere cannot activate a trailing slash.
Keep an explicit Insert action independent of typed triggers.
Scope a stateful matcher to one scan. Reset its cursor before processing an independent
text node, including a fragment produced by splitting the previous match.
When highlighting variables, render the delimiters and names as text
nodes within the highlight. Keep names that resemble markup or character
references literal. Verify the resulting nodes as well as the visible text.
For literal search, escape pattern syntax and compute highlight and snippet ranges in the
original text. Case conversion can change its length.
Keep an editable escape sequence stable through successive keystrokes. Typing and pasting
the same text MUST yield the same value at the request boundary.
When highlighting code, preserve the original line breaks across
token boundaries, including blank lines. Compare the source with
both the browser selection and the text sent to the clipboard.
Line wrappers can change one without changing the other.
For a copyable example, check the actual clipboard payload after interpolation. Parse its
embedded data and verify the operation agrees with the label.

**Why.** A valid example can silently change when copied. Punctuation in a field name can
also trigger a formatting repair that adds text the author never supplied.

**Evidence.**

- `e5e42bc4835` fix: XSS vulnerability in block-input and support-var-input
  components (#24835) split the input into text, line breaks and variable
  components. Both inputs have since been removed. The variable confirmation
  still uses the text-based highlight.
- `280fad2e02d` fix(dify-ui-docs): unify API signature code lines and fix context menu
  button shape (#47823) split tokens at newlines only in preformatted blocks.
  It kept an empty line between overloads and the tokens on each line together.
- `af5d6ca27db` fix: regex expressions distorted in code block (#16690) — set aside fenced
  code before converting mathematical notation. `86179beaa55` FIX: dollar-sign escaping in
  preprocessLaTeX code‐block handling (#21796) — restoring the code as a replacement string
  still interpreted dollar sequences.
- `e5a07e97a4f` fix(web): improve markdown form rendering (#40070) — bypassed incomplete
  Markdown repair for messages containing a form so punctuation in attributes reached the HTML
  parser intact. Other messages retained the repair.
- `358ff788385` fix(api): keep email-like text in Markdown link URLs when removing urls and
  emails (#43712) — protected links and images before removing addresses from prose.
- `a8e39b3036b` fix(rag): preserve already-decoded EML text (#44953) — MIME decoding and HTML
  partitioning belong to the email parser. An element can contain literal Base64 examples.
- `eb12fd9461b` fix: fix wrong unicodechar regx (#23468) restored the capture group.
  `8c64985ffa7` fix: decode uppercase \uXXXX escapes in unicodeToChar (#43709) accepted
  uppercase hex. Both match within a single decoded answer frame.
- `e90eccdf929` Fix: HTTP request node PARAMS parameters, if ':' appears in the value… (#4403)
  and `e2bc8f2c17d` fix: keep colons in HTTP node form body values on migration (#38861)
  — the parameter editor and legacy form reader independently lost parts of a URL.
- `c8b82b9d085` fix: missing comma in JSON for `/completion-messages` request (#2999)
  — the embedded API guide had valid fallback text but copied invalid JSON.
  `a69513c0447` fix the typos in the hit testing template (#10072) — corrected the URL
  while the active example still sent GET under a POST heading. Both guides have since moved
  out of the web application.
- `7411bcf1673` chore: improve delimiter (#8552) escaped stored separators
  for display and decoded the edited value on submission.
  `81d4d8cea1d` fix: separator change add too many backslash (#9949)
  stopped escaping backslashes. A stored literal backslash followed by
  `t` now displays like a tab and decodes to one on an unchanged save.
- `7bf00ef25cc` fix(markdown): improve ECharts rendering for streaming content and da…
  (#20101) — postponed parsing until a chart looked complete. Counting raw braces
  also postpones some valid charts indefinitely.
  `22a15aa6152` chore(web): fix lint findings baselined in the vite-plus 1.10.0
  upgrade (#48248) preserved the first complete chart. Both versions also
  retained the first parse error, even when it came from a partial title.
- `9aebf35e945` fix(web): parse destructured and multi-line main signatures in Code node
  (#44046) — skipped comments while protecting quoted text. `bff2ff45079` fix(web):
  parse Python Code node parameters with commas (#44337) — skipped example signatures
  inside strings and counted nesting before splitting parameters.
- `570317ecdee` fix(web): hide divider-only Markdown content (#42860) — preserved
  four-space indented code but counted a leading tab as a single space.
- `a21d2b1201c` fix(web): constrain slash picker triggers (#39768) — checked
  the preceding character so typing a URL or path leaves the slash literal.
  The Agent editor still checks the whole prompt when text is selected.
- `0540995e5c9` fix: prompt-editor regex.lastIndex needed to reset (#9097) — reset
  the shared global expression at every node transform. Registration alone left later
  nodes starting at the previous match's offset.
- `082aa5bba38` fix(web): escape prompt editor variable search highlighting (#44625) —
  used the match index and length from the original title, including after `İ`.
- `870ca713df4` Refactor Markdown component to include paragraph
  after image (#2798) recovered the caption after a leading image
  but sliced the children unconditionally. #14467 guarded the
  single-child case.
- `23e8043160d` fix: prompt editor new line (#6310) — joined paragraph text with one newline.
  Collapsing every pair of newlines also consumed explicit breaks inside a paragraph.
- `1762181e58b` fix(webapp): submit JSON object inputs as objects (#42431) — parsed only
  declared object inputs and kept malformed text and non-object values for validation.
- `0b25c0b6774` Fix: support file download in workflow result (#11338)
  rendered single-field files directly and passed multi-field results to the
  editor for grouped downloads.
  `03ec3513f3b` Fix bug large data no render (#12683) made single structured outputs
  visible in the workflow run panel but supplied JSON text to an editor that serializes
  its input. `3f94362b246` fix(web): stop double-encoding workflow outputs in text-generation
  result tab (#45450) fixed the same mistake in a different caller.

**Test case.** `web/app/components/base/markdown/__tests__/markdown-utils.spec.ts` ›
"preserves code blocks (does not transform $ inside them)".
`web/app/components/app/configuration/config-prompt/confirm-add-var/__tests__/index.spec.tsx`
› "shows the proposed variables before choosing %s". Repeat with `<b>name</b>`
and `Tom &amp; Anna`. Expect both literal names inside braces and no bold element.
`web/app/components/base/markdown/__tests__/streamdown-wrapper-form.spec.tsx` ›
"should preserve and submit field names containing configured punctuation",
"should keep incomplete Markdown repair enabled when no form is present".
Gap: submit `{"field()!*&-":"half-width"}` with punctuation enabled and
render the result in `web/app/components/base/chat/chat/__tests__/question.spec.tsx`.
Copy and Edit preserve the key. The default streaming mode loses the asterisk
in the displayed key and creates an emphasis node. Static mode, used for
questions on the 1.13 maintenance branch (#40078), preserves this input.
`web/features/agent-v2/agent-editor/__tests__/agent-prompt-editor.browser.spec.tsx` ›
"replaces the slash at the native caret and keeps subsequent typing before the
remaining prompt". Gap: enter `Review /`, press Home to close the menu and select
only the first letter with Shift+Right. The menu reopens. Choosing a skill then
replaces the distant slash. With `Review / later` the menu stays closed.
`web/app/components/base/prompt-editor/plugins/component-picker-block/__tests__/variable-option.spec.tsx`
› `highlights "%s" as literal text without changing the label`,
`selects the case-insensitive match in "%s" without losing its full label`.
Gap: in `packages/dify-ui-docs/src/search/client.ts`, search a long paragraph for `TARGET`
after 65 copies of `İ` and one space. The snippet starts past the match because
`snippetAroundQuery` slices the original text at an offset from its lowercase form.
`web/service/__tests__/event-stream.spec.ts` › "dispatches frames to their callbacks in order and completes".
Gap: send the six literal characters `\u4F60` in one `message`, then across two messages,
then as `message_replace`. Only the first becomes `你`. Splitting one SSE frame across
network reads does not expose the discrepancy.
`api/tests/unit_tests/core/rag/cleaner/test_clean_processor.py` ›
`test_clean_remove_urls_emails_keeps_email_like_text_in_markdown_urls`.
`api/tests/unit_tests/core/rag/extractor/unstructured/test_unstructured_doc_extractor.py` ›
`test_email_extractor_local_preserves_partitioned_text`.
`web/app/components/workflow/nodes/http/__tests__/utils.spec.ts` › "should parse each line
independently", "should keep the whole string as a single text value".
`web/app/components/base/prompt-editor/__tests__/utils.spec.ts` › "round trips paragraphs
through Lexical: %j".
`web/app/components/base/markdown/__tests__/index.spec.tsx` ›
"should preserve meaningful Markdown containing divider characters (%s)".
`web/app/components/base/markdown-blocks/__tests__/paragraph.browser.spec.tsx` ›
"decodes a leading image, preserves its caption and restores focus after preview".
`web/app/components/base/markdown-blocks/__tests__/plugin-paragraph.spec.tsx` ›
"uses nested image children without issuing a duplicate leading-image request".
Gap: parse an image alone, then the same image followed by a link
and a second image in the same paragraph. Check the number of
previews, the link target and the order of all three elements.
`web/app/components/base/markdown-blocks/__tests__/code-block.browser.spec.tsx` ›
"renders a streamed chart once its JSON is complete and preserves its drawing after resize".
Gap: render complete options with titles `Title {}`, `Title {` and `Title }`. Only the
first chart currently renders. The other two remain at “Chart loading...”.
Gap: start with a title whose text is `}} test {{`. Deliver the same valid
chart whole, after the first closing brace and after the second. Only the
last split leaves the error drawing after all the text arrives. Keep the
component mounted through both updates.
`packages/dify-ui-docs/src/ui/__tests__/code-block.spec.tsx` ›
"wraps SyntaxCode lines inside CodeBlockPre and keeps tokens inline on each line".
Gap: vary token boundaries around consecutive and trailing line breaks.
Compare Select All with Copy on the same highlighted block.
Gap: compare four spaces and a tab before `---`. Streamdown renders both as code.
The Markdown wrapper drops the tab-indented line before it reaches Streamdown.
`web/app/components/base/prompt-editor/plugins/workflow-variable-block/__tests__/workflow-variable-block-replacement-block.spec.tsx`
› "replaces multiple variables while retaining surrounding text and variable metadata".
`web/app/components/app/overview/embedded/__tests__/index.spec.tsx` › "copies script content
when scripts option is selected".
Gap: change a hidden input, then copy the iframe snippet and the script. Decode the compressed
URL parameter and check both copies against the edit. A token check misses stale inputs.
Gap: in `web/app/components/datasets/create/step-two/__tests__/index.spec.tsx`, compare
the preview requests after typing and pasting `a'b` as a separator. Typing currently
adds a backslash to the submitted value. Check the save request too.
In `web/app/components/datasets/create/step-two/hooks/__tests__/escape.spec.ts`,
round-trip a tab and a literal backslash followed by `t` through both
helpers. Compare the stored characters, then reopen and save once more.
`web/app/components/workflow/nodes/code/__tests__/code-parser.spec.ts` ›
"splits parameters outside brackets and strings in Python %s".
Gap: regenerate a Code node with `foo="x,y"` in Python or `{foo = "x,y"}` in JavaScript.
Both keep the comma intact yet include the default in the name and lose the selector.
The annotated Python parameter and the aliased JavaScript property retain it.
Gap: serialize a single paragraph with two consecutive `LineBreakNode` children between
words. It must retain both breaks, just like three paragraphs with an empty one in the middle.
Gap: in `web/app/components/workflow/nodes/http/components/curl-parser.ts`, import
`?name=a=b&item=a?b`. Expect values `a=b` and `a?b`. `extractUrlParams` currently
replaces every equals sign and drops text after the second question mark.
Gap: the current preprocessing chain moves code when `CODE_BLOCK_PLACEHOLDER` precedes a
fence, replaces literal `_TMP_REPLACE_DOLLAR_` with `$` and transforms `<think>` inside
fenced examples. Assert unchanged source and position for each, alongside a real expression
outside the fence that must still render. Also keep a literal `__MARKDOWN_PLACEHOLDER_0__`
unchanged beside a protected link in the RAG cleaner.
`web/app/components/base/markdown/__tests__/markdown-utils.spec.ts` ›
"closes a dangling <think> so the details block is well-formed". Gap: while responding,
render an unclosed thought containing the literal `[ENDTHINKFLAG]`. It currently collapses
and removes the marker. A one-letter variation stays open. Only a real closing tag or a
terminal response should finish the trailing thought.
`web/app/components/share/text-generation/result/__tests__/result-request.spec.ts` ›
"should only parse Object fields while preserving text and normalizing checkboxes",
"should submit $value as an object without changing the editor input".
`web/app/components/app/text-generate/item/__tests__/result-tab.spec.tsx` › "switches between
readable workflow output with attachments and read-only raw output".
Gap: `web/app/components/workflow/run/__tests__/output-panel.spec.tsx` › "renders structured
outputs inside the code editor when height is available" remains an expected failure.
`web/app/components/workflow/run/output-panel.tsx` still serializes the value before the editor.
At a positive height, adding a count beside a file removes its download action.
Passing the object alone restores the action but duplicates it for the single-field
case once the editor's file list expands.
