import type { Query, QueryKey } from '@tanstack/react-query'
import { keepPreviousData, partialMatchKey } from '@tanstack/react-query'

/**
 * Returns a React Query `placeholderData` callback that preserves previous data
 * only when the previous query key shares `prefixKey`, preventing stale rows
 * from leaking when switching entities such as apps, datasets, or documents.
 */
export function keepPreviousDataForKey(prefixKey: QueryKey) {
  return <TQueryFnData, TError, TData, TQueryKey extends QueryKey>(
    previousData: TData | undefined,
    previousQuery: Query<TQueryFnData, TError, TData, TQueryKey> | undefined,
  ) =>
    previousQuery && partialMatchKey(previousQuery.queryKey, prefixKey)
      ? keepPreviousData(previousData)
      : undefined
}
