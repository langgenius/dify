# Component Data And Queries

Read this document when a component consumes generated contracts, nullable API values, TanStack Query atoms, SSR boundaries, authentication, or workspace state. For client selection, Query hook rules, type inference, mutation policy composition, invalidation, runtime defaults, and SSE streaming, follow the [`frontend-data-fetching`][frontend-data-fetching] skill.

## Generated Contracts

- Treat generated contracts as authoritative at API, query, mutation, cache, and service boundaries. They are rendered from the backend schemas and are not files in the repository; see `packages/contracts/README.md`.
- Backend Pydantic and OpenAPI schemas own API shape. Follow the generated `{ params, query?, body? }` input shape; when it is wrong, fix the backend schema; the contracts follow it.
- Do not hand-write DTO mirrors, widen generated fields or enums, edit generated output, or add a parallel frontend status layer unless it models product state absent from the API.
- Check deprecated markers, schema shape, and the actual consumer before assuming that a generated operation is ready to use.
- When a ready generated operation exists for the changed call, migrate deprecated operations and remove the replaced layer instead of adding compatibility wrappers.
- Normalize only at real boundaries such as user input, search, URL params, filenames, DOM IDs, or a required legacy adapter.
- Preserve `null`, `undefined`, and intentional empty strings until the final boundary. Do not use `value || undefined` when an empty string means clearing a field.
- Build required values in the branch that proves them. Do not use truthiness filters, non-null assertions, or placeholders to conceal missing required input or discard valid `0`, `false`, or empty-string values.

## Queries

- Follow [`frontend-data-fetching`][frontend-data-fetching] for direct `queryOptions()` / `infiniteOptions()` usage, `skipToken` branching, and call-site type inference.
- If query input comes from atom state, keep it in `atomWithQuery`; do not unwrap the atom in a component solely to call `useQuery`.
- Return generated `queryOptions()`, `infiniteOptions()`, or `mutationOptions()` directly from TanStack Query atoms. Pass supported options into the generated call instead of spreading into a parallel object.
- For the same logical request, preserve key, input, operation, and result contracts. Reuse exact options only when
  transport, context, and cache policy are shared; imperative and observer freshness may differ. Do not extract a helper
  merely to reuse input construction.
- Use entity-scoped `keepPreviousDataForKey` (never bare `keepPreviousData` across entity switches), guard pagination/action triggers against `isPlaceholderData`, and wrap filter/page updates in `startTransition`.

## Mutations And Cache

- Shared mutation policies in `consoleQuery` and `webAppQuery` are composed via `createPolicyQueryUtils`: pass caller callbacks into `mutationOptions({ onSuccess })` instead of spreading and overriding callbacks. Follow [`frontend-data-fetching`][frontend-data-fetching] and [Console service][console-readme] for policy ownership and invalidation rules.
- A mutation callback is not a reason to show a toast. Show one only for a result the user cannot see where they acted; a control that displays its new value, or a dialog that closes onto the updated list, is already the feedback. Do not report a failure that another layer already reports.
- Prefer `mutate(...)`. Use `mutateAsync(...)` only when Promise composition is required, and catch awaited failures.
- Preserve intentional empty values and current list/detail ownership when updating data. Do not add optimistic updates without a verified owner contract.

## Prefetch And Hidden Surfaces

- Prefetch expensive secondary content from the trigger or menu-open event when it benefits the visible path. Do not mount hidden subscribers solely to warm the cache.
- Use `usePrefetchOnIntent` for sustained hover/focus route prefetching; never prefetch GET endpoints with server-side side effects.
- Use `query` or `infiniteQuery` for imperative access. `staleTime` defines cache acceptance (`0` treats data as stale; a finite value accepts that freshness window; `Infinity` accepts data until invalidation; `'static'` accepts available data even after invalidation). `select` projects the return value without replacing cached query-function data, imperative queries default to no retries when `retry` is not configured, and observer-only `enabled` does not prevent an imperative call.
- `await` blocks, `return` transfers the Promise, and `void` discards its value without handling rejection. Handle
  rejection before discarding a potentially rejecting Promise; use `.catch(noop)` only for intentional silence or
  feedback owned elsewhere. Hard server gates await the query and preserve rejection.

## SSR, Authentication, And Workspace

- Static configuration owns path-invariant routing. Request-dependent authentication, setup, role, and tenant decisions belong to SSR or runtime decision boundaries.
- Distinguish soft SSR cache warming from authoritative decisions. Prefetched or placeholder data must not grant access or represent successful availability.
- Enforce authentication and authorization at each server action or API boundary; a client guard does not protect server execution. Keep request-specific mutable state scoped to its request, and partition shared sensitive caches by authoritative identity.
- Treat Server Components as query prefetch-and-dehydrate owners by default. Do not render or pass an imperative query
  result when a browser observer can revalidate the same data unless ownership and freshness explicitly prevent drift.
- Non-blocking RSC streaming requires pending-query dehydration without redacting Next.js server errors, a
  `HydrationBoundary` around the same-key client consumer, and Suspense when that content must be server-rendered.
- Never reuse tenant-scoped state after switching workspaces. Discard it at the switch boundary or isolate it by workspace identity.
- Trace the current switch flow before choosing cache handling: server switch plus full reload is a tenant boundary, not ordinary CRUD invalidation. Include workspace identity in varying query keys when no full-reload boundary applies, and trace the backend contract before interchanging `workspace_id` and `tenant_id`.
- Do not make product or authorization decisions from bootstrap defaults. Wait for authoritative data, or render an explicit loading or error state.
- Preserve an existing client fallback until server API-unavailable behavior has an explicit owner.
- Keep loading and Suspense behavior inside the feature that owns the request. Do not add fake global data merely to bypass that boundary.

[console-readme]: ../../../../web/service/console/README.md
[frontend-data-fetching]: ../../frontend-data-fetching/SKILL.md
