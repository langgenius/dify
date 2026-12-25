import type { MarketplaceLinks } from '@/features/marketplace/links'
import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadError } from '@/app/components/base/load-error'
import { TextLink } from '@/app/components/base/text-link'
import List from '@/app/components/plugins/marketplace/list'
import { PluginListDialogs } from '@/app/components/plugins/marketplace/list/plugin-list-dialogs'
import { usePluginAccess } from '@/app/components/plugins/plugin-access'
import ProviderCard, { ProviderCardListSkeleton } from '@/app/components/plugins/provider-card'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { useResolvedTheme } from '@/features/theme/hooks'
import { consoleQuery } from '@/service/console'
import { useMarketplaceAllPlugins } from './hooks/use-marketplace-all-plugins'

const CARD_CLASS_NAME = 'h-36.5'
const CARD_CONTAINER_CLASS_NAME =
  'grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4'

type InstallFromMarketplaceProps = {
  marketplace: MarketplaceLinks
  searchText: string
}

export function InstallFromMarketplace({ marketplace, searchText }: InstallFromMarketplaceProps) {
  const { t } = useTranslation(['plugin', 'modelProvider'])
  const theme = useResolvedTheme()
  const { canInstall } = usePluginAccess()
  const [collapse, setCollapse] = useState(false)
  const installedIdsQuery = useQuery(
    consoleQuery.workspaces.current.plugin.installedIds.get.queryOptions({
      input: { query: { category: 'datasource' } },
      select: (data) => data.plugin_ids,
    }),
  )
  const {
    plugins,
    isLoading: isLoadingPlugins,
    isLoadingError: hasPluginsError,
    refetch: refetchPlugins,
  } = useMarketplaceAllPlugins(searchText, installedIdsQuery.data)
  const hasError = installedIdsQuery.isLoadingError || (hasPluginsError && plugins.length === 0)
  const isLoading = !hasError && (installedIdsQuery.isPending || isLoadingPlugins)

  return (
    <PluginListDialogs canInstall={canInstall}>
      <div className="mb-2">
        <Separator className="my-2 mt-4" />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            aria-expanded={!collapse}
            className="flex items-center gap-1 border-none bg-transparent p-0 text-start system-md-semibold text-text-primary"
            onClick={() => setCollapse(!collapse)}
          >
            <span
              className={cn('i-ri-arrow-down-s-line size-4', collapse && '-rotate-90')}
              aria-hidden="true"
            />
            {t(($) => $['modelProvider.installDataSource'], { ns: 'modelProvider' })}
          </button>
          <div className="mb-2 flex flex-wrap items-center pt-2">
            <span className="pe-1 system-sm-regular text-text-tertiary">
              {t(($) => $['modelProvider.discoverMore'], { ns: 'modelProvider' })}
            </span>
            <TextLink
              target="_blank"
              href={marketplace.category(PluginCategoryEnum.datasource, { theme })}
              className="system-sm-medium"
            >
              {t(($) => $['marketplace.difyMarketplace'], { ns: 'plugin' })}
            </TextLink>
          </div>
        </div>
        {!!searchText.trim() && !collapse && !isLoading && !hasError && (
          <div role="status" className="sr-only">
            {t(($) => $['modelProvider.installDataSource'], { ns: 'modelProvider' })}
            {': '}
            {t(($) => $['marketplace.pluginsResult'], {
              ns: 'plugin',
              num: plugins.length,
            })}
          </div>
        )}
        {!collapse && isLoading && (
          <ProviderCardListSkeleton
            cardClassName={CARD_CLASS_NAME}
            cardContainerClassName={CARD_CONTAINER_CLASS_NAME}
          />
        )}
        {!collapse && hasError && (
          <LoadError
            onRetry={() => {
              if (installedIdsQuery.isLoadingError) void installedIdsQuery.refetch()
              if (hasPluginsError) void refetchPlugins()
            }}
          />
        )}
        {!collapse && !isLoading && !hasError && (
          <List
            marketplaceCollections={[]}
            marketplaceCollectionPluginsMap={{}}
            plugins={plugins}
            showInstallButton={canInstall}
            cardContainerClassName={CARD_CONTAINER_CLASS_NAME}
            cardRender={(plugin) => (
              <ProviderCard
                key={plugin.plugin_id}
                className={CARD_CLASS_NAME}
                marketplace={marketplace}
                payload={plugin}
              />
            )}
            emptyClassName="h-auto"
          />
        )}
      </div>
    </PluginListDialogs>
  )
}
