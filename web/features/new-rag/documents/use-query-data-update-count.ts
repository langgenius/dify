import type { QueryClient, QueryKey } from '@tanstack/react-query'
import { hashKey } from '@tanstack/react-query'
import { useSyncExternalStore } from 'react'

export function useQueryDataUpdateCount(queryClient: QueryClient, queryKey: QueryKey) {
  const queryHash = hashKey(queryKey)
  const subscribe = (onStoreChange: () => void) =>
    queryClient.getQueryCache().subscribe((event) => {
      if (
        event.type === 'updated' &&
        event.action.type === 'success' &&
        event.query.queryHash === queryHash
      )
        onStoreChange()
    })
  const getSnapshot = () => queryClient.getQueryState(queryKey)?.dataUpdateCount ?? 0
  return useSyncExternalStore(subscribe, getSnapshot)
}
