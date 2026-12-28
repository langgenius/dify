# System Features

This feature owns the deployment-wide capability query contract and application bootstrap boundary. It is neither a
cross-request server cache nor a general configuration registry.

- The generated System Features operation owns the shared query identity and response contract.
- `client.ts` owns the browser observer policy. `Infinity` keeps the snapshot fresh without automatic revalidation, while
  still allowing explicit invalidation or refetching.
- `bootstrap-boundary.tsx` blocks application rendering until the cache has capability data, and owns the loading, error,
  and retry UI.
- The root route's loader in `web/app/routes/startup-loaders.ts` requests the capability data next to the page code, so the
  boundary usually finds it in the cache and shows no loading state.
- `state.ts` exposes narrow derived client atoms backed by the same TanStack Query data.

Consumers must not issue a second capability request or copy deployment-edition state.
