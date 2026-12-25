---
name: frontend-data-fetching
description: Use when writing, migrating, or reviewing frontend API calls, TanStack Query hooks (useQuery, useSuspenseQuery, useInfiniteQuery, useMutation), queryOptions/infiniteOptions, consoleQuery/consoleClient, webAppQuery/webAppClient, marketplaceQuery, cache policies, query invalidation, prefetching, or SSE streaming under web/. Do not use for backend api/ work, pure UI or component-ownership decisions without data/cache boundaries, Vitest/RTL test strategy alone (use frontend-testing), or E2E Cucumber/Playwright tests.
---

# Frontend Data Fetching

This skill holds the decisions the code cannot make for you. How each piece works is defined by the linked source and its comments, and lint reports misuse of the query helpers. Read the source before relying on a detail.

## Choose the Client

- Use the generated client of the API you call: `consoleQuery` / `consoleClient` for the Console, `webAppQuery` / `webAppClient` for published web apps, `marketplaceQuery` / `marketplaceClient` for the Marketplace. Use the query factory for anything a component reads, and the client for one-off calls and streams.
- Read event streams through [event-stream], wrapped around a generated client call.
- The backend schema owns the shape of a request and its response. When a type is wrong or missing, fix the schema and regenerate the contract. Do not write a request helper or a DTO by hand.
- Pass what scopes a WebApp query, such as its address or session, as `context`. The key follows from it.

## Read Data

- Pass generated options directly to the hook that reads them. Extract an options factory only when it owns a decision, such as pagination, a shared projection or freshness. A hook that only forwards a query adds a second owner.
- A query whose input is not known yet has no input: use `skipToken` for all of it. An empty string in place of a missing ID is a real request for the wrong thing. `enabled` is for a condition unrelated to the input.
- Keep the previous result on screen while a filter or page changes, but never the rows of another app or dataset. Actions must not run on rows that are about to be replaced.
- Freshness belongs to the procedure when it holds everywhere the data is read, and to the call site only when that screen differs.

## Request Early

- A page's first content should start loading with its code, not after its first render. Declare it once in [page queries], from the same options and URL parsers the page reads, so that opening the page and hovering its link make the same request.
- Navigation inside the app does not wait for data. On a full page load, hold the startup screen only for the main content. A section that keeps its own place loads on its own.
- Prefetch on intent when the user is likely to continue and the content is worth it. Never prefetch a GET that changes something on the server, such as marking items as read.

## Write Data

- A successful Console write already refreshes its own domain. Add to that only when a flow must wait for fresh data, the response should go straight into the cache, or the write changes another domain. WebApp and Marketplace writes have no such fallback.
- What every caller of a mutation needs belongs in its [policy][console-readme]. What one screen does afterwards belongs in the callbacks it passes to `mutationOptions()`. Callbacks passed to `mutate()` are lost when the component unmounts, so they never update the cache.
- A call site refreshes data itself only for a refresh or retry the user asked for, or for an event that is not a mutation, such as the end of a stream.
- An optimistic update must survive a read that is still in flight and a second write that overtakes the first. When it fails, restore only the fields it changed. Do not also debounce the control.

## Report Failures

- One failure is reported once. The query and mutation caches already report [some of them][error-toasts]; do not add a toast for those. A failed read that they do not report needs an error state.
- [Toasts] decides whether a toast is the right feedback at all.
- Retry after an error must request the data again, not render the cached error.

For contracts, nullable values, query atoms and workspace isolation, read [Component data].

[Component data]: ../how-to-write-component/references/data.md
[Toasts]: ../../../web/docs/toasts.md
[console-readme]: ../../../web/service/console/README.md
[error-toasts]: ../../../web/app/query-error-toast.ts
[event-stream]: ../../../web/service/event-stream.ts
[page queries]: ../../../web/app/components/main-nav/route-prefetch.ts
