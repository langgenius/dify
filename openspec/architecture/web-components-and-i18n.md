# Web components and i18n

Scope: the React components of the feature — `web/features/new-rag/**/*.tsx`, in particular
`tidy/`, `agent-access/`, `documents/`, `quality/`, `list/`, `settings/`, `space/shell.tsx` — and
their translations in `web/i18n/locales/*/knowledge-*.json`.

Read with `web/AGENTS.md`, `web/features/new-rag/README.md` (ownership, translation namespaces)
and the Dify UI overlay and form contracts it links. Data and cache rules are in
[web-data-and-state.md](web-data-and-state.md).

## Rules

### DKB-UI-01 — Ask before an action that destroys or overwrites, and say what is lost

**Rule.** Every entry point of an action that removes content from retrieval or overwrites user
edits (disable a document, keep-one merge, adopt a side, reindex, delete) MUST confirm first, and
the confirmation names the object and the consequence ("the source file overwrites chunk edits").
All entry points of the same action (row menu, bulk toolbar, detail page) share one confirmation
component. The destructive choice is never the highlighted default when a non-destructive
alternative exists; the alternatives are offered on equal footing.

**Why.** Reindexing rebuilds chunks from the source file: one click silently discarded a passage
a reviewer had just corrected through Tidy. Review cards that led with "disable this document"
steered reviewers into removing whole documents from retrieval to settle one sentence.

**Evidence.**
- `6e049b1ad51` feat(tidy): adopt one side of a conflict by patching the other document's indexed
  passage — "every reindex entry point (row menu, bulk toolbar, document page) now asks first and
  says so"; adds `documents/reindex-confirm-dialog.tsx`.
- `8de0ea2a52f` feat(tidy): review conflicts per document pair and stop defaulting to disabling a
  document — "neither is the highlighted default".
- `530d8300cfd` fix(web): unify Agent, App, and Knowledge deletion confirmations (#44618).

**Test case.** `web/features/new-rag/documents/__tests__/reindex-confirm-dialog.spec.tsx` ›
"warns that the source file overwrites chunk edits and reindexes only once confirmed";
`tidy/__tests__/page.spec.tsx` › "keeps source comparison visible and explicitly confirms the
document to disable", "offers keeping both overlapping documents on equal footing with disabling
one"; `agent-access/__tests__/mcp-connector-panel.spec.tsx` › "deletes a personal token after
confirmation".

### DKB-UI-02 — A confirmation acts once, and goes away when its action stops being possible

**Rule.** A confirm or consent button MUST NOT be able to submit twice: it is disabled from the
first press until the dialog has closed or the browser has left the page. A confirmation is shown
only while its action can be started (`useReindexConfirmation(available)`): when the action
begins, the selection changes or the permission is lost, the request is dropped, and it does not
reappear by itself when the action becomes possible again.

**Why.** Pressing Confirm again while the dialog animated out started a second reindex; the
consent page could be approved twice while the browser returned to the agent; a confirmation left
open over an unavailable action did nothing when confirmed.

**Evidence.**
- `56b627899eb` fix(knowledge-fs): address low-severity review findings — "the bulk and detail
  confirmations close when the action becomes unavailable and cannot be confirmed twice".
- `aeb882288dd` — "consent cannot be submitted twice".
- `documents/use-reindex-confirmation.ts`; `agent-access/authorize-page.tsx`.

**Test case.** `documents/__tests__/reindex-confirm-dialog.browser.spec.tsx` › "starts one
reindex when confirm is pressed again while the dialog closes";
`documents/__tests__/reindex-confirm-dialog.spec.tsx` › "drops the request when the reindex stops
being available and does not bring it back"; `documents/__tests__/reindex-call-sites.spec.tsx` ›
"withdraws the question when the row can no longer be reindexed";
`agent-access/__tests__/authorize-page.spec.tsx` › "takes one decision: nothing can be sent again
while the browser returns to the agent".

### DKB-UI-03 — An error raised by a dialog's action stays in that dialog

**Rule.** A failure of an action started from a dialog is shown inside the dialog, which stays
open with its input intact and can be retried; it MUST NOT surface on the page behind, and it
MUST NOT surface later if the dialog was cancelled meanwhile. Each surface keeps its own error
(`useAttempt`), cleared when a new attempt or a new dialog starts; the action's promise rejects
with the cause and resolves only when the dialog may close.

**Why.** A failed confirmation closed the dialog and printed the error on the page, away from the
control that caused it, and the same error reappeared after the user had cancelled.

**Evidence.**
- `aeb882288dd` — "A failed dialog action no longer reappears on the page".
- `tidy/use-tidy.ts` › `useAttempt`; `tidy/dialogs.tsx` › `DialogActions` ("Each resolves once
  the dialog may close and rejects with the cause to show in it").

**Test case.** `tidy/__tests__/page.spec.tsx` › "keeps the cost confirmation open on failure and
allows an explicit retry", "leaves a failure of a cancelled confirmation in the dialog, not on
the page".

### DKB-UI-04 — A closing dialog keeps showing what it showed

**Rule.** The request a dialog renders MUST outlive `open=false` until the closing transition has
finished: keep the request in state and toggle `open` separately (`useConfirmation`), key the
content by an opening counter so each opening starts fresh, and reset mutation state when the
dialog session ends, not on the `open` flag. Do not render `{open && <Content/>}` or clear the
request in the close handler.

**Why.** Clearing the request on close emptied the popup while it was still animating out: the
title and body vanished or switched to another variant for a few frames, and a pending mutation's
state leaked into the next opening.

**Evidence.**
- `aeb882288dd` — `tidy/confirmation.ts` ("The request stays after the dialog closes: the popup is
  still on screen while it animates out").
- `5f16a632706` fix(web): align dialog mutation cleanup with session lifetime (#44623);
  `09ec59c7b80` fix(web): align dialog lifecycles across accounts, knowledge, apps, skills, and
  workflows (#46487).

**Test case.** `tidy/__tests__/page.browser.spec.tsx` › "keeps showing what was asked while the
dialog animates out".

### DKB-UI-05 — Return focus to where the user was, or to the nearest thing that still exists

**Rule.** When a dialog or menu closes, focus returns to its trigger. When the action removed the
trigger (the reviewed card left the queue, the deleted row is gone), focus MUST be sent
explicitly to a stable container (`finalFocus` returning `false` after focusing the queue), never
left on `<body>`. While an action is pending the dialog holds focus and cannot be dismissed.

**Why.** After a review action the card and its button disappeared and keyboard focus fell to the
top of the document: a keyboard or screen-reader user had to find the queue again after every
decision.

**Evidence.**
- `12ab116fffd` fix(web): preserve focus and align deletion dialog lifecycles (#44743) — in
  `documents/actions-dropdown.tsx` the rename dialog became a form (`RenameDocumentForm`,
  `onClose`) inside a dialog its opener owns, so closing returns focus to the row's menu button.
- `tidy/page.tsx` › `restoreQueueFocusRef`, `finalFocus`.

**Test case.** `tidy/__tests__/page.browser.spec.tsx` › "restores keyboard focus to the toggle
when token consent is cancelled", "keeps focus on the review queue after processing removes the
evidence button"; `list/__tests__/delete-knowledge-space.browser.spec.tsx` › "returns focus to
the menu button on cancellation"; `documents/__tests__/delete-document.browser.spec.tsx` › "holds
focus and prevents dismissal while deletion is pending".

### DKB-UI-06 — A dialog holding a draft does not close on a backdrop press, and submits as a form

**Rule.** A dialog in which the user types (create, edit a source, edit or import golden
questions) MUST set `disablePointerDismissal`; it closes through Cancel, Escape or a successful
submit. Its fields live in a real `<form>` whose primary button is `type="submit"`.

**Why.** A stray click outside the dialog discarded a half-written draft, and Enter in a field
did nothing because the button was a click handler outside a form.

**Evidence.**
- `f1b8e7f08bd` fix(web): keep draft dialogs open on backdrop press (#46778) — `create/page.tsx`,
  `quality/golden-question-dialog.tsx`, `sources/source-edit-dialog.tsx` gain
  `disablePointerDismissal`; the import dialog becomes a form.

**Test case.** Gap: Given the golden-question dialog with typed text, When the backdrop is
pressed, Then the dialog stays open with the text (a browser spec next to
`quality/__tests__/golden-question-edit.browser.spec.tsx`).

### DKB-UI-07 — Split a component by responsibility before it becomes a page-sized file

**Rule.** A route component composes; it does not fetch, group, decide and render in one file.
The split used by Tidy is the reference: data hooks (`use-tidy.ts`, one hook per surface), pure
planning logic (`review.ts`), registries (`kinds.ts`), one component per card type
(`duplicate-group-card.tsx`, `pair-card.tsx`, `pair-group-card.tsx`, shared `card-parts.tsx`),
lists (`findings-list.tsx`, `scan-list.tsx`), one dialog component per variant behind one
dispatcher (`dialogs.tsx`). A file that needs a second responsibility is split in the change that
adds it; a component mounts expensive children (a confirmation and the mutation behind it) only
when asked.

**Why.** `tidy/page.tsx` had grown to about 800 lines and `review-cards.tsx` to 861: the stale
selection, the error shown on the wrong surface and the per-page grouping bug were all in code
where state, requests and markup could not be reviewed separately. Every document row also
mounted its own reindex dialog and mutation.

**Evidence.**
- `aeb882288dd` — "TidyPage is split into data hooks, a settings card, the scan and findings
  lists and one dialog per variant" (`page.tsx` −803 lines).
- `56b627899eb` — "review-cards.tsx is split by card type" (file of 861 lines deleted); "A
  document row mounts its reindex confirmation only when asked".

**Test case.** `documents/__tests__/reindex-call-sites.spec.tsx` › "gives a row its confirmation,
and the action behind it, only once a reindex is asked for";
`documents/__tests__/reindex-confirm-dialog.spec.tsx` › "stays out of the page until a reindex is
requested". Gap: no size guard for components (only browser specs are capped, at 500 lines, by
`web/scripts/check-browser-spec-policy.ts`); `agent-access/personal-token-dialogs.tsx` (632
lines) and `mcp-connector-panel.tsx` (513) are already past the size that triggered both splits.

### DKB-UI-08 — One typed registry per concept, checked against the contract type

**Rule.** Everything the UI knows about the members of a set (finding kinds, review statuses,
sections, known agents) lives in one registry object, declared
`as const satisfies Record<ContractUnion, Entry>` where the union comes from the generated
contract type (`KnowledgeFsTidyFindingResponse['kind']`). Tabs, filters, labels, icons and URL
parsers are derived from the registry. No `switch` or ad-hoc map over the same values elsewhere.
A set the product defines itself (agents) is one exported list whose entries carry everything
agent-specific.

**Why.** Kinds and statuses were spelled out in several components; a status the API returned
had no label or no filter entry and such findings could not be reached. With `satisfies`, a
member added to the contract does not compile until it has an entry.

**Evidence.**
- `aeb882288dd` — "Kinds and statuses have one typed registry" (`tidy/kinds.ts`); "Agents have
  one registry" (`agent-access/agents.ts`, replacing constants in `agent-access.ts`).
- `33fe3ac7ac3` — named enums in the console schema give the registry its key type
  (DKB-PROXY-07).

**Test case.** `pnpm -C web type-check` (a missing registry entry is a compile error);
`tidy/__tests__/kinds.spec.ts` › "puts every kind on exactly one tab besides the one that shows
everything"; `agent-access/__tests__/agents.spec.ts` › "has distinct agents", "does not guess at
a client it does not know".

### DKB-UI-09 — Every user-facing string is a translation key present in all 25 locales, product names included

**Rule.** No user-visible text, `aria-label` or title is a string literal — including the
feature's own name. A key is added to `web/i18n/locales/en-US/` and to every other locale in the
same commit with a localized value, in the namespace that owns the surface
(`web/features/new-rag/README.md` table; shell and navigation labels stay in `knowledgeSpace`),
and `web/i18n/resources.generated.d.ts` is regenerated. Removing a key removes it from every
locale.

**Why.** The sidebar item, page title and dialog title said "Tidy" in every language because the
name was hard-coded in three places; the Chinese product name (内容体检) could not be shown.

**Evidence.**
- `c00770708c1` feat(tidy): call the feature 内容体检 in Chinese and translate its name in other
  languages — `space/shell.tsx`: `'Tidy'` → `t(($) => $['tidy.name'])` (label, `aria-label`,
  page title).
- `e7e8dde32fb`, `aeb882288dd`, `f09e5683102` — each change of copy touches all 25 locale files
  and the generated types.

**Test case.** `pnpm -C web i18n:check` (`generate-i18n-types.ts --check` and `check-i18n.js`);
CI "Check generated i18n types" (`vp run i18n:check-types`). Gap: no lint forbids string literals
in JSX text or `aria-label` under `web/features/new-rag`.

### DKB-UI-10 — Show a person something they can recognise before asking them to approve it

**Rule.** A consent or confirmation screen names its subject in the user's terms: the agent's
name, the knowledge bases, the site it returns to. A technical value that means nothing to the
approver (a random loopback port) is replaced by a description ("return to <agent> on this
device"); hosted agents still show their redirect host. A name a client gives itself is displayed
as a hint only and is never treated as an identity check.

**Why.** The consent page for Claude Code showed "localhost:52159": a person cannot tell a
legitimate callback from a hostile one from that, and approves blindly.

**Evidence.**
- `f09e5683102` fix(knowledge-agent): name the agent instead of a loopback port on the consent
  page.
- `agent-access/agents.ts` › `recogniseAgent` ("a hint for the eye, never an identity check").

**Test case.** `agent-access/__tests__/authorize-page.spec.tsx` › "names the agent instead of a
loopback port, and the site for a hosted agent".

### DKB-UI-11 — Show what was dropped when the UI corrects stale input

**Rule.** When a form opens on data that is no longer valid (a connection whose knowledge bases
were blocked or deleted since), the UI removes the invalid entries, tells the user which were
removed, and saves the rest; it MUST NOT send them back and fail, nor drop them silently. Ids a
component generates for labels and descriptions come from `useId`, so two instances on one page
do not collide.

**Why.** Editing a connection re-submitted bases the member could no longer choose: the save was
refused with a list of ids and the connection could not be edited at all.

**Evidence.**
- `aeb882288dd` — "Editing a connection drops knowledge bases that are blocked or gone".
- `agent-access/personal-token-dialogs.tsx`, `agent-access/knowledge-base-options.ts`.

**Test case.** `agent-access/__tests__/mcp-connector-panel.spec.tsx` › "drops knowledge bases a
connection can no longer have, says so, and saves the rest", "names the bases the server
refused"; `tidy/__tests__/page.spec.tsx` › "names each switch through ids of its own, so two
pages in one document do not collide".

### DKB-UI-12 — Export only what another module imports, and render conditions as booleans

**Rule.** A symbol is exported only when another file imports it; helpers used in one file stay
module-private. A JSX condition is a boolean expression (`Boolean(children) || Boolean(error)`),
not a value that React would render when falsy-but-not-false (`0`, `''`).

**Why.** Unused exports fail the dead-code check after the feature review is finished, and hide
which functions are a module's real interface; `{value && <X/>}` with a numeric or string value
prints a stray `0` or leaks the value into the page.

**Evidence.**
- `33fe3ac7ac3` — "Web: exports nobody imports are no longer exported; one conditional render no
  longer risks leaking a value" (`agent-access/agents.ts`, `tidy/review.ts`, `tidy/dialogs.tsx`).

**Test case.** `pnpm knip` and `pnpm knip:production` from the repository root (CI: "Web and
packages dead code check", "Web dead code check production"). Gap: the lint rule that reports a
leaked conditional render was not identified in `packages/tooling/lint.config.ts`; confirm it is
enabled for `web/features/new-rag` or add it.
