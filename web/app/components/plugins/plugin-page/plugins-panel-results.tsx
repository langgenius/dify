import type { RefObject } from 'react'
import type { PluginDetail } from '../types'
import type { PluginPageCategory } from './category-marketplace'
import type { Collection } from '@/app/components/tools/types'
import type { MarketplaceLinks } from '@/features/marketplace/links'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { InfiniteScrollSentinel } from '@/app/components/base/infinite-scroll-sentinel'
import { LoadError } from '@/app/components/base/load-error'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import IntegrationsToolProviderCard from '@/app/components/integrations/tool-provider-card'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { BuiltinMarketplacePanel } from '@/app/components/tools/marketplace/builtin-marketplace-panel'
import CategoryEmptyState from './category-empty-state'
import CategoryMarketplacePanel from './category-marketplace-panel'
import List from './list'
import PluginListSkeleton from './plugin-list-skeleton'

const PRELOAD_DISTANCE = 200

const CATEGORY_CONFIG = {
  tool: {
    labelKey: 'categorySingle.tool',
    firstCardTourTarget: STEP_BY_STEP_TOUR_TARGETS.integrationToolPluginFirstCard,
  },
  trigger: {
    labelKey: 'categorySingle.trigger',
    firstCardTourTarget: STEP_BY_STEP_TOUR_TARGETS.integrationTriggerGrid,
  },
  'agent-strategy': {
    labelKey: 'categorySingle.agent',
    firstCardTourTarget: STEP_BY_STEP_TOUR_TARGETS.integrationAgentStrategyEmpty,
  },
  extension: {
    labelKey: 'categorySingle.extension',
    firstCardTourTarget: STEP_BY_STEP_TOUR_TARGETS.integrationExtensionGrid,
  },
} as const

type PluginsPanelResultsProps = {
  builtinTools: Collection[]
  category: PluginPageCategory
  containerRef: RefObject<HTMLDivElement | null>
  hasLoadError: boolean
  hasNextPage: boolean
  hasNextPageError: boolean
  isFetching: boolean
  isFetchingNextPage: boolean
  isFiltering: boolean
  isListPending: boolean
  isPlaceholderData: boolean
  keywords: string
  loadNextPage: () => void
  marketplace: MarketplaceLinks | null
  onDeletePlugin: (plugin: PluginDetail, item: HTMLDivElement | null) => void
  onRetry: () => void
  onSelectBuiltinTool: (id: string) => void
  onSelectPlugin: (id: string) => void
  plugins: PluginDetail[]
  selectedBuiltinToolId?: string
  selectedPluginId?: string
  tags: string[]
}

const PluginsPanelResults = ({
  builtinTools,
  category,
  containerRef,
  hasLoadError,
  hasNextPage,
  hasNextPageError,
  isFetching,
  isFetchingNextPage,
  isFiltering,
  isListPending,
  isPlaceholderData,
  keywords,
  loadNextPage,
  marketplace,
  onDeletePlugin,
  onRetry,
  onSelectBuiltinTool,
  onSelectPlugin,
  plugins,
  selectedBuiltinToolId,
  selectedPluginId,
  tags,
}: PluginsPanelResultsProps) => {
  const { t } = useTranslation(['common', 'plugin'])
  const { labelKey, firstCardTourTarget } = CATEGORY_CONFIG[category]
  const resultCount = plugins.length + builtinTools.length
  const statusMessage =
    isFetchingNextPage || isListPending || isPlaceholderData
      ? t(($) => $.loading, { ns: 'common' })
      : hasLoadError
        ? ''
        : t(($) => $['marketplace.pluginsResult'], { ns: 'plugin', num: resultCount })

  return (
    <>
      <div role="status" aria-atomic="true" className="sr-only">
        {statusMessage}
      </div>
      <div
        ref={containerRef}
        tabIndex={-1}
        aria-label={t(($) => $[labelKey], { ns: 'plugin' })}
        aria-busy={isListPending || isPlaceholderData}
        className={cn(
          'mx-auto box-border flex min-h-0 w-full max-w-[1600px] grow flex-col self-stretch overflow-y-auto overscroll-contain bg-components-panel-bg px-6 outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          category !== 'tool' && 'pt-1',
        )}
        role="region"
      >
        {isListPending ? (
          <PluginListSkeleton />
        ) : hasLoadError ? (
          <LoadError onRetry={onRetry} />
        ) : (
          <>
            {category !== 'tool' && !isFiltering && resultCount === 0 && (
              <CategoryEmptyState category={category} showMarketplaceLink={!!marketplace} />
            )}
            {resultCount > 0 && (
              <List
                pluginList={plugins}
                firstPluginTarget={firstCardTourTarget}
                onDeletePlugin={onDeletePlugin}
                onSelectPlugin={onSelectPlugin}
                selectedPluginId={selectedPluginId}
              >
                {builtinTools.map((collection, index) => (
                  <button
                    key={collection.id}
                    type="button"
                    aria-current={selectedBuiltinToolId === collection.id ? 'true' : undefined}
                    className="min-w-0 appearance-none border-0 bg-transparent p-0 text-start"
                    data-step-by-step-tour-target={
                      plugins.length === 0 && index === 0 ? firstCardTourTarget : undefined
                    }
                    onClick={() => onSelectBuiltinTool(collection.id)}
                  >
                    <IntegrationsToolProviderCard
                      collection={collection}
                      current={selectedBuiltinToolId === collection.id}
                      showBuiltInBadge
                    />
                  </button>
                ))}
              </List>
            )}
          </>
        )}
        {hasNextPage &&
          (hasNextPageError ? (
            <LoadError
              variant="inline"
              className="py-4"
              isRetrying={isFetchingNextPage}
              onRetry={loadNextPage}
            />
          ) : (
            <div className="flex w-full justify-center py-4">
              {isFetchingNextPage && <LoadingPlaceholder className="size-8" />}
              <InfiniteScrollSentinel
                canLoadMore={!isFetching}
                className="w-full"
                onLoadMore={loadNextPage}
                preloadDistance={PRELOAD_DISTANCE}
                scrollContainerRef={containerRef}
              />
            </div>
          ))}
        {marketplace &&
          (category === 'tool' ? (
            <BuiltinMarketplacePanel
              marketplace={marketplace}
              containerRef={containerRef}
              contentInset="compact"
              keywords={keywords}
              tagFilterValue={tags}
            />
          ) : (
            <CategoryMarketplacePanel
              marketplace={marketplace}
              category={category}
              searchText={keywords}
              tags={category === 'trigger' ? tags : []}
            />
          ))}
      </div>
    </>
  )
}

export default PluginsPanelResults
