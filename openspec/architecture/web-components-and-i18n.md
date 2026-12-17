# Web components, accessibility and i18n

Scope: React components in `web/` and `packages/dify-ui/` — dialogs and confirmations, focus and
keyboard behaviour, component structure, translations in `web/i18n/locales/`, and what the bundle
ships.

Read with `web/AGENTS.md`, the Dify UI contracts it links (`packages/dify-ui/docs/overlays.md`,
`packages/dify-ui/docs/forms.md`, `packages/dify-ui/docs/accessible-names-and-descriptions.md`),
`web/docs/landmarks.md` and `web/docs/responsive-layout.md`. Data and cache rules are in
[web-data-and-state.md](web-data-and-state.md).

## Rules

### DIFY-UI-01 — Ask before an action that destroys or overwrites, and say what is lost

**Rule.** Every entry point of an action that deletes, overwrites user edits or removes content
from use MUST confirm first; the confirmation names the object in the user's terms and states the
consequence. All entry points of the same action (row menu, bulk toolbar, detail page) share one
confirmation component. The destructive choice is never the highlighted default when a
non-destructive alternative exists. A confirmation is asked only when there is something to
lose, and a consent screen shows a subject the person can recognise (a name, the resources, the
site it returns to) instead of a technical value such as a random port; a name a client gives
itself is a hint, never an identity check.

**Why.** One click silently discards work the user just did; a dialog that leads with the
destructive option steers people into it; a confirmation for a harmless action, or one that shows
"localhost:52159", trains people to approve without reading.

**Evidence.**

- `6e049b1ad51` feat(tidy): adopt one side of a conflict by patching the other document's indexed
  passage — "every reindex entry point (row menu, bulk toolbar, document page) now asks first and
  says so".
- `8de0ea2a52f` feat(tidy): review conflicts per document pair and stop defaulting to disabling a
  document — "neither is the highlighted default".
- `530d8300cfd` fix(web): unify Agent, App, and Knowledge deletion confirmations (#44618).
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

### DIFY-UI-02 — A confirmation acts once, stays while its request runs, and keeps its own failure

**Rule.** A confirm, consent or submit control MUST NOT be able to submit twice: it is disabled
from the first press until the dialog has closed or the page has been left. While the request is
pending the dialog holds focus and cannot be dismissed. If the request fails, the dialog stays
open with its input intact, shows the failure inside itself and can be retried; the failure MUST
NOT surface on the page behind, nor later if the dialog was cancelled meanwhile. A confirmation
is shown only while its action can be started and is dropped — not re-shown later — when the
action becomes unavailable.

**Why.** Pressing Confirm again while the dialog animates out starts a second deletion, rotation
or rebuild; a dialog that closes on failure prints the error away from the control that caused
it and loses what the user typed.

**Evidence.**

- `56b627899eb` fix(knowledge-fs): address low-severity review findings — "the bulk and detail
  confirmations close when the action becomes unavailable and cannot be confirmed twice";
  `aeb882288dd` — "consent cannot be submitted twice", "A failed dialog action no longer
  reappears on the page".
- `47527178f97` fix(web): prevent duplicate MCP URL rotations (#46877).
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

### DIFY-UI-03 — A closing dialog keeps showing what it showed

**Rule.** The request a dialog renders MUST outlive `open=false` until the closing transition has
finished: keep the request in state and toggle `open` separately, key the content by an opening
counter so each opening starts fresh, and reset mutation state when the dialog session ends, not
on the `open` flag. Do not render `{open && <Content/>}`, clear the request in the close handler,
or keep an overlay permanently open and mount/unmount it instead.

**Why.** Clearing on close empties the popup while it is still animating out: title and body
vanish or switch variant for a few frames, focus cannot return to the trigger, and a pending
mutation's state leaks into the next opening.

**Evidence.**

- `5f16a632706` fix(web): align dialog mutation cleanup with session lifetime (#44623);
  `09ec59c7b80` fix(web): align dialog lifecycles across accounts, knowledge, apps, skills, and
  workflows (#46487); `cfe6367531f` fix(web): preserve tool deletion confirmation lifecycle
  (#46848); `68d0cffd004` fix(web): preserve permission set deletion confirmation (#46903).
- `b4ec32a0083` fix(web): eliminate always-open overlay suppressions across Base UI dialogs and
  drawers (#47667).
- `aeb882288dd` — `web/features/new-rag/tidy/confirmation.ts` ("The request stays after the dialog
  closes: the popup is still on screen while it animates out").
- `packages/dify-ui/docs/overlays.md`.

**Test case.** Lint rule `dify/no-always-open-overlay` (`packages/tooling/lint.config.ts`,
`error`); `web/features/new-rag/tidy/__tests__/page.browser.spec.tsx` › "keeps showing what was
asked while the dialog animates out";
`web/app/components/tools/provider/__tests__/delete-confirmation.browser.spec.tsx`.

### DIFY-UI-04 — Return focus to where the user was, or to the nearest thing that still exists

**Rule.** When a dialog or menu closes, focus returns to its trigger. When the action removed the
trigger (the deleted row, the handled card), focus MUST be sent explicitly to a stable neighbour
— the next row, the list container, the create button when the list is now empty — never left on
`<body>`. The focus move does not wait for a list refetch. A control keeps focus while its own
content updates (clearing a value, typing in a search box).

**Why.** After each action keyboard and screen-reader users are thrown to the top of the document
and have to find their place again.

**Evidence.**

- `12ab116fffd` fix(web): preserve focus and align deletion dialog lifecycles (#44743).
- `6ec4738a73c` fix(web): restore row focus after deleting resource access tokens (#46908);
  `fd8d0440424` fix(web): restore list focus after deleting an IP policy (#46819);
  `c213c714723` fix(web): return IP policy dialog focus without waiting for the list (#46816).
- `07152b0383d` fix: retain model selector focus after clearing defaults (#44399);
  `4fdf900f2a0` fix(web): keep marketplace catalog focus when the header slot hides on resize
  (#47097).
- `e1c2a42e0d3` introduced batched prompt edits (#48581). A pending edit could move focus
  from the variable search field to the page while the user was typing.

**Test case.**
`web/app/components/header/account-setting/resource-access-token-page/__tests__/delete-token.browser.spec.tsx`
› "returns focus to the opener on cancel and to the next row on successful deletion";
`web/features/new-rag/list/__tests__/delete-knowledge-space.browser.spec.tsx` › "returns focus to
the menu button on cancellation";
`web/features/new-rag/tidy/__tests__/page.browser.spec.tsx` › "keeps focus on the review queue
after processing removes the evidence button".

### DIFY-UI-05 — A dialog holding a draft does not close on a backdrop press, and submits as a form

**Rule.** A dialog in which the user types MUST set `disablePointerDismissal`; it closes through
Cancel, Escape or a successful submit. Save and submit flows live in a real form (Dify UI `Form`
or a native `<form>`) with visible labels, accessible errors at the field and a primary button of
`type="submit"`. Client-side validation is shown at the field, never in a toast.

**Why.** A stray click outside the dialog discards a half-written draft, and Enter in a field
does nothing because the button is a click handler outside a form.

**Evidence.**

- `web/AGENTS.md` › Package Contracts ("Give save and submit flows a real form boundary with
  visible labels and accessible errors"); `packages/dify-ui/docs/forms.md`.
- `f1b8e7f08bd` fix(web): keep draft dialogs open on backdrop press (#46778).
- `a6a6c03f854` fix(web): standardize the invitation account setup form (#46730).

**Test case.** Gap: Given a dialog with typed text, When the backdrop is pressed, Then the dialog
stays open with the text — a browser spec per draft dialog, or a lint rule that requires
`disablePointerDismissal` on a `Dialog` that contains a form.

### DIFY-UI-06 — Split a component by responsibility; the opener owns its dialog

**Rule.** A route or page component composes; it does not fetch, group, decide and render in one
file. Split into data hooks (one per surface), pure logic modules, registries, one component per
item type and one dialog component per variant. A file that needs a second responsibility is
split in the change that adds it. A dialog is owned by the feature (or the list) that opens it,
not registered in a global provider, and a list mounts one dialog for the selected item rather
than a dialog and its mutation per row.

**Why.** In a page-sized file, state, requests and markup cannot be reviewed separately — that is
where a stale selection, an error on the wrong surface and a per-page grouping bug hid. A dialog
per row multiplies mounted mutations and makes focus return impossible to reason about.

**Evidence.**

- `aeb882288dd` — a page of about 800 lines "is split into data hooks, a settings card, the …
  lists and one dialog per variant"; `56b627899eb` — an 861-line cards file "is split by card
  type"; "A document row mounts its reindex confirmation only when asked".
- `ca8578aca64` refactor(web): move dialog ownership to the features that open them (#46454);
  `2c31d9709a5` refactor(web): own list item dialogs at the list (#47100).
- `.agents/skills/how-to-write-component/SKILL.md`.

**Test case.** `web/features/new-rag/documents/__tests__/reindex-call-sites.spec.tsx` › "gives a
row its confirmation, and the action behind it, only once a reindex is asked for". Gap: no size
guard for components (only browser specs are capped, at 500 lines, by
`web/scripts/check-browser-spec-policy.ts`).

### DIFY-UI-07 — One typed registry per concept, checked against the contract type

**Rule.** Everything the UI knows about the members of a set (kinds, statuses, sections,
providers) lives in one registry object declared
`as const satisfies Record<ContractUnion, Entry>`, where the union comes from the generated
contract type. Tabs, filters, labels, icons and URL parsers are derived from the registry; no
`switch` or ad-hoc map over the same values elsewhere.

**Why.** With the values spelled out in several components, a value the API starts returning has
no label or filter entry and such items cannot be reached. With `satisfies`, a member added to
the contract does not compile until it has an entry.

**Evidence.**

- `aeb882288dd` — "Kinds and statuses have one typed registry" (`web/features/new-rag/tidy/kinds.ts`);
  "Agents have one registry" (`web/features/mcp-connect/agents.ts`).
- `33fe3ac7ac3` — named enums in the generated schema give the registry its key type
  (DIFY-ARCH-04).
- `cd452d4752` fix(workflow): collect single-step inputs for Agent V2 (#48399) excluded
  reserved namespaces from task inputs, but the picker still offered them (#47530).
  The picker, validation and debug form now share the same exclusions.
- DIFY-3144 — External Agent help links forced self-hosted guides even when the deployment had
  its own documentation. Use the shared document resolver and generated product availability
  in `web/types/doc-paths.ts` when linking to a guide.

**Test case.** `pnpm -C web type-check` (a missing registry entry is a compile error);
`web/features/new-rag/tidy/__tests__/kinds.spec.ts` › "puts every kind on exactly one tab besides
the one that shows everything".

### DIFY-UI-08 — Every user-facing string is a translation key present in every locale

**Rule.** No user-visible text, `aria-label` or title is a string literal — product and feature
names included. A key is added to `web/i18n/locales/en-US/` and, in the same commit, to every
other supported locale with a localised value in that locale's own terminology, in the namespace
that owns the surface; `web/i18n/resources.generated.d.ts` is regenerated; removing a key removes
it everywhere. Backend-rendered templates (emails) exist for every supported language too.

**Why.** A hard-coded name shows English in every language; a key missing in one locale shows the
key or falls back silently; a locale filled by copying another shows the wrong script or
terminology.

**Evidence.**

- `web/AGENTS.md` — "When adding or renaming a key, update every supported locale with the correct
  localized value."
- `c00770708c1` feat(tidy): call the feature 内容体检 in Chinese and translate its name in other
  languages — a product name hard-coded in three places.
- `3065c411754` fix(web): translate the Evaluation copy in every locale (#47147);
  `3d66c3a25d2` fix(web): use 评测 consistently for Evaluation in Chinese (#47161).
- `7ae3af472c7` fix(i18n/zh-Hant): use Taiwan terminology and fix Simplified strings (#44175);
  `32b610710b9` fix(i18n): repair broken tr-TR date formats and glued fragments (#41484).
- `712f601dff3` fix(api): add zh-Hans account deletion success template (#43504).

**Test case.** `pnpm -C web i18n:check` (`web/scripts/generate-i18n-types.ts --check` and
`web/scripts/check-i18n.js`); CI "Check generated i18n types"; lint rules
`dify/require-i18n-namespace` and `dify/require-t-function-namespace`. Gap: no lint rule forbids
string literals in JSX text or `aria-label`.

### DIFY-UI-09 — Interactive things are real controls built from Dify UI primitives

**Rule.** Anything the user can activate is a `button`, link or a `@langgenius/dify-ui`
primitive with an accessible name — not a `div` with `onClick`. Menus, popovers, dialogs and
tooltips use the Dify UI primitive that owns that behaviour; a hand-built look-alike (a popover
acting as a menu, a wrapper that recreates overlay behaviour, a redundant controlled `open`
state) is not allowed. Colours come from design tokens so every theme works, and the final
focusable element keeps a visible focus indicator. Pages keep one `main` landmark from the
layout.

**Why.** A click-only `div` cannot be reached or operated with a keyboard and is invisible to
assistive technology; a hand-built menu has no arrow-key navigation or focus return; a hard-coded
colour is unreadable in dark mode.

**Evidence.**

- `web/AGENTS.md` › Package Contracts; `web/docs/landmarks.md`.
- `a4047a3880a` feat: connect external A2A agents (#47361) — app links in a popover lacked
  menu navigation and a modal test drawer blocked interaction with the agent overview.
- `47b92be2c68` fix(web): drop redundant cursor-pointer and turn click-only divs into buttons
  (SNP-1321) (#47478).
- `ac7364bef46` refactor(web): replace fake-menu popovers with Menu and drop redundant open state
  (#47630); `c42ecb4fc60` fix(web): migrate explanatory info/question tooltips to Infotip (#47633).
- `e4f5153090f` fix(web): eliminate all jsx-a11y oxlint suppressions (#47670);
  `c04a9ae2383` fix(web): eliminate hardcoded light-only colors and fix keyboard accessibility
  (#47603).
- `518bd238f5d` fix: improve document list accessibility (#42826); `6b8e067e669` fix(web):
  stabilize IP policy dialog keyboard and focus (#46779).
- DIFY-3167 — Named Base UI `Field` controls (`Radio`, `Select`) render `position: absolute`
  visually-hidden inputs that escaped non-positioned settings scroll containers into outer
  `overflow-hidden` layout shells (`DatasetDetailLayout`), causing clicking a radio option to
  scroll the shell out of reach. Keep `relative` on the named `Field` / settings scroll container
  and prefer `overflow-clip` on non-scrolling layout shells.

**Test case.** Lint: `jsx-a11y/click-events-have-key-events`,
`jsx-a11y/no-static-element-interactions`, `dify/no-redundant-cursor-pointer`
(`packages/tooling/lint.config.ts`); `.github/workflows/accessibility-e2e.yml`.

### DIFY-UI-10 — Import only what a module exports for others; no cycles, no leaked render values

**Rule.** A symbol is exported only when another file imports it; helpers used in one file stay
module-private. Modules do not import each other in a cycle and do not re-export through barrel
files. A component file exports components only. A JSX condition is a boolean expression, not a
value React would render when falsy-but-not-false (`0`, `''`).

**Why.** Unused exports and cycles fail the dead-code job after review is finished and hide a
module's real interface; a cycle makes load order decide which value is `undefined`;
`{value && <X/>}` with a number prints a stray `0`.

**Evidence.**

- `33fe3ac7ac3` — "Web: exports nobody imports are no longer exported; one conditional render no
  longer risks leaking a value".
- `fb10acdf221` refactor(web): eliminate circular dependencies in workflow components (#47538);
  `8414caa4cb9`, `2c1ba703248`, `c47eb0d56ec` — the same for datasets and plugin services, base
  form components and the prompt editor.
- `c9380bc12af` refactor(web): clear react/only-export-components and no-barrel-files
  suppressions (#47671).

**Test case.** `pnpm knip`, `pnpm knip:cycles`, `pnpm knip:production` from the repository root
(CI "Web and packages dead code check", "Web and packages circular dependency check", "Web dead
code check production"); lint `no-barrel-files/no-barrel-files` and
`react/only-export-components`. Gap: no enabled lint rule reports a leaked conditional render of
a number or string.

### DIFY-UI-11 — Heavy widgets load on demand and are not in the initial bundle

**Rule.** A large dependency used on some screens only (code editor, chart library, per-node
configuration panels) MUST be loaded lazily behind a skeleton, and MUST NOT be imported
statically from a module that every route or a public page loads. A change that moves client
bundle size past the reporting thresholds explains why in the pull request.

**Why.** One static import puts megabytes of editor code into the first load of pages that never
show an editor, including the public web app.

**Evidence.**

- `b1fbb695b2a` perf(web): lazy-load Monaco CodeEditor to drop it from public initial bundles
  (#47589); `5f6bb5e6d38` perf(workflow): lazy load node configuration panels (#42970).
- `web/docs/bundle-size.md`.

**Test case.** `.github/workflows/web-bundle-size.yml` (compares client JS and CSS of the base
and merge commits and comments past the thresholds);
`web/app/components/workflow/nodes/__tests__/lazy-panel.spec.tsx`.

### DIFY-UI-12 — One component tree at every width

**Rule.** A responsive surface renders one component tree; CSS decides how it looks at each
breakpoint. JavaScript reads the width only for behaviour CSS cannot express, through
`@langgenius/dify-ui/use-media-query` at the Tailwind breakpoints. Do not render a different
tree per breakpoint, copy the media query into state, or use width as a device check
(`isMobile`).

**Why.** Crossing a breakpoint — including by zooming — remounts the subtree and drops focus and
local state; state and screen disagree after the width changes.

**Evidence.**

- `web/docs/responsive-layout.md`.
- `4fdf900f2a0` fix(web): keep marketplace catalog focus when the header slot hides on resize
  (#47097) — focus was lost when a breakpoint swapped the element that held it.

**Test case.**
`web/app/components/plugins/marketplace/home/__tests__/home-catalog-handoff.browser.spec.tsx` ›
"keeps real catalog links keyboard-operable as the mobile header appears and disappears". Gap: no
lint rule flags conditional rendering on a media-query hook.
