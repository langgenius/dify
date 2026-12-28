import type { PluginsSearchParams } from '@dify/contracts/marketplace'
import { uniqBy } from 'es-toolkit/array'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useMarketplacePluginsByCollectionId } from '@/app/components/plugins/marketplace/hooks'
import {
  MARKETPLACE_PANEL_CACHE_OPTIONS,
  useMarketplacePlugins,
} from '@/app/components/plugins/marketplace/query'
import { PluginCategoryEnum } from '@/app/components/plugins/types'

/** What the Marketplace offers besides the installed plugins, which are unknown until they load. */
export const useMarketplaceAllPlugins = (
  searchText: string,
  installedPluginIds: string[] | undefined,
) => {
  const { plugins: collectionPlugins, isLoading: isCollectionLoading } =
    useMarketplacePluginsByCollectionId('__datasource-settings-pinned-datasources')
  // Typing waits 500 ms before searching; clearing the search lists the whole category at once.
  const debouncedSearchText = useDebouncedValue(searchText, 500)
  const query = searchText && debouncedSearchText

  let searchParams: PluginsSearchParams | undefined
  if (!query)
    // The whole category needs no exclusion on the server and starts loading right away.
    searchParams = {
      query: '',
      category: PluginCategoryEnum.datasource,
      type: 'plugin',
      page_size: 1000,
      sort_by: 'install_count',
      sort_order: 'DESC',
    }
  else if (installedPluginIds)
    // A search returns one page, so installed plugins must not take up its places.
    searchParams = {
      query,
      category: PluginCategoryEnum.datasource,
      exclude: installedPluginIds,
      type: 'plugin',
      sort_by: 'install_count',
      sort_order: 'DESC',
    }
  const {
    data,
    isLoading: isSearchLoading,
    isLoadingError,
    refetch,
  } = useMarketplacePlugins(searchParams, {
    keepPreviousResults: false,
    ...MARKETPLACE_PANEL_CACHE_OPTIONS,
  })
  const foundPlugins = data?.pages.flatMap((page) => page.plugins) ?? []
  const offeredPlugins = searchText ? foundPlugins : [...collectionPlugins, ...foundPlugins]

  return {
    plugins: uniqBy(offeredPlugins, ({ plugin_id }) => plugin_id).filter(
      ({ plugin_id, type }) => type !== 'bundle' && !installedPluginIds?.includes(plugin_id),
    ),
    isLoading: isCollectionLoading || isSearchLoading,
    isLoadingError,
    refetch,
  }
}
