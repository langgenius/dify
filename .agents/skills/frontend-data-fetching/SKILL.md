---
name: frontend-data-fetching
description: Use when writing, migrating, or reviewing frontend API calls, TanStack Query hooks (useQuery, useSuspenseQuery, useInfiniteQuery, useMutation), queryOptions/infiniteOptions, consoleQuery/consoleClient, webAppQuery/webAppClient, marketplaceQuery, cache policies, query invalidation, prefetching/hydration, or SSE streaming under web/. Do not use for backend api/ work, pure UI or component-ownership decisions without data/cache boundaries, Vitest/RTL test strategy alone (use frontend-testing), or E2E Cucumber/Playwright tests.
---

# Frontend Data Fetching

Single entry point for Web data fetching, mutations, cache policies, invalidation, runtime defaults, and error toasts. Read [Console service][console-readme], [Toast policy][toasts], [Repository tooling][tooling], and [Component data][component-data] for domain-specific rules without duplicating them here.

## Client And Transport Selection

| Surface | Query & Key Factory | Imperative / Stream Client | Notes |
| --- | --- | --- | --- |
| Console (`web/service/console`) | `consoleQuery` | `consoleClient` | Shares policies in `web/service/console/policies/` and background domain invalidation |
| WebApp (`web/service/webapp`) | `webAppQuery` | `webAppClient` | Pass `context` (`address` / `authSession`) so [WebApp query][webapp-query] scopes keys automatically |
| Marketplace (`web/service/marketplace`) | `marketplaceQuery` | `marketplaceClient` | Uses `createTanstackQueryUtils`; observe `dify/marketplace-boundary` |
| SSE streams (`web/service/event-stream`) | — | `streamEvents` / `streamGeneratorEvents` | Wrap a generated client call; pass `isPublicAPI: true` for public WebApp streams |

- **Never** add handwritten REST helpers (`fetch`, `XMLHttpRequest`), HTTP client value imports (Axios, Ky, Undici), handwritten DTO mirrors, or direct edits to generated contracts (`@dify/contracts/*`). Fix backend schemas and regenerate contracts instead.
- For WebApp queries, let `withWebAppQueryScope` append `context.address` and `context.authSession`; do not hand-build scoped key arrays.

```tsx
// ✅ Scoped WebApp query via context (key prefix preserved for invalidation)
const profile = useQuery(
  webAppQuery.account.profile.get.queryOptions({
    context: { authSession },
    meta: { errorToast: false },
  }),
)

// ❌ Hand-concatenating queryKey arrays
const profile = useQuery(
  webAppQuery.account.profile.get.queryOptions({
    queryKey: [...webAppQuery.account.profile.get.queryKey(), authSession],
    context: { authSession },
  }),
)
```

```ts
// ✅ SSE streaming through event-stream + generated client
streamEvents(
  (options) =>
    consoleClient.workspaces.current.skills.bySkillId.assist.messages.post(
      { params: { skill_id: skillId }, body },
      options,
    ),
  { onData, onError, onCompleted, getAbortController },
)
```

## Queries, `skipToken`, And Prefetch

- **Options factories over pass-through hooks:** Pass `consoleQuery.*.queryOptions(...)` or `infiniteOptions(...)` directly to `useQuery`, `useSuspenseQuery`, `useInfiniteQuery`, `useSuspenseInfiniteQuery`, or `atomWithQuery`. Extract an options helper only when composing query policy (pagination cursors, shared `select`, freshness, or retry); do not add thin `useGet*` forwarding hooks.
- **Conditional queries:** Branch the entire `input` with `skipToken` when required arguments are absent. Add `enabled` only for an independent condition, never by coercing missing IDs to `''` or placing `skipToken` inside a partial payload. Skipped options carry a dedicated key and stay disabled even if defaults set `enabled: true`; never pass `skipToken` options to `queryClient.query()`.
- **Entity-scoped placeholder data:** Use [`keepPreviousDataForKey`][query-placeholder] instead of bare `keepPreviousData` when a paginated or filtered query can switch entities (`appId`, `datasetId`), guard pagination/action triggers against `isPlaceholderData`, and wrap filter or page updates in `startTransition`.
- **Intent prefetching:** Use [`usePrefetchOnIntent`][prefetch-on-intent] for sustained hover/focus route prefetching (150ms default debounce, silent `errorToast: false` when unobserved). **Never prefetch GET endpoints with server-side side effects** (e.g., read receipts such as `mark_console_read`).
- **Page queries:** List what a page shows first in [`PAGE_QUERIES`][page-queries], as query options built from the page's own factories and URL parsers. Queries that depend on a system feature go in `FEATURE_QUERIES`. The route's `pageDataLoader` and the navigation's intent prefetch both read that list. Pass `{ wait: true }` only for a page that reads its main content with Suspense.
- **RSC / Layout prefetch & hydration:** Routes and layouts own prefetching via `getQueryClient()` ([QueryClient factory][query-client]), `queryClient.query(...)`, and `<HydrationBoundary state={dehydrate(queryClient)}>` around matching-key client consumers. See [Component data][component-data] for SSR auth gates, Jotai `atomWithQuery`, and workspace-switch isolation.

```ts
// ✅ Branch whole input with skipToken; add enabled only for independent flags
const precheckQuery = useQuery(
  consoleQuery.enterprise.appDeploy.deploymentService.precheckWorkflowDeployment.queryOptions({
    input: appId ? { params: { app_id: appId, workflow_id: workflowId } } : skipToken,
    retry: false,
  }),
)

// ❌ Placeholder empty string + enabled, or thin pass-through wrapper hook
const useAppDetail = (appId?: string) =>
  useQuery(
    consoleQuery.apps.byAppId.get.queryOptions({
      input: { params: { app_id: appId ?? '' } },
      enabled: Boolean(appId),
    }),
  )
```

## Type Inference First

Enforced by `dify/no-query-data-type-parameters`:

- **Never** pass explicit generic type parameters (`<T>`) to `useQuery`, `useSuspenseQuery`, `useInfiniteQuery`, `useSuspenseInfiniteQuery`, `useMutation`, `queryClient.getQueryData`, or `queryClient.setQueryData` (including aliases, `ReactQuery.*`, and `context.client.*`). Pass `DataTag`-typed keys/options from `consoleQuery`, `webAppQuery`, `marketplaceQuery`, or `queryOptions()`.
- **Multi-query prefix boundary:** `setQueriesData` and `getQueriesData` are excluded because partial prefix keys (`consoleQuery.datasets.get.key({ type: 'query' })`) have no single `DataTag`. Type their updater parameter (`(list: DatasetListResponse | undefined) => ...`) or pass `<T>` to `setQueriesData<T>`. Only suppress `dify/no-query-data-type-parameters` inline with a concrete reason when a `getQueryData`/`setQueryData` key is genuinely untagged.

```ts
// Multi-query prefix write (excluded from dify/no-query-data-type-parameters)
queryClient.setQueriesData<DatasetListResponse>(
  { queryKey: consoleQuery.datasets.get.key({ type: 'query' }) },
  (list) => list,
)
```

## Mutation Policies And Invalidation

### Callback Composition

Both `consoleQuery` and `webAppQuery` wrap `createPolicyQueryUtils` ([Mutation policies][mutation-policies]), so policy `onMutate`, `onSuccess`, `onError`, and `onSettled` callbacks run alongside caller callbacks passed to `mutationOptions(...)`. Enforced by `dify/no-mutation-policy-bypass`:

- Pass caller callbacks to `mutationOptions({ onSuccess })`, never by spreading `...mutationOptions()` into `useMutation` and overwriting callbacks, and never call `options.onSuccess?.(...)` manually.
- Keep cache updates out of `mutate(vars, { onSuccess })`, which skips if the component unmounts.

### Safe Policy Invalidation And Optimistic Writes

Enforced by `dify/prefer-invalidate-query-keys` across `web/` (excluding tests, mocks, stories, `web/service/query-invalidation.ts`, and `web/service/console/mutation-invalidation.ts`):

- **Never** call `client.invalidateQueries(...)` directly (or via destructured alias); use [`invalidateQueryKeys`][query-invalidation], which cancels in-flight first loads and unobserved fetches first so pre-write responses cannot overwrite writes.
- Pass supported options (`exact`, `predicate`, `refetchType`, `cancelRefetch`, `throwOnError`) to `invalidateQueryKeys` (`refetchType: 'none'` and `cancelRefetch: false` preserve in-flight fetches without cancelling them); rare unsupported filter options require `// oxlint-disable-next-line dify/prefer-invalidate-query-keys -- <reason>`.
- **Optimistic writes:** Before direct cache writes (`setQueryData`, `setQueriesData`), `await client.cancelQueries(...)` on matching keys, guard against stale/concurrent mutations (e.g., `client.isMutating({ mutationKey }) === 1` or [optimistic sequence][optimistic-sequence] ledgers), **restore only the field(s) owned by the failed action** on rollback (never clobber unrelated status flags), and remove artificial UI debounce in front of optimistic controls.

### Where Invalidation Lives

1. **Procedure policy** (`web/service/console/policies/<domain>.ts` or [WebApp query][webapp-query]): Write a policy only when callers must `await` the primary source (e.g., reopening an edit form immediately), write the response directly into cache (e.g., revealing a one-time secret), or coordinate optimistic writes (see [Console service][console-readme]).
2. **Automatic domain fallback for `consoleQuery`** ([Mutation invalidation][mutation-invalidation] + [Invalidation policies][invalidation-policies]): Every successful console write refreshes active queries of its own domain in the background once sibling domain mutations settle, and removes/skips deleted `by<Id>.delete` entity queries.
   - Cross-domain impact -> declare `meta: { alsoInvalidate: ['...'] }`.
   - Changes no cached data or owner reconciles cache (e.g., autosave) -> set `meta: { invalidate: false }` (or a predicate `(variables) => boolean`).
   - Read sent as `POST` (preview, estimate, validate, test, download) -> list in `READ_ONLY_POSTS` (`meta: { invalidate: false, readOnly: true }`) so it neither refreshes nor delays sibling writes.
   - Query kept current by its own stream/owner -> set `meta: { invalidateAfterWrites: false }` on its `queryOptions` policy.
   - Covered by `web/service/console/__tests__/mutation-coverage.spec.ts`. (`webAppQuery` and `marketplaceQuery` do not use the console fallback and rely on explicit policies.)
3. **Call-site invalidation**: Only for user-driven refresh/retry buttons, error recovery not handled by a policy, or non-mutation events (SSE completion, async job updates).

## Runtime And Error Toast Contract

- **Freshness defaults ([QueryClient factory][query-client]):** Default `staleTime` is **5 minutes**. Put procedure-wide overrides (`staleTime: 0`, `gcTime: 0`, `staleTime: Infinity`, `refetchOnMount`) in [Freshness policies][freshness-policies] instead of repeating them at call sites; override at a call site only when that screen differs.
- **Microtask notification scheduler:** In non-test browser environments (`NODE_ENV !== 'test'`), `getQueryClient()` configures `notifyManager.setScheduler(queueMicrotask)` so form resets and immediate cache reads do not flash a frame of stale values; tests retain the default macrotask scheduler to avoid `act()` noise. Server requests get a fresh `QueryClient` and dehydrate `pending` queries with errors unredacted.
- **Query error recovery:** Route and subtree error boundaries ([ErrorBoundary][error-boundary], App Router `error.tsx`) wire `useQueryErrorResetBoundary()` + `<QueryErrorResetBoundary>` so Retry clears failed query state instead of remounting a cached error.
- **Global error toasts ([Error toasts][error-toasts], [Toast policy][toasts]):** `QueryCache` and `MutationCache` report request errors once; the transport layer shows no toasts.
  - Failed queries auto-toast only when `meta.errorMessage` is set or the error is explained by `requestErrors` / the server, deduplicated per query + message for **10 seconds**. Set `meta: { errorToast: false }` when the component renders its own error boundary or inline error.
  - Failed mutations auto-toast once; set `meta: { errorMessage }` for fallback text on uncataloged codes, or `meta: { errorToast: false }` when the form/flow presents the failure itself. Never add a duplicate toast in `onError` or `catch`.
  - Direct imperative calls (`consoleClient` / `webAppClient` outside Query) have no automatic toast: prefer `useMutation`, or report caught failures via `reportRequestError(error, fallback)`.

[component-data]: ../how-to-write-component/references/data.md
[console-readme]: ../../../web/service/console/README.md
[error-boundary]: ../../../web/app/components/base/error-boundary/index.tsx
[error-toasts]: ../../../web/app/query-error-toast.ts
[freshness-policies]: ../../../web/service/console/policies/freshness.ts
[invalidation-policies]: ../../../web/service/console/policies/invalidation.ts
[mutation-invalidation]: ../../../web/service/console/mutation-invalidation.ts
[mutation-policies]: ../../../web/service/mutation-policies.ts
[optimistic-sequence]: ../../../web/service/optimistic-sequence.ts
[page-queries]: ../../../web/app/components/main-nav/route-prefetch.ts
[prefetch-on-intent]: ../../../web/hooks/use-prefetch-on-intent.ts
[query-client]: ../../../web/app/get-query-client.ts
[query-invalidation]: ../../../web/service/query-invalidation.ts
[query-placeholder]: ../../../web/service/query-placeholder.ts
[toasts]: ../../../web/docs/toasts.md
[tooling]: ../../../packages/tooling/README.md
[webapp-query]: ../../../web/service/webapp/webapp-query.ts
