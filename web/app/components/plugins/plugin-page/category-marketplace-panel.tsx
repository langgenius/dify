import type { PluginsSearchParams } from '@dify/contracts/marketplace'
import type { Plugin } from '../types'
import type { EmbeddedMarketplaceCategory } from './category-marketplace'
import type { MarketplaceLinks } from '@/features/marketplace/links'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { useQuery } from '@tanstack/react-query'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import List from '@/app/components/plugins/marketplace/list'
import { useMarketplacePlugins } from '@/app/components/plugins/marketplace/query'
import ProviderCard, { ProviderCardListSkeleton } from '@/app/components/plugins/provider-card'
import { useResolvedTheme } from '@/features/theme/hooks'
import { consoleQuery } from '@/service/console'
import { getCategoryMarketplaceId } from './category-marketplace'
import { usePluginSettingsAccess } from './use-reference-setting'

const MARKETPLACE_PAGE_SIZE = 30
const CARD_CLASS_NAME = 'h-36.5'
const CARD_CONTAINER_CLASS_NAME = 'grid-cols-1 sm:grid-cols-2 lg:grid-cols-3'

const CategoryMarketplacePanel = ({
  marketplace,
  category,
  searchText,
  tags = [],
}: {
  marketplace: MarketplaceLinks
  category: EmbeddedMarketplaceCategory
  searchText: string
  tags?: string[]
}) => {
  const { t } = useTranslation(['common', 'plugin', 'workflow', 'modelProvider'])
  const theme = useResolvedTheme()
  const { canInstallPlugin } = usePluginSettingsAccess()
  const [collapsed, setCollapsed] = useState(false)
  const {
    data: installedPluginIds,
    isError: hasInstalledPluginIdsError,
    isFetching: isFetchingInstalledPluginIds,
    isPending: isLoadingInstalledPluginIds,
    refetch: refetchInstalledPluginIds,
  } = useQuery({
    ...consoleQuery.workspaces.current.plugin.installedIds.get.queryOptions({
      input: { query: { category } },
    }),
    select: (data) => data.plugin_ids,
  })
  const hasLoadedInstalledPluginIds = installedPluginIds !== undefined
  const marketplaceSearchParams = useMemo<PluginsSearchParams | undefined>(() => {
    if (!hasLoadedInstalledPluginIds || collapsed) return undefined

    return {
      category,
      exclude: installedPluginIds ?? [],
      page_size: MARKETPLACE_PAGE_SIZE,
      query: searchText,
      sort_by: 'install_count',
      sort_order: 'DESC',
      ...(tags.length ? { tags } : {}),
      type: 'plugin',
    }
  }, [category, collapsed, hasLoadedInstalledPluginIds, installedPluginIds, searchText, tags])
  const {
    data,
    isPending,
    isPlaceholderData: isRefreshing,
    isFetchingNextPage,
    fetchNextPage,
    hasNextPage,
  } = useMarketplacePlugins(marketplaceSearchParams)
  const plugins = useMemo(
    () =>
      data?.pages
        .flatMap((page) => page.plugins)
        .filter((plugin) => !installedPluginIds?.includes(plugin.plugin_id)),
    [data, installedPluginIds],
  )

  const marketplaceLink = marketplace.category(category, { theme })
  const showInstalledPluginIdsError = hasInstalledPluginIdsError && !hasLoadedInstalledPluginIds
  const showLoading =
    isLoadingInstalledPluginIds ||
    !!(marketplaceSearchParams && isPending) ||
    // An empty previous search says nothing about the next one. A list that is empty because its
    // last plugin was just installed stays, with the dialog that reports the installation.
    (isRefreshing && !!data?.pages.every((page) => page.plugins.length === 0))
  const cardRender = useCallback(
    (plugin: Plugin) => {
      if (plugin.type === 'bundle') return null

      return (
        <ProviderCard
          key={plugin.plugin_id}
          className={CARD_CLASS_NAME}
          marketplace={marketplace}
          payload={plugin}
        />
      )
    },
    [marketplace],
  )

  return (
    <section
      className="flex scroll-mt-4 flex-col gap-2 pb-2"
      id={getCategoryMarketplaceId(category)}
    >
      <Separator className="my-2" />
      <div className="flex items-center justify-between gap-3">
        <button
          type="button"
          aria-expanded={!collapsed}
          className="flex items-center gap-1 border-0 bg-transparent p-0 text-start system-md-semibold text-text-primary"
          onClick={() => setCollapsed((value) => !value)}
        >
          <span
            aria-hidden
            className={cn('i-ri-arrow-down-s-line size-4', collapsed && '-rotate-90 rtl:rotate-90')}
          />
          {t(($) => $['list.source.marketplace'], { ns: 'plugin' })}
        </button>
        <div className="flex items-center gap-1">
          <span className="system-sm-regular text-text-tertiary">
            {t(($) => $['modelProvider.discoverMore'], { ns: 'modelProvider' })}
          </span>
          <TextLink className="system-sm-medium" href={marketplaceLink} target="_blank">
            {t(($) => $['marketplace.difyMarketplace'], { ns: 'plugin' })}
          </TextLink>
        </div>
      </div>
      {!collapsed && (
        <div>
          {showLoading && (
            <ProviderCardListSkeleton
              cardClassName={CARD_CLASS_NAME}
              cardContainerClassName={CARD_CONTAINER_CLASS_NAME}
            />
          )}
          {showInstalledPluginIdsError && (
            <div className="flex flex-col items-center gap-2 py-4">
              <span className="system-sm-regular text-text-tertiary" role="alert">
                {t(($) => $['errorBoundary.title'], { ns: 'common' })}
              </span>
              <Button
                loading={isFetchingInstalledPluginIds}
                onClick={() => refetchInstalledPluginIds()}
              >
                {t(($) => $['operation.retry'], { ns: 'common' })}
              </Button>
            </div>
          )}
          {!showLoading && !showInstalledPluginIdsError && (
            <div
              aria-busy={isRefreshing || undefined}
              className={cn(isRefreshing && 'opacity-60 transition-opacity')}
            >
              <List
                cardContainerClassName={CARD_CONTAINER_CLASS_NAME}
                emptyClassName="h-auto"
                marketplaceCollections={[]}
                marketplaceCollectionPluginsMap={{}}
                plugins={plugins ?? []}
                showInstallButton={canInstallPlugin}
                cardRender={cardRender}
              />
            </div>
          )}
          {!showLoading && hasNextPage && (
            <div className="flex justify-center py-4">
              <Button loading={isFetchingNextPage} onClick={() => fetchNextPage()}>
                {t(($) => $['common.loadMore'], { ns: 'workflow' })}
              </Button>
            </div>
          )}
        </div>
      )}
    </section>
  )
}

export default CategoryMarketplacePanel
