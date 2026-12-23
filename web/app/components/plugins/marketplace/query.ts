import type { MarketPlaceInputs, PluginsSearchParams } from '@dify/contracts/marketplace'
import type { QueryKey } from '@tanstack/react-query'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { isEqualWith } from 'es-toolkit/predicate'
import {
  getMarketplaceCollectionsAndPluginsQueryOptions,
  getMarketplacePluginsInfiniteQueryOptions,
} from './query-options'

/** Cache lifetimes for panels that keep the catalog longer than the app default. */
type MarketplaceCacheOptions = {
  staleTime?: number
  gcTime?: number
}

/** The catalog cache the settings and picker panels use: fresh for 5 minutes, kept for 10. */
export const MARKETPLACE_PANEL_CACHE_OPTIONS = {
  staleTime: 1000 * 60 * 5,
  gcTime: 1000 * 60 * 10,
} satisfies MarketplaceCacheOptions

/** Whether two keys ask for one list, whichever installed plugins each of them leaves out. */
const isSameList = (queryKey: QueryKey, otherQueryKey: QueryKey) =>
  isEqualWith(queryKey, otherQueryKey, (_value, _otherValue, property) =>
    property === 'exclude' ? true : undefined,
  )

export function useMarketplaceCollectionsAndPlugins(
  collectionsParams: MarketPlaceInputs['collections']['query'],
  enabled = true,
  cacheOptions?: MarketplaceCacheOptions,
) {
  const queryOptions = getMarketplaceCollectionsAndPluginsQueryOptions(collectionsParams)
  return useQuery({
    ...queryOptions,
    enabled,
    placeholderData: (previousData, previousQuery) =>
      previousQuery && isSameList(previousQuery.queryKey, queryOptions.queryKey)
        ? previousData
        : undefined,
    ...cacheOptions,
  })
}

type MarketplacePluginsOptions = MarketplaceCacheOptions & {
  enabled?: boolean
  /**
   * Shows the previous search while the next one loads (default). Off, each search starts empty,
   * and only installing or removing a plugin keeps the list on screen.
   */
  keepPreviousResults?: boolean
}

export function useMarketplacePlugins(
  queryParams: PluginsSearchParams | undefined,
  { enabled = true, keepPreviousResults = true, ...cacheOptions }: MarketplacePluginsOptions = {},
) {
  const queryOptions = getMarketplacePluginsInfiniteQueryOptions(queryParams)
  return useInfiniteQuery({
    ...queryOptions,
    enabled: enabled && queryOptions.enabled,
    placeholderData: keepPreviousResults
      ? queryOptions.placeholderData
      : (previousData, previousQuery) =>
          previousQuery && isSameList(previousQuery.queryKey, queryOptions.queryKey)
            ? previousData
            : undefined,
    ...cacheOptions,
  })
}
