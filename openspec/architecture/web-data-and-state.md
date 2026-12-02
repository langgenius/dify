# Web data and state

Scope: server state and view state of the web feature — `web/features/new-rag/**` (data hooks
such as `tidy/use-tidy.ts`, `documents/queries.ts`, `documents/state/`, `overview/state.ts`),
`web/service/console/policies/knowledge-fs.ts` and `web/service/knowledge-fs/`.

Read with `web/service/console/README.md` (policy ownership, cache updates after writes) and
`web/docs/toasts.md` (who presents an error). Those documents own the general mechanism; the
rules here are what this feature got wrong and now does.

## Rules

### DKB-WEB-01 — One user action is one request

**Rule.** An action the user sees as one decision (keep one copy and disable the others, settle a
pair of documents) MUST be sent as one request that the server applies to every record or none.
The browser MUST NOT run a sequence of mutations with a cache refresh between them. For Tidy the
plan travels as the first step plus `also` (up to 63 further steps); a plan longer than one
request may carry is split by `planRequests`, each part still atomic, and `undo` and `adopt`
never share a request.

**Why.** The keep-one merge was N requests: a failure half way left some copies disabled and
others not, the findings list had already changed under the remaining steps, and the action could
not be retried.

**Evidence.**
- `aeb882288dd` fix(knowledge-fs): close the MCP scope bypass and address review findings — "A
  keep-one merge is one request (also), applied to every finding or none, instead of a sequence
  of requests with a cache refresh after each."
- `web/features/new-rag/tidy/use-tidy.ts` › `useTidyActions.run`; `tidy/review.ts` ›
  `planRequests`; `api/services/knowledge_fs/tidy_dto.py` › `KnowledgeFSTidyActionPayload.also`.

**Test case.** `web/features/new-rag/tidy/__tests__/review.spec.ts` › "sends a merge as one
request so it applies to every finding or none", "starts another request once one is full",
"never lets an undo share a request"; `api/tests/unit_tests/services/knowledge_fs/test_tidy_dto.py`
› `test_further_actions_settle_other_findings_but_never_undo_or_adopt`.

### DKB-WEB-02 — Never offer a whole-group action computed from part of a paginated list

**Rule.** A group (copies of one document, the findings of one document pair) and any action on
"the whole group" MUST be built from every member. Load all pages needed before grouping (open
Tidy findings: up to `OPEN_FINDING_PAGE_CAP` API pages, then page the cards in the browser).
When the cap is reached, the list says it is incomplete and whole-group actions (keep-one merge,
"newest copy") are withheld for the affected kind; per-item actions remain.

**Why.** Groups were built from one API page: a group whose findings straddled a page boundary
looked smaller, and "keep this copy" left the copies on the next page enabled — the user believed
the duplicates were resolved while retrieval still returned them.

**Evidence.**
- `e7e8dde32fb` fix(knowledge-fs): group Tidy findings across pages and harden client registration
  limits — "Open findings are now loaded across pages (up to a cap) before grouping, and cards
  are paged in the browser. Past the cap, whole-group actions are withheld and the list says why."
- `tidy/use-tidy.ts` › `findingPagesOptions`, `useTidyFindings().partial`;
  `tidy/duplicate-group-card.tsx` › `complete`.

**Test case.** `tidy/__tests__/page.spec.tsx` › "groups copies whose findings span API pages and
merges them in one request", "stops loading at the page cap, says the list is incomplete and
withholds whole-group actions", "still merges copies when only the overlap list beside them is
too long to load"; `tidy/__tests__/review-cards.spec.tsx` › "offers no keep-one merge and names
no newest copy for a group that may lack copies".

### DKB-WEB-03 — Reconcile local state derived from server data every time the data changes

**Rule.** Component state that was initialised from server data (a selected copy, a remembered
"tasks are active" flag) MUST be re-validated against the current data on each render and fall
back to a value that is valid now; it MUST NOT be used as-is after a refetch. Prefer deriving
(`const keep = ids.includes(chosen) ? chosen : newest`) over an effect that resets state, and
read the value from the query that owns it rather than from a second store that can lag.

**Why.** After a poll removed a copy that another reviewer had handled, the card still held the
stale selection: confirming produced a plan that kept a document no longer in the group and so
disabled every remaining copy. On the overview, task atoms briefly reported an older result,
which looked like a new task and restarted polling.

**Evidence.**
- `aeb882288dd` — "a selected copy that left its group falls back to the newest".
- `30d7fbbf4cc` fix(web): stop overview snapshot polling once tasks finish and re-enable skipped
  specs (#47127) — `overview-task-sync.tsx` now "Reads the task list from Query directly: the
  scoped task atoms can briefly report an older result after a task finishes".
- `tidy/duplicate-group-card.tsx` (comment above `keep`).

**Test case.** `tidy/__tests__/review-cards.spec.tsx` › "falls back to the newest copy when the
chosen one leaves the group on refresh";
`overview/__tests__/page-indexing.browser.spec.tsx` › "resumes refreshing visible metrics when a
task starts after polling stopped".

### DKB-WEB-04 — Poll only while something can change on its own

**Rule.** A query MAY have a `refetchInterval` only while the server is doing work the user did
not just trigger (a scan is pending or running, tasks are active); the interval is derived from
the data that says so and turns off when it ends, followed by one last read of what the work
produced. An idle page asks for nothing, or for one small summary at a long interval, and
re-reads on mount and window focus instead. A poll of a multi-page list reads the first page and
keeps the rest while nothing indicates a change.

**Why.** A Tidy tab left open polled settings, summary, findings and scans every few seconds for
knowledge bases where nothing was happening; the overview kept polling snapshots after every task
had finished. Both are load on the API and on KnowledgeFS per open tab.

**Evidence.**
- `56b627899eb` fix(knowledge-fs): address low-severity review findings — "Tidy polls only while a
  scan is active; when idle only the summary is read, once a minute."
- `30d7fbbf4cc` — overview snapshot polling stops when tasks finish and resumes when one starts.
- `tidy/use-tidy.ts` › `WATCHED`, `SCAN_POLL_MS`, `IDLE_SUMMARY_POLL_MS`, `scanIsActive`.

**Test case.** `tidy/__tests__/page.spec.tsx` › "asks for nothing but the summary while no scan
runs and polls again once one does", "polls nothing while Tidy is off", "polls a list of several
API pages with one request while its first page is unchanged";
`overview/__tests__/page-indexing.browser.spec.tsx` › "stops refreshing overview sections after
the task request fails", "keeps refreshing visible metrics until the snapshot catches up with the
completed task".

### DKB-WEB-05 — Cache effects of a write live in the operation's policy and go through invalidateQueryKeys

**Rule.** What must be refreshed after a mutation is declared once, in
`web/service/console/policies/knowledge-fs.ts`, by the operation: await the primary source (the
list or detail the entity is read from) or write the response into it after `cancelQueries`;
leave the rest of the domain to the background fallback; declare other domains a write changes
(a Tidy action can disable a document: findings, documents, overview). Invalidate with
`invalidateQueryKeys`, never `client.invalidateQueries` directly. Call sites pass callbacks to
`mutationOptions({...})`; they MUST NOT spread the options and override a callback, or repeat the
invalidation.

**Why.** Call-site invalidation was forgotten on some screens and duplicated on others; a
callback passed the wrong way silently replaced the policy, so the write succeeded and the screen
kept the old row; an invalidation joined a read that had started before the write and kept the
pre-write response.

**Evidence.**
- `6b6bb591dbc` refactor(web): move shared mutation invalidation into cache policies (#47144).
- `17cb5171621` fix(web): keep mutation cache policies when call sites pass callbacks (#47143).
- `a8aa445900c` fix(web): restart pre-write reads when policies invalidate (#47148).
- `482cdf5f65d` refactor(web): leave dataset and knowledge refreshes to the invalidation fallback
  (#47343).
- `b498c4e9594` refactor(web): run new-rag mutations through contract mutation options (#47130).
- `policies/knowledge-fs.ts` › `invalidateTidyQueries` ("A review action can disable a document,
  so document lists and the overview follow").

**Test case.** `web/service/console/__tests__/mutation-coverage.spec.ts` (fails for a write no
policy, declaration or opt-out covers); lint rules `dify/no-mutation-policy-bypass` and
`dify/prefer-invalidate-query-keys` (`packages/tooling/lint.config.ts`, both `error`).

### DKB-WEB-06 — Each failure is shown once, by the surface that owns it

**Rule.** A failed request is reported once. By default the query cache shows the toast; when a
surface presents the failure itself (inline, in a dialog, as an error state) its query or mutation
MUST set `meta: { errorToast: false }` and MUST then actually present it — an opted-out request
with no other presentation is a silent failure. The text is resolved by the error's `code`
(`describeRequestError` / `useRequestErrorMessage`), keeping the server's actionable reason;
the caller's fallback replaces it only for unknown codes. No second toast in `catch`/`onError`,
and no "silent" request option.

**Why.** The same failure appeared as two toasts, or as a toast behind a dialog that also showed
it, or — for queries that had opted out — as an empty panel with no explanation; generic fallback
text replaced the server's reason (quota, name conflict, model not ready).

**Evidence.**
- `c3221f578a4` fix(web): keep error feedback at business boundaries (#45151).
- `6cda00f7e40` refactor(web): state request error ownership in knowledge call sites (#47216).
- `a5d95213de6` refactor(web): report request errors from the query cache instead of the fetch
  layer (#47220); `38dc09c73d8` refactor(web): remove the silent request option (#47228).
- `2695025ecff` fix(web): give opted-out queries that showed nothing an error state (#47246);
  `830c01f3211` fix(web): show each request failure once where its owner presents it (#47252).
- `0863455d8c8` fix(web): show the server's message in knowledge error handlers (#47248);
  `f37c8c8a8c1` refactor(web): resolve knowledge request errors by code (#47335).
- `03fe4879a43` — `knowledge-fs-task-error.ts` reads the failure from `details`, then `failure`.
- `tidy/use-tidy.ts` › `SILENT`, `useAttempt`, `useActionError` (409 → "changed since you looked").

**Test case.** `tidy/__tests__/page.spec.tsx` › "leaves a failure of a cancelled confirmation in
the dialog, not on the page", "sends the saved review revision for undo and explains a
stale-document refusal"; `web/features/new-rag/settings/__tests__/save-error.spec.ts`;
`web/features/new-rag/__tests__/knowledge-fs-task-error.spec.ts`.

### DKB-WEB-07 — Search and filter on the server, not over the pages already loaded

**Rule.** A search box or status filter over a paginated collection MUST send the term and
filter to the API (debounced, with clearing applied immediately) and page the matches on demand.
Filtering the loaded pages in the browser, or auto-fetching page after page to find matches, is
not allowed.

**Why.** Searching documents only looked at the pages already loaded: a document on page 21 could
not be found, while the client kept scanning task and source history to compensate.

**Evidence.**
- `e8b9a3c7fae` fix(web): search all New RAG documents and restore scrolling (#44818) —
  `filteredDocumentsAtom` (client-side filter) removed; `logicalDocumentsInfiniteOptions` takes
  `{ search, filter }`; `documentRequestSearchAtom` is the debounced projection of the URL state.

**Test case.** `web/features/new-rag/documents/__tests__/page.spec.tsx` › "searches the server
and only fetches another matching page on request", "finds a document beyond twenty unfiltered
pages and clears an exhausted search", "debounces server searches while keeping the input
responsive".

### DKB-WEB-08 — View state lives in the URL; a forward-only cursor's way back lives in memory

**Rule.** The tab, status, page and cursor a list shows are URL state (`nuqs` `useQueryState`
with `parseAsStringLiteral` over the registry's values), so a link reproduces the view and an
unknown value falls back to the default. Because the API pages forward only, "Back" is the trail
of cursors already passed, kept in component state; a view opened from a link has no trail and
its Back leads to the first page. Changing tab or status resets cursor, page and trail. "Next" is
disabled while placeholder data of the previous page is shown.

**Why.** Back from a later page of handled findings or scans jumped to the first page, and a
double click on Next during a transition skipped a page.

**Evidence.**
- `56b627899eb` — "Back returns to the previous page of handled findings and scans."
- `tidy/use-tidy.ts` › `useTidyScans`, `useTidyFindings` (doc comments on the trail).

**Test case.** `tidy/__tests__/page.spec.tsx` › "goes back one page of handled findings at a
time", "goes back to the first page from a linked page, whose earlier pages it cannot know",
"returns from the findings past the cap to the page of cards it left", "goes back one page of
scanned documents at a time", "disables Next while placeholder scan data is shown and returns to
page 1 in a single Back click".

### DKB-WEB-09 — A count and the list beside it describe the same set

**Rule.** When a tab or filter shows a count, every item it counts MUST be reachable in the list
under that tab or filter. Presentation may link related items (a conflict card refers to the
pair's overlap) but MUST NOT fold one item into another so that it disappears from its own
section. Every status the API can filter by is offered, so no finding is unreachable.

**Why.** Folding a pair's overlap finding into its conflict card removed it from the "similar"
list while the tab still counted it: the reviewer saw "1" and an empty list.

**Evidence.**
- `01567efb734` fix(tidy): keep the overlap card when a pair also has conflicts — "made it vanish
  from the list while the kind filter still counted it".
- `tidy/kinds.ts` › `FINDING_STATUSES` ("left out of the filter, a finding in that status could
  never be reached from this page").

**Test case.** `tidy/__tests__/kinds.spec.ts` › "puts every kind on exactly one tab besides the
one that shows everything", "offers every status the API can filter by, outdated decisions
included"; `tidy/__tests__/page.spec.tsx` › "lists findings whose decision is outdated when that
status is asked for".

### DKB-WEB-10 — Finish the save before the editor closes or re-reads

**Rule.** A dialog or inline editor closes only after its mutation succeeded and the primary
cache it reopens from holds the saved value (the policy writes the response into the list, or
awaits its refresh). It MUST NOT close optimistically and refetch afterwards.

**Why.** Editing a golden question closed the editor, then the list refetched: reopening within
that window showed the old text and a second save overwrote the first.

**Evidence.**
- `fbf95d3a044` fix(web): close golden question edits after the save succeeds (#46934) — the
  policy for `goldenQuestions.byQuestionId.patch` cancels reads, writes the returned question
  into every cached page, then invalidates in the background.

**Test case.** `web/features/new-rag/quality/__tests__/golden-question-edit.browser.spec.tsx` ›
"closes after saving and reopens with the saved value while the list refreshes".

### DKB-WEB-11 — Do not put a client timer on work whose length the server decides

**Rule.** The browser MUST NOT abort an upload or other long request on a fixed client timeout.
Cancellation is the user's (an explicit cancel through `AbortController`) or the server's (an
error response); progress is shown instead.

**Why.** A 30-second staging timeout aborted uploads of large files and slow connections that
would have completed, with an error that blamed the document.

**Evidence.**
- `bf38ee59228` fix(web): stop aborting new RAG document uploads after 30s (#44965) —
  `DOCUMENT_STAGING_REQUEST_TIMEOUT` and `DocumentStagingTimeoutError` removed from
  `documents/upload/`.

**Test case.** Gap: Given a staged upload whose request stays pending longer than 30 seconds
(fake timers, `hold()` on the fake API), When time advances, Then the request is not aborted and
the row still shows progress.

### DKB-WEB-12 — Generate client ids with `uuid`, not `crypto.randomUUID`

**Rule.** Idempotency keys, request ids and client-side row ids MUST come from the `uuid`
package (`web/features/new-rag/request-id.ts`). `crypto.randomUUID` is not available on pages
served over plain HTTP, and `Date.now()`/`Math.random()` fallbacks are not unique enough for an
idempotency key.

**Why.** Self-hosted deployments reached over plain HTTP could not start an evaluation or a
retrieval run: the call threw before any request was sent.

**Evidence.**
- `1848a09d8e3` fix(web): generate client IDs without crypto.randomUUID over plain HTTP (#46720)
  — four call sites in `new-rag` (quality evaluation, retrieval runtime, request id, source list)
  switched to `uuid`.

**Test case.** Gap: a lint restriction on `crypto.randomUUID` under `web/features/new-rag`
(`no-restricted-properties`), or a unit test that runs `request-id.ts` with `globalThis.crypto`
lacking `randomUUID`.
