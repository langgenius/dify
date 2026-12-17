# Web data and state

Scope: server state and view state in `web/` — how the application calls the API, caches and
refreshes what it read, reports failures, and keeps local state consistent with the server.

See [web package contracts](../../web/AGENTS.md#package-contracts),
[query and cache policies](../../web/service/console/README.md),
[error reporting](../../web/docs/toasts.md#errors) and
[web test setup](../../web/docs/test.md#dify-test-setup).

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

**Test case.** `web/features/new-rag/tidy/__tests__/review.spec.ts` › "sends a merge as one
request so it applies to every finding or none", "starts another request once one is full".

### DIFY-WEB-03 — Never offer a whole-group action computed from part of a paginated list

**Rule.** A group, a total, or any action on "all of them" MUST be built from every member. Load
all pages needed before grouping (up to a stated cap), then page the result in the browser. When
the cap is reached, the list says it is incomplete and whole-group actions are withheld;
per-item actions remain.

**Why.** Groups built from one API page look smaller than they are: "keep this one, disable the
rest" leaves the members on the next page untouched while the user believes the group is settled.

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

**Test case.** `web/service/console/__tests__/mutation-coverage.spec.ts` (fails for a write no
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

**Test case.** `web/features/new-rag/tidy/__tests__/page.spec.tsx` › "leaves a failure of a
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

**Test case.** `no-restricted-properties` with `insecureContextRestrictedProperties`
(`packages/tooling/lint.config.ts`: "crypto.randomUUID is unavailable over plain HTTP").
