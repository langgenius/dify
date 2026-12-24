import type { ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { usePluginsWithLatestVersion } from '@/app/components/plugins/hooks'
import { usePluginSettingsAccess } from '@/app/components/plugins/plugin-page/use-reference-setting'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { useMarketplace } from '@/features/marketplace/client'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import { consoleQuery } from '@/service/console'
import { invalidateInstalledPluginList } from '@/service/plugin-refresh'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { useInstalledPluginList } from '@/service/use-plugins'
import { LoadError } from '../load-error'
import { UpdateSettingDialog } from '../update-setting-dialog'
import { Card, CardSkeleton } from './card'
import { InstallFromMarketplace } from './install-from-marketplace'

function DataSourceListSkeleton() {
  const { t } = useTranslation(['common'])

  return (
    <div role="status" aria-label={t(($) => $.loading, { ns: 'common' })} className="space-y-2">
      {Array.from({ length: 2 }, (_, index) => (
        <CardSkeleton key={index} />
      ))}
    </div>
  )
}

function DataSourceToolbar({
  onSearchTextChange,
  searchText,
}: {
  onSearchTextChange: (value: string) => void
  searchText: string
}) {
  const { t } = useTranslation(['common'])
  const { canSetPluginPreferences } = usePluginSettingsAccess()

  return (
    <div className="flex w-full flex-wrap items-center justify-between gap-3">
      <SearchInput
        className="w-full min-w-0 sm:w-50"
        placeholder={t(($) => $['operation.search'], { ns: 'common' })}
        value={searchText}
        onValueChange={onSearchTextChange}
      />
      {canSetPluginPreferences && <UpdateSettingDialog category={PluginCategoryEnum.datasource} />}
    </div>
  )
}

function NoDataSources() {
  const { t } = useTranslation(['common'])

  return (
    <div
      className="mb-2 rounded-[10px] bg-workflow-process-bg p-4"
      data-step-by-step-tour-target={STEP_BY_STEP_TOUR_TARGETS.integrationDataSourceFirstCard}
    >
      <div className="flex h-10 w-10 items-center justify-center rounded-[10px] border-[0.5px] border-components-card-border bg-components-card-bg shadow-lg backdrop-blur-sm">
        <span className="i-ri-database-2-line h-5 w-5 text-text-primary" />
      </div>
      <div className="mt-2 system-sm-medium text-text-secondary">
        <Trans
          i18nKey={($) => $['dataSourcePage.notSetUpTitle']}
          ns="common"
          components={{
            highlight: <span className="text-text-primary" />,
          }}
        />
      </div>
      <div className="mt-1 system-xs-regular text-text-tertiary">
        {t(($) => $['dataSourcePage.installFirst'], { ns: 'common' })}
      </div>
    </div>
  )
}

function DataSourceBody({ searchText }: { searchText: string }) {
  const { t } = useTranslation(['plugin'])
  const queryClient = useQueryClient()
  const renderI18nObject = useRenderI18nObject()
  const marketplace = useMarketplace()
  const dataSourcesQuery = useQuery(consoleQuery.auth.plugin.datasource.list.get.queryOptions())
  const { data: installedPluginList } = useInstalledPluginList({
    category: PluginCategoryEnum.datasource,
  })
  const installedPlugins = usePluginsWithLatestVersion(installedPluginList?.plugins)
  const dataSources = dataSourcesQuery.data?.result ?? []
  const search = searchText.trim().toLowerCase()
  const foundDataSources = dataSources.filter((item) =>
    [
      item.name,
      item.provider,
      item.author,
      renderI18nObject(item.label),
      renderI18nObject(item.description),
    ]
      .join(' ')
      .toLowerCase()
      .includes(search),
  )
  const handlePluginUpdate = () => {
    void invalidateInstalledPluginList(queryClient)
    void invalidateQueryKeys(queryClient, [
      consoleQuery.auth.plugin.datasource.list.get.queryKey(),
      consoleQuery.rag.pipelines.datasourcePlugins.get.key(),
    ])
  }

  return (
    <>
      {dataSourcesQuery.isPending && <DataSourceListSkeleton />}
      {dataSourcesQuery.isLoadingError && (
        <LoadError onRetry={() => void dataSourcesQuery.refetch()} />
      )}
      {dataSourcesQuery.data && !!search && (
        <div role="status" className="sr-only">
          {t(($) => $['category.datasources'], { ns: 'plugin' })}
          {': '}
          {t(($) => $['marketplace.pluginsResult'], {
            ns: 'plugin',
            num: foundDataSources.length,
          })}
        </div>
      )}
      {dataSourcesQuery.data && !dataSources.length && <NoDataSources />}
      {!!foundDataSources.length && (
        <div className="space-y-2">
          {foundDataSources.map((item, index) => (
            <div
              key={item.plugin_unique_identifier}
              data-step-by-step-tour-target={
                index === 0 ? STEP_BY_STEP_TOUR_TARGETS.integrationDataSourceFirstCard : undefined
              }
            >
              <Card
                item={item}
                pluginDetail={installedPlugins.find(
                  (plugin) =>
                    plugin.declaration.category === PluginCategoryEnum.datasource &&
                    plugin.plugin_id === item.plugin_id,
                )}
                onPluginUpdate={handlePluginUpdate}
              />
            </div>
          ))}
        </div>
      )}
      {marketplace && !dataSourcesQuery.isPending && (
        <InstallFromMarketplace marketplace={marketplace} searchText={searchText} />
      )}
    </>
  )
}

type DataSourcePageProps = {
  layout: (parts: { body: ReactNode; toolbar: ReactNode }) => ReactNode
}

export default function DataSourcePage({ layout }: DataSourcePageProps) {
  const [searchText, setSearchText] = useState('')

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      {layout({
        toolbar: <DataSourceToolbar searchText={searchText} onSearchTextChange={setSearchText} />,
        body: <DataSourceBody searchText={searchText} />,
      })}
    </div>
  )
}
