import type {
  AnyUseInfiniteQueryOptions,
  AnyUseQueryOptions,
  QueryClient,
  QueryKey,
  QueryMeta,
  StaleTime,
} from '@tanstack/react-query'
import { noop, skipToken } from '@tanstack/react-query'
import { getHttpErrorStatus } from './http-error'

/** What `queryOptions()` and `infiniteOptions()` return, whatever they respond with. */
export type PrefetchQuery =
  | (AnyUseQueryOptions & {
      queryKey: QueryKey
      initialPageParam?: never
      getNextPageParam?: never
    })
  | (AnyUseInfiniteQueryOptions & { queryKey: QueryKey })

export type PrefetchPolicy = { meta?: QueryMeta; staleTime?: StaleTime }

/** A signed-out, forbidden or missing answer stays the same, and retrying only delays its error page. */
export const retryUnlessRefused = (failureCount: number, error: unknown) => {
  const status = getHttpErrorStatus(error)
  return status !== 401 && status !== 403 && status !== 404 && failureCount < 3
}

/**
 * Requests a query before a component reads it, and settles without throwing. The component reads
 * the result, or the error, from the cache.
 */
export async function prefetchQuery(
  queryClient: QueryClient,
  query: PrefetchQuery,
  policy?: PrefetchPolicy,
): Promise<void> {
  if (query.queryFn === skipToken) return

  // Whoever asks next joins this request, so it retries like theirs would. The default is no retry.
  const retry = query.retry ?? retryUnlessRefused
  const request = query.getNextPageParam
    ? queryClient.infiniteQuery({ ...query, retry, ...policy })
    : queryClient.query({ ...query, retry, ...policy })
  await request.catch(noop)
}
