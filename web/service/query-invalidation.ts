import type { InvalidateQueryFilters, Query, QueryClient, QueryKey } from '@tanstack/react-query'

type InvalidateQueryKeysOptions = Pick<InvalidateQueryFilters, 'exact'>

// Fetches `invalidateQueries` would not restart: a first load (it joins that
// request) or an unobserved query (it is only marked stale, and the read in
// flight still lands).
const isUnrestartedFetch = (query: Query) =>
  query.state.fetchStatus === 'fetching' && (query.state.data === undefined || !query.isActive())

function invalidateEach(
  client: QueryClient,
  queryKeys: QueryKey[],
  options?: InvalidateQueryKeysOptions,
) {
  const exact = options?.exact
  return Promise.all(
    queryKeys.map((queryKey) =>
      client.invalidateQueries({
        queryKey,
        ...(exact !== undefined && { exact }),
      }),
    ),
  )
}

/**
 * Marks the queries stale and refetches the active ones with a request that starts
 * after the write. `invalidateQueries` alone joins a first load already in flight
 * (TanStack Query only restarts a fetch for a query that has data) and leaves an
 * unobserved query's read running, so a pre-write response would land and clear
 * the stale flag. Those fetches are cancelled first. Observed queries with data
 * are restarted by `invalidateQueries` itself, so nothing on screen reverts to
 * earlier data. Without such a fetch the invalidation starts right away, as before.
 */
export function invalidateQueryKeys(
  client: QueryClient,
  queryKeys: QueryKey[],
  options?: InvalidateQueryKeysOptions,
) {
  const exact = options?.exact
  const cache = client.getQueryCache()
  const hasUnrestartedFetch = queryKeys.some(
    (queryKey) =>
      cache.findAll({
        queryKey,
        ...(exact !== undefined && { exact }),
        predicate: isUnrestartedFetch,
      }).length > 0,
  )
  if (!hasUnrestartedFetch) return invalidateEach(client, queryKeys, options)
  return Promise.all(
    queryKeys.map((queryKey) =>
      client.cancelQueries({
        queryKey,
        ...(exact !== undefined && { exact }),
        predicate: isUnrestartedFetch,
      }),
    ),
  ).then(() => invalidateEach(client, queryKeys, options))
}
