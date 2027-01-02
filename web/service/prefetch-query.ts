import type {
  AnyUseInfiniteQueryOptions,
  AnyUseQueryOptions,
  QueryClient,
  QueryKey,
} from '@tanstack/react-query'
import { noop, skipToken } from '@tanstack/react-query'
import { getHttpErrorStatus } from './http-error'

/**
 * What `queryOptions()` and `infiniteOptions()` return, whatever they respond with. `enabled` has no
 * effect on a prefetch: leave the query out, or give it `skipToken`.
 */
export type PrefetchQuery =
  | (AnyUseQueryOptions & {
      queryKey: QueryKey
      initialPageParam?: never
      getNextPageParam?: never
    })
  | (AnyUseInfiniteQueryOptions & { queryKey: QueryKey })

/** A signed-out, forbidden or missing answer stays the same, and retrying only delays its error page. */
export const retryUnlessRefused = (failureCount: number, error: unknown) => {
  const status = getHttpErrorStatus(error)
  return status !== 401 && status !== 403 && status !== 404 && failureCount < 3
}

/**
 * Requests a query before a component reads it, and settles without throwing. The component reads
 * the result, or the error, from the cache. A failure stays silent unless a component already shows
 * the query, or starts to before it fails.
 */
export async function prefetchQuery(queryClient: QueryClient, query: PrefetchQuery): Promise<void> {
  if (query.queryFn === skipToken) return

  // Whoever asks next joins this request and its retries. The default is no retry.
  const retry = query.retry ?? retryUnlessRefused
  const cached = queryClient.getQueryCache().find({ queryKey: query.queryKey })
  const meta = cached?.getObserversCount()
    ? cached.meta
    : { ...query.meta, errorToast: false as const }
  const request = query.getNextPageParam
    ? queryClient.infiniteQuery({ ...query, retry, meta })
    : queryClient.query({ ...query, retry, meta })
  await request.catch(noop)
}
