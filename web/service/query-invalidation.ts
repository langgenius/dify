import type {
  InvalidateOptions,
  InvalidateQueryFilters,
  Query,
  QueryClient,
  QueryKey,
} from '@tanstack/react-query'

type InvalidateQueryKeysOptions = Pick<
  InvalidateQueryFilters,
  'exact' | 'predicate' | 'refetchType'
> &
  InvalidateOptions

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
  const predicate = options?.predicate
  const refetchType = options?.refetchType
  const cancelRefetch = options?.cancelRefetch
  const throwOnError = options?.throwOnError
  const invalidateOptions: InvalidateOptions | undefined =
    cancelRefetch !== undefined || throwOnError !== undefined
      ? {
          ...(cancelRefetch !== undefined && { cancelRefetch }),
          ...(throwOnError !== undefined && { throwOnError }),
        }
      : undefined

  return Promise.all(
    queryKeys.map((queryKey) => {
      const filters: InvalidateQueryFilters = {
        queryKey,
        ...(exact !== undefined && { exact }),
        ...(predicate !== undefined && { predicate }),
        ...(refetchType !== undefined && { refetchType }),
      }
      return invalidateOptions
        ? client.invalidateQueries(filters, invalidateOptions)
        : client.invalidateQueries(filters)
    }),
  )
}

/**
 * Marks the queries stale and refetches the active ones with a request that starts
 * after the write. `invalidateQueries` alone joins a first load already in flight
 * (TanStack Query only restarts a fetch for a query that has data) and leaves an
 * unobserved query's read running, so a pre-write response would land and clear
 * the stale flag. Those fetches are cancelled first unless `refetchType` is `'none'`
 * or `cancelRefetch` is `false`. Observed queries with data are restarted by
 * `invalidateQueries` itself, so nothing on screen reverts to earlier data.
 * Without such a fetch the invalidation starts right away, as before.
 */
export function invalidateQueryKeys(
  client: QueryClient,
  queryKeys: QueryKey[],
  options?: InvalidateQueryKeysOptions,
) {
  const exact = options?.exact
  const predicate = options?.predicate
  const refetchType = options?.refetchType
  const cancelRefetch = options?.cancelRefetch

  if (refetchType === 'none' || cancelRefetch === false)
    return invalidateEach(client, queryKeys, options)

  const shouldCancelQuery = (query: Query) => {
    if (refetchType === 'inactive' && query.isActive()) return false
    return isUnrestartedFetch(query) && (!predicate || predicate(query))
  }
  const cache = client.getQueryCache()
  const hasUnrestartedFetch = queryKeys.some(
    (queryKey) =>
      cache.findAll({
        queryKey,
        ...(exact !== undefined && { exact }),
        predicate: shouldCancelQuery,
      }).length > 0,
  )
  if (!hasUnrestartedFetch) return invalidateEach(client, queryKeys, options)
  // Observed first loads are cancelled silently and refetched in the same tick, so a caller
  // awaiting one gets the new read's result. The others are not refetched: awaiting them rejects.
  for (const queryKey of queryKeys) {
    const filters = { queryKey, ...(exact !== undefined && { exact }) }
    void client.cancelQueries(
      { ...filters, predicate: (query) => query.isActive() && shouldCancelQuery(query) },
      { silent: true },
    )
    void client.cancelQueries({
      ...filters,
      predicate: (query) => !query.isActive() && shouldCancelQuery(query),
    })
  }
  return invalidateEach(client, queryKeys, options)
}
