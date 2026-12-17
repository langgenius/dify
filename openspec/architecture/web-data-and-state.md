# Web data and state

Scope: server state and view state in `web/` — how the application calls the API, caches and
refreshes what it read, reports failures, and keeps local state consistent with the server.

Read with `web/AGENTS.md`, `web/service/console/README.md` (policy ownership, cache updates after
writes) and `web/docs/toasts.md` (who presents an error). Those documents own the mechanisms; the
rules below are what a reviewer checks, with the fixes that show why.

## Rules

### DIFY-WEB-01 — Call the backend through the generated contract client only

**Rule.** New and migrated backend calls MUST use the owning generated client and its query
options (`consoleQuery`/`consoleClient`, `webAppQuery`/`webAppClient`,
`marketplaceQuery`/`marketplaceClient`). Handwritten REST helpers, DTO mirrors, thin forwarding
hooks, type casts on responses and edits to generated files are not allowed. A query whose input
is not known yet is disabled with `skipToken`, not called with a placeholder value. Mutations go
through `mutationOptions()` so they carry the generated mutation key.

**Why.** A hand-written wrapper compiles against a shape someone typed once; when the API changes
it keeps compiling and fails at runtime. A hand-written `useMutation` is invisible to the cache
refresh that every write gets, so the screen keeps the old data.

**Evidence.**

- `web/AGENTS.md` › Package Contracts; `web/service/console/README.md` › Freshness ("forwarding
  hooks and handwritten API DTOs create a second owner").
- `e0bbae0a54e` refactor(web): retire thin service wrappers and connect callers directly (#47574);
  `a8c51cd13d0` refactor(web): let contract types flow through web/service instead of casts
  (#47120); `96a8b647cf0` refactor(web): retire legacy base/fetch service dependencies in share
  and device-flow (#47540).
- `51a028ca684` refactor(web): gate missing query params with skipToken instead of placeholder
  inputs (#47133); `5e2ae463e2c` fix(web): patch oRPC so skipToken inputs use TanStack's skipToken
  queryFn (#47141).
- `b498c4e9594` refactor(web): run new-rag mutations through contract mutation options (#47130);
  `90593c359f5` refactor(web): run component mutations through mutation options (#47129).

**Test case.** `web/service/console/__tests__/skip-token.spec.ts`;
`web/service/console/__tests__/mutation-coverage.spec.ts`; lint rule
`dify/no-query-data-type-parameters` (`packages/tooling/lint.config.ts`); `pnpm -C web
type-check`. Gap: no lint rule forbids a new handwritten `fetch`/REST helper for an endpoint that
has a generated contract.

### DIFY-WEB-02 — One user action is one request

**Rule.** An action the user sees as one decision MUST be sent as one request that the server
applies to every affected record or to none. The browser MUST NOT run a sequence of mutations
with a cache refresh between them. When the action is larger than one request may carry, it is
split into parts that are each atomic, and steps that must not be combined never share a request.

**Why.** With N requests, a failure half way leaves some records changed and others not, the list
has already changed under the remaining steps, and the action cannot be retried safely.

**Evidence.**

- `aeb882288dd` fix(knowledge-fs): close the MCP scope bypass and address review findings — "A
  keep-one merge is one request …, applied to every finding or none, instead of a sequence of
  requests with a cache refresh after each."
- `eab9a8b4515` feat(builder): introduce Dify App Builder (#47022) — a failed start could
  restore an opening prompt that session creation had already saved. The composer checks
  whether this submission created a session so an older session ID cannot hide an unsent draft.
- `web/docs/toasts.md` › Errors ("For multi-request actions, let the business flow choose one
  message for the overall result") — the fallback when one request is not possible.

**Test case.** `web/features/dify-builder/session/__tests__/use-session-controller.spec.tsx` ›
"does not offer the saved opening prompt again when $endpoint fails with $code",
"keeps an unsent prompt when draft sync fails after a failed session restore".
`web/features/new-rag/tidy/__tests__/review.spec.ts` › "sends a merge as one
request so it applies to every finding or none", "starts another request once one is full".

### DIFY-WEB-03 — Never offer a whole-group action computed from part of a paginated list

**Rule.** A group, a total, or any action on "all of them" MUST be built from every member. Load
all pages needed before grouping (up to a stated cap), then page the result in the browser. When
the cap is reached, the list says it is incomplete and whole-group actions are withheld;
per-item actions remain.

**Why.** Groups built from one API page look smaller than they are: "keep this one, disable the
rest" leaves the members on the next page untouched while the user believes the group is settled.

**Evidence.**

- `e7e8dde32fb` fix(knowledge-fs): group Tidy findings across pages and harden client registration
  limits — "Open findings are now loaded across pages (up to a cap) before grouping … Past the
  cap, whole-group actions are withheld and the list says why."

**Test case.** `web/features/new-rag/tidy/__tests__/page.spec.tsx` › "groups copies whose findings
span API pages and merges them in one request", "stops loading at the page cap, says the list is
incomplete and withholds whole-group actions".

### DIFY-WEB-04 — Derive from the query; do not copy server data into state

**Rule.** A component reads server data from the query that owns it. It MUST NOT copy that data
into `useState`, an atom or a store and keep the copy in sync with an effect. State that was
chosen from server data (a selected item, a remembered flag) is re-validated against the current
data on each render and falls back to a value that is valid now
(`const keep = ids.includes(chosen) ? chosen : newest`). When a form opens on data that is no
longer valid, the invalid entries are removed, the user is told which, and the rest is saved.

**Why.** After a refetch the copy is stale: confirming acts on an item that no longer exists, a
lagging store looks like a new event and restarts work, and a form re-submits values the server
now refuses so it can never be saved.

**Evidence.**

- `aeb882288dd` — "a selected copy that left its group falls back to the newest"; "Editing a
  connection drops knowledge bases that are blocked or gone".
- `a4047a3880a` feat: connect external A2A agents (#47361) — opening the connection editor
  refetched fresh details to initialize a local copy before the user had made any edits.
- `30d7fbbf4cc` fix(web): stop overview snapshot polling once tasks finish and re-enable skipped
  specs (#47127) — a second store "can briefly report an older result after a task finishes".
- `9d920ce8bb1` refactor(web): read tool actions, code defaults and log rows from queries instead
  of copies (#47134); `ccbf7b061a5` refactor(web): derive the share conversation list from the
  query cache (#47125); `6f59eedac4f` refactor(web): derive the GitHub bundle item payload from
  its query (#47135).
- `5613273ee01` fix(web): eliminate all eslint-react/set-state-in-effect suppressions (#47675).
- `1b8e80a722d` fix: Ensure chat history refreshes when switching back to conversations (#30389)
  — the query refreshed, but the chat had already initialized from cached history and sent
  follow-ups against the previous answer (#34801).

**Test case.** Lint `eslint-react/set-state-in-effect` (`error` in `packages/tooling/lint.config.ts`);
`web/features/new-rag/tidy/__tests__/review-cards.spec.tsx` › "falls back to the newest copy when
the chosen one leaves the group on refresh";
`web/features/new-rag/agent-access/__tests__/mcp-connector-panel.spec.tsx` › "drops knowledge
bases a connection can no longer have, says so, and saves the rest".

### DIFY-WEB-05 — Poll only while something can change on its own

**Rule.** A query MAY have a `refetchInterval` only while the server is doing work the user did
not just trigger; the interval is derived from the data that says so and turns off when the work
ends, followed by one last read of the result. An idle page asks for nothing (or for one small
summary at a long interval) and re-reads on mount and window focus. Polling is a query option,
not a hand-written timer loop, and a poll of a multi-page list reads the first page while nothing
indicates a change.

**Why.** A tab left open polls several endpoints every few seconds for data where nothing is
happening, or keeps polling after every task finished: load on the API and its dependencies per
open tab, for nothing.

**Evidence.**

- `56b627899eb` fix(knowledge-fs): address low-severity review findings — "polls only while a scan
  is active; when idle only the summary is read, once a minute."
- `30d7fbbf4cc` — overview polling stops when tasks finish and resumes when one starts.
- `d6382f10e74` refactor(web): poll batch indexing status with a query (#47132).

**Test case.** `web/features/new-rag/tidy/__tests__/page.spec.tsx` › "asks for nothing but the
summary while no scan runs and polls again once one does";
`web/features/new-rag/overview/__tests__/page-indexing.browser.spec.tsx` › "stops refreshing
overview sections after the task request fails".

### DIFY-WEB-06 — Cache effects of a write live in the operation's policy

**Rule.** What must be refreshed after a mutation is declared once, by the operation, in
`web/service/console/policies/<domain>.ts`: await the primary source (the list or detail the
entity is read from) or write the response into it after `cancelQueries`; leave the rest of the
domain to the background fallback; declare other domains with `alsoInvalidate`. Invalidate with
`invalidateQueryKeys`, never `client.invalidateQueries` directly, and never `refetch()` by hand
after a write. Call sites pass callbacks to `mutationOptions({...})`; they MUST NOT spread the
options and override a callback, or repeat the invalidation. An optimistic update cancels the
matching reads first and rolls back only the field its own failure owns.

**Why.** Call-site invalidation is forgotten on one screen and duplicated on another; a callback
passed the wrong way silently replaces the policy, so the write succeeds and the screen keeps the
old row; an invalidation joins a read that started before the write and keeps the pre-write
response.

**Evidence.**

- `web/service/console/README.md` › Policy ownership, Cache updates after writes.
- `eab9a8b4515` feat(builder): introduce Dify App Builder (#47022) — the model picker kept
  stale choices when the worker rejected a model after the request succeeded. HTTP and stream
  errors now share the same model availability check and query keys.
- `6b6bb591dbc` refactor(web): move shared mutation invalidation into cache policies (#47144);
  `1843f6dfa8e` refactor(web): split console cache policies by domain and centralize read
  freshness (#47145).
- `17cb5171621` fix(web): keep mutation cache policies when call sites pass callbacks (#47143).
- `a8aa445900c` fix(web): restart pre-write reads when policies invalidate (#47148).
- `82878829527` refactor(web): invalidate queries after writes instead of refetching (#47124).
- `65f87a36120` fix(web): harden webAppQuery mutation policies, invalidation, and scoped keys
  (#47503).
- `482cdf5f65d`, `9eb9cefc48b`, `271dbaf8195` — "leave … refreshes to the invalidation fallback".

**Test case.** `web/features/dify-builder/session/__tests__/use-session-controller.spec.tsx` ›
"refreshes workspace models only for streamed admission failures: $code".
`web/service/console/__tests__/mutation-coverage.spec.ts` (fails for a write no
policy, declaration or opt-out covers);
`web/service/console/__tests__/first-load-invalidation.spec.ts`; lint rules
`dify/no-mutation-policy-bypass` and `dify/prefer-invalidate-query-keys`
(`packages/tooling/lint.config.ts`, both `error`).

### DIFY-WEB-07 — Each failure is shown once, by the surface that owns it

**Rule.** A failed request is reported exactly once. By default the query cache shows the toast;
when a surface presents the failure itself (inline, in a dialog, as an error state) its query or
mutation sets `meta: { errorToast: false }` and MUST then actually present it — an opted-out
request with no other presentation is a silent failure. The text is resolved by the error's
`code` (`describeRequestError` / `useRequestErrorMessage`), keeping the server's actionable
reason; the caller's fallback replaces it only for unknown codes. No second toast in
`catch`/`onError`, no "silent" request option, and no toast for a result that is already visible
where the user acted. A cancelled request is not a failure. A `queryFn` MUST NOT report errors
or set state: it also sees cancellations, which never become the query's error. Report from the
query cache, or from the query's `error`.

**Why.** The same failure appears as two toasts, or as a toast behind a dialog that also shows
it, or — for queries that opted out — as an empty panel with no explanation; generic fallback
text replaces the server's reason (quota, name conflict, model not ready).

**Evidence.**

- `web/docs/toasts.md`, including the shared inline error area above App Builder controls
  in `web/features/dify-builder/panel/footer.tsx` and `web/features/dify-builder/composer/index.tsx`.
- `c3221f578a4` fix(web): keep error feedback at business boundaries (#45151).
- `a5d95213de6` refactor(web): report request errors from the query cache instead of the fetch
  layer (#47220); `38dc09c73d8` refactor(web): remove the silent request option (#47228);
  `61528c0797d` refactor(web): report request errors through one entry point (#47349).
- `2695025ecff` fix(web): give opted-out queries that showed nothing an error state (#47246);
  `830c01f3211` fix(web): show each request failure once where its owner presents it (#47252);
  `36953d44311` fix(web): report failed marketplace lookups instead of failing silently (#47245);
  `df053963e41` fix(web): report failed editor draft loads and saves (#47247).
- `d4b93ecb3db` fix(web): show the server's message in workflow and app error handlers (#47242);
  `188802b10dc` fix(web): show why a chat answer failed and keep its conversation (#47592).

**Test case.** `web/features/dify-builder/model/__tests__/selector.browser.spec.tsx` › "keeps the
model error and recovery actions above plan approval".
`web/features/new-rag/tidy/__tests__/page.spec.tsx` › "leaves a failure of a
cancelled confirmation in the dialog, not on the page";
`web/features/new-rag/settings/__tests__/save-error.spec.ts`;
`web/features/agent-v2/agent-editor/__tests__/use-agent-configure-build-draft.spec.tsx` › "stays
silent when resetting the build draft cancels its running refresh". Gap: no lint rule reports
`meta: { errorToast: false }` on a query whose component renders no error state.

### DIFY-WEB-08 — Search, filter and page on the server, and keep the list on screen meanwhile

**Rule.** A search box or filter over a paginated collection MUST send the term and filter to the
API (debounced, with clearing applied immediately) and page the matches on demand. Filtering the
loaded pages in the browser, or auto-fetching page after page to find matches, is not allowed.
While the next page or filter result loads, the previous rows stay mounted (placeholder data
scoped to the same resource) so the input keeps focus and the list does not flash a skeleton.

**Why.** Client-side search only looks at the pages already loaded: an item on page 21 cannot be
found. Replacing the list with a skeleton on every keystroke unmounts the search field the user
is typing in.

**Evidence.**

- `e8b9a3c7fae` fix(web): search all New RAG documents and restore scrolling (#44818) — the
  client-side filter atom was removed; the list query takes `{ search, filter }`.
- `aa15427c703` fix: paginate workspace members and search access permission candidates (#47461).
- `a0adc7fafc8` fix(web): keep Chatflow log search focused while typing (#46805);
  `f22f3b4e985` perf(web): keep previous list data across pagination and filter transitions
  (#47594).

**Test case.** `web/features/new-rag/documents/__tests__/page.spec.tsx` › "finds a document beyond
twenty unfiltered pages and clears an exhausted search";
`web/app/components/app/log/__tests__/index.spec.tsx` › "keeps a typed Chatflow search focused and
requests the first page once the keyword settles", "does not retain previous app logs when
switching to another appId".

### DIFY-WEB-09 — View state lives in the URL

**Rule.** The tab, filter, page and cursor a list shows are URL state (`nuqs`, with a literal
parser over the registry of allowed values), so a link reproduces the view and an unknown value
falls back to the default; several links to the same view share one parser definition. Where the
API pages forward only, "Back" is the trail of cursors already passed, kept in memory; a view
opened from a link has no trail and its Back leads to the first page. Changing tab or filter
resets cursor and page. "Next" is disabled while placeholder data of the previous page is shown.

**Why.** Without it a reload or shared link loses the view; Back from a later page jumps to the
start, and a double click on Next during a transition skips a page.

**Evidence.**

- `56b627899eb` — "Back returns to the previous page of handled findings and scans."
- `6a2da8a7d53` refactor(web): share nuqs contracts for navigation links (#46937).
- `web/docs/test.md` › Dify Test Setup (use `web/test/nuqs-testing.tsx` and assert URL updates).

**Test case.** `web/features/new-rag/tidy/__tests__/page.spec.tsx` › "goes back one page of
handled findings at a time", "goes back to the first page from a linked page, whose earlier pages
it cannot know".

### DIFY-WEB-10 — A count and the list beside it describe the same set

**Rule.** When a tab, badge or filter shows a count, every item it counts MUST be reachable in
the list under that tab or filter. Presentation may link related items but MUST NOT fold one item
into another so that it disappears from its own section. Every value the API can filter by is
offered, so no item is unreachable.

**Why.** The user sees "1" and an empty list, or an item in a state the UI has no filter for can
never be found again.

**Evidence.**

- `01567efb734` fix(tidy): keep the overlap card when a pair also has conflicts — folding one item
  into another "made it vanish from the list while the kind filter still counted it".
- `aa15427c703` — the members page keeps the workspace total while paging.
- `96f7e3fee55` feat(web): add End User Auth flows — the test connection picker counted missing
  connections, but the workflow checklist omitted the nodes where members could configure them.

**Test case.** `web/features/new-rag/tidy/__tests__/kinds.spec.ts` › "offers every status the API
can filter by, outdated decisions included";
`web/app/components/header/account-setting/members-page/__tests__/index.spec.tsx` › "loads the
next page while keeping the workspace total".

### DIFY-WEB-11 — Finish the save before the editor closes or re-reads

**Rule.** A dialog or inline editor closes only after its mutation succeeded and the cache it
reopens from holds the saved value (the policy writes the response into the list, or awaits its
refresh). It MUST NOT close optimistically and refetch afterwards. While a save is in flight the
form cannot start a second, conflicting save, and a background refetch does not block or reset
the user's edits.

**Why.** Reopening inside the refetch window shows the old value and a second save overwrites the
first; two overlapping saves leave whichever answered last.

**Evidence.**

- `fbf95d3a044` fix(web): close golden question edits after the save succeeds (#46934).
- `53a22aa41be` feat: collaboration (#30781) sent the complete edit history on every change.
  Continuous prompt edits could delay autosave indefinitely and leave the editor accepting
  input while a reconnect restored an older draft (#45992).
- Review of #48581 found that a rejected incremental edit blocked later edits on other clients.
  A pending prompt could also miss the page-close save or restore a message that a peer deleted.
- `c63c55737d5` fix(web): prevent conflicting endpoint sessions during saves (#47393);
  `63069f5f47e` fix(web): protect model configuration while saving (#46867);
  `b9081dc682e` fix(web): allow saving model configuration during background refresh (#46873).
- `web/service/console/README.md` › Policy ownership ("Editors and flows copy these values into
  local state right after a save …, so a late refetch would let them act on the old row").

**Test case.** `web/features/new-rag/quality/__tests__/golden-question-edit.browser.spec.tsx` ›
"closes after saving and reopens with the saved value while the list refreshes";
`web/app/components/header/account-setting/model-provider-page/provider-added-card/__tests__/model-load-balancing-modal.spec.tsx`
› "blocks dismissal and duplicate submissions while saving and allows retry after failure".

### DIFY-WEB-12 — Do not put a client timer on work whose length the server decides

**Rule.** The browser MUST NOT abort an upload, stream or other long request on a fixed client
timeout. Cancellation is the user's (an explicit cancel through `AbortController`) or the
server's (an error response); progress is shown instead. A long export or generation offers
cancel rather than a timeout.

**Why.** A fixed timeout aborts large files and slow connections that would have completed, with
an error that blames the content.

**Evidence.**

- `bf38ee59228` fix(web): stop aborting new RAG document uploads after 30s (#44965).
- `a6ea1b0f9bd` fix(web): allow canceling workflow DSL exports (#46901).

**Test case.** Gap: Given an upload whose request stays pending longer than the removed timeout
(fake timers, `hold()` on the fake API), When time advances, Then the request is not aborted and
the row still shows progress.

### DIFY-WEB-13 — Do not depend on browser APIs that exist only in secure contexts

**Rule.** Code that runs in the console or web app MUST work when the page is served over plain
HTTP. Client ids, idempotency keys and row ids come from the `uuid` package, not
`crypto.randomUUID`; `Date.now()`/`Math.random()` fallbacks are not unique enough for an
idempotency key. Any other secure-context-only API needs a feature check with a working
alternative.

**Why.** Self-hosted deployments reached over plain HTTP could not start an action at all: the
call threw before any request was sent.

**Evidence.**

- `1848a09d8e3` fix(web): generate client IDs without crypto.randomUUID over plain HTTP (#46720)
  — four call sites switched to `uuid`, and the lint restriction was added.

**Test case.** `no-restricted-properties` with `insecureContextRestrictedProperties`
(`packages/tooling/lint.config.ts`: "crypto.randomUUID is unavailable over plain HTTP").
