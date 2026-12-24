import type {
  DatasourceEntity,
  RagPipelineDatasourceProviderResponse,
} from '@dify/contracts/api/console/rag/types.gen'
import type { OnSelectBlock } from '../types'
import type { ListRef } from './marketplace-plugin/list'
import type { DataSourceDefaultValue } from './types'
import { cn } from '@langgenius/dify-ui/cn'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { lazy, Suspense, useCallback, useMemo, useRef } from 'react'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { useMarketplacePlugins } from '@/app/components/plugins/marketplace/query'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { useGetLanguage } from '@/context/i18n'
import { useMarketplace } from '@/features/marketplace/client'
import { renderI18nObject } from '@/i18n/metadata'
import { BlockEnum } from '../types'
import { BlockListSkeleton } from './block-list-skeleton'
import { DEFAULT_FILE_EXTENSIONS_IN_LOCAL_FILE_DATA_SOURCE } from './constants'
import PluginList from './marketplace-plugin/list'

const DatasourceList = lazy(() =>
  import('./datasource-list').then((module) => ({ default: module.DatasourceList })),
)

type DataSourcesProps = {
  className?: string
  toolContentClassName?: string
  searchText: string
  onSelect: OnSelectBlock
  dataSources: RagPipelineDatasourceProviderResponse[]
}

function DataSources({
  className,
  toolContentClassName,
  searchText,
  onSelect,
  dataSources,
}: DataSourcesProps) {
  const language = useGetLanguage()
  const pluginRef = useRef<ListRef>(null)
  const wrapElemRef = useRef<HTMLDivElement>(null)

  const filteredDatasources = useMemo(() => {
    const isMatchingKeywords = (text: string, keywords: string) => {
      return text.toLowerCase().includes(keywords.toLowerCase())
    }

    return dataSources.filter((provider) => {
      const datasources = provider.declaration.datasources ?? []
      if (!searchText) return datasources.length > 0
      return (
        isMatchingKeywords(provider.provider, searchText) ||
        datasources.some(
          (datasource) =>
            isMatchingKeywords(renderI18nObject(datasource.identity.label, language), searchText) ||
            isMatchingKeywords(datasource.identity.name, searchText),
        )
      )
    })
  }, [searchText, dataSources, language])

  const handleSelect = useCallback(
    (provider: RagPipelineDatasourceProviderResponse, datasource: DatasourceEntity) => {
      const label = renderI18nObject(datasource.identity.label, language)
      const defaultValue: DataSourceDefaultValue = {
        plugin_id: provider.plugin_id,
        provider_type: provider.declaration.provider_type,
        provider_name: provider.provider,
        datasource_name: datasource.identity.name,
        datasource_label: label,
        title: label,
        plugin_unique_identifier: provider.plugin_unique_identifier,
        ...(provider.plugin_id === 'langgenius/file' && provider.provider === 'file'
          ? { fileExtensions: DEFAULT_FILE_EXTENSIONS_IN_LOCAL_FILE_DATA_SOURCE }
          : {}),
      }
      onSelect(BlockEnum.DataSource, defaultValue)
      trackEvent('tool_selected', {
        tool_name: datasource.identity.name,
        plugin_id: provider.plugin_id,
      })
    },
    [onSelect, language],
  )

  const marketplace = useMarketplace()

  const trimmedSearchText = searchText.trim()
  const debouncedMarketplaceSearchText = useDebouncedValue(trimmedSearchText, 500)
  const isMarketplaceSearchSettled = debouncedMarketplaceSearchText === trimmedSearchText
  const marketplaceSearchParams = useMemo(
    () =>
      marketplace !== null && trimmedSearchText && isMarketplaceSearchSettled
        ? {
            query: debouncedMarketplaceSearchText,
            category: PluginCategoryEnum.datasource,
          }
        : undefined,
    [debouncedMarketplaceSearchText, marketplace, isMarketplaceSearchSettled, trimmedSearchText],
  )
  const { data: marketplacePluginsData } = useMarketplacePlugins(marketplaceSearchParams)
  const notInstalledPlugins = useMemo(() => {
    const installedPluginIds = new Set(dataSources.map((provider) => provider.plugin_id))
    return (
      marketplacePluginsData?.pages.flatMap((page) =>
        page.plugins.filter((plugin) => !installedPluginIds.has(plugin.plugin_id)),
      ) ?? []
    )
  }, [dataSources, marketplacePluginsData?.pages])

  return (
    <div className={cn('w-100 max-w-full min-w-0', className)}>
      <div
        ref={wrapElemRef}
        className="max-h-116 overflow-x-hidden overflow-y-auto"
        onScroll={() => pluginRef.current?.handleScroll()}
      >
        <Suspense
          fallback={
            <BlockListSkeleton className={toolContentClassName} rows={filteredDatasources.length} />
          }
        >
          <DatasourceList
            className={toolContentClassName}
            providers={filteredDatasources}
            onSelect={handleSelect}
            hasSearchText={!!searchText}
          />
        </Suspense>
        {marketplace && (
          <PluginList
            marketplace={marketplace}
            ref={pluginRef}
            wrapElemRef={wrapElemRef}
            list={notInstalledPlugins}
            tags={[]}
            searchText={trimmedSearchText}
            category={PluginCategoryEnum.datasource}
            toolContentClassName={toolContentClassName}
          />
        )}
      </div>
    </div>
  )
}

export default DataSources
