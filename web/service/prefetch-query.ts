import type {
  AnyUseInfiniteQueryOptions,
  AnyUseQueryOptions,
  QueryClient,
  QueryKey,
  QueryMeta,
  StaleTime,
} from '@tanstack/react-query'
import { noop, skipToken } from '@tanstack/react-query'
import { isUnauthorizedError } from './http-error'

/** What `queryOptions()` and `infiniteOptions()` return, whatever they respond with. */
export type PrefetchQuery =
  | (AnyUseQueryOptions & {
      queryKey: QueryKey
      initialPageParam?: never
      getNextPageParam?: never
    })
  | (AnyUseInfiniteQueryOptions & { queryKey: QueryKey })

export const retryUnlessSignedOut = (failureCount: number, error: unknown) =>
  !isUnauthorizedError(error) && failureCount < 3

/**
 * Requests a query before a component reads it, and settles without throwing. The component reads
 * the result, or the error, from the cache.
 */
export async function prefetchQuery(
  queryClient: QueryClient,
  query: PrefetchQuery,
  policy?: { meta?: QueryMeta; staleTime?: StaleTime },
): Promise<void> {
  if (query.queryFn === skipToken) return

  // Whoever asks next joins this request, so it retries like theirs would. The default is no retry.
  const retry = query.retry ?? retryUnlessSignedOut
  const request = query.getNextPageParam
    ? queryClient.infiniteQuery({ ...query, retry, ...policy })
    : queryClient.query({ ...query, retry, ...policy })
  await request.catch(noop)
}
