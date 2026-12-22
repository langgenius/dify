import type {
  AnyUseInfiniteQueryOptions,
  AnyUseQueryOptions,
  QueryClient,
  QueryExecuteOptions,
  QueryKey,
  StaleTime,
} from '@tanstack/react-query'
import { skipToken } from '@tanstack/react-query'

/** What `queryOptions()` and `infiniteOptions()` return, whatever they respond with. */
export type PrefetchQuery = (AnyUseQueryOptions | AnyUseInfiniteQueryOptions) & {
  queryKey: QueryKey
}

/** Requests a query, or accepts its cached data, before a component reads it. */
export function prefetchQuery(
  queryClient: QueryClient,
  query: PrefetchQuery,
  policy: Pick<QueryExecuteOptions, 'meta' | 'retry'> & { staleTime?: StaleTime },
): Promise<unknown> {
  if (query.queryFn === skipToken) return Promise.resolve()

  return 'initialPageParam' in query
    ? queryClient.infiniteQuery({ ...query, ...policy })
    : queryClient.query({ ...query, ...policy })
}
