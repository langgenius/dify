import type { ViewType } from '@/app/components/workflow/block-selector/types'
import type { OnSelectBlock } from '@/app/components/workflow/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useQuery } from '@tanstack/react-query'
import { lazy, Suspense, useMemo } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { TextLink } from '@/app/components/base/text-link'
import { toPluginCard } from '@/app/components/plugins/marketplace/plugin-card-adapter'
import { selectRAGRecommendedPlugins } from '@/app/components/tools/utils/query-select'
import { ragRecommendationsCollapsedStorage } from '@/app/components/workflow/block-selector/storage'
import { useMarketplace } from '@/features/marketplace/client'
import { consoleQuery } from '@/service/console'
import { useStorageValue } from '@/utils/storage'

const List = lazy(() => import('./list'))

type RAGToolRecommendationsProps = {
  viewType: ViewType
  onSelect: OnSelectBlock
  onLoadMore: () => void
}

export function RAGToolRecommendations({
  viewType,
  onSelect,
  onLoadMore,
}: RAGToolRecommendationsProps) {
  const { t } = useTranslation(['common', 'pipeline'])
  const isCollapsed = useStorageValue(ragRecommendationsCollapsedStorage)
  const marketplace = useMarketplace()

  const {
    data: ragRecommendedPlugins,
    isLoading: isLoadingRAGRecommendedPlugins,
    isFetching: isFetchingRAGRecommendedPlugins,
  } = useQuery(
    consoleQuery.rag.pipelines.recommendedPlugins.get.queryOptions({
      input: { query: { type: 'tool' } },
      select: selectRAGRecommendedPlugins,
    }),
  )

  const recommendedPlugins = useMemo(() => {
    if (ragRecommendedPlugins) return ragRecommendedPlugins.installed_recommended_plugins
    return []
  }, [ragRecommendedPlugins])

  const unInstalledPlugins = useMemo(() => {
    if (ragRecommendedPlugins)
      return ragRecommendedPlugins.uninstalled_recommended_plugins.map(toPluginCard)
    return []
  }, [ragRecommendedPlugins])

  return (
    <div className="flex flex-col p-1">
      <button
        type="button"
        className="flex w-full items-center rounded-md px-3 pt-1 pb-0.5 text-start text-text-tertiary focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        aria-expanded={!isCollapsed}
        onClick={() => ragRecommendationsCollapsedStorage.set((prev) => !prev)}
      >
        <span className="system-xs-medium text-text-tertiary">
          {t(($) => $['ragToolSuggestions.title'], { ns: 'pipeline' })}
        </span>
        <span
          aria-hidden="true"
          className={cn(
            'ms-1 i-custom-vender-solid-arrows-arrow-down-round-fill size-4 text-text-tertiary transition-transform motion-reduce:transition-none',
            isCollapsed && '-rotate-90',
          )}
        />
      </button>
      {!isCollapsed && (
        <>
          {/* For first time loading, show loading */}
          {isLoadingRAGRecommendedPlugins && (
            <div className="py-2">
              <LoadingPlaceholder className="h-full" />
            </div>
          )}
          {marketplace &&
            !isFetchingRAGRecommendedPlugins &&
            recommendedPlugins.length === 0 &&
            unInstalledPlugins.length === 0 && (
              <p className="px-3 py-1 system-xs-regular text-text-tertiary">
                <Trans
                  i18nKey={($) => $['ragToolSuggestions.noRecommendationPlugins']}
                  ns="pipeline"
                  components={{
                    CustomLink: (
                      <TextLink target="_blank" href={marketplace.page('', { tags: 'rag' })} />
                    ),
                  }}
                />
              </p>
            )}
          {(recommendedPlugins.length > 0 || unInstalledPlugins.length > 0) && (
            <>
              <Suspense fallback={<LoadingPlaceholder className="py-2" />}>
                <List
                  tools={recommendedPlugins}
                  unInstalledPlugins={unInstalledPlugins}
                  onSelect={onSelect}
                  viewType={viewType}
                />
              </Suspense>
              <Button
                variant="ghost"
                size="md"
                className="w-full justify-start ps-3 pe-2 text-start focus-visible:-outline-offset-2"
                onClick={onLoadMore}
              >
                <div className="ps-1">
                  <span
                    aria-hidden="true"
                    className="i-ri-more-line block size-4 text-text-tertiary"
                  />
                </div>
                <div className="system-xs-regular text-text-tertiary">
                  {t(($) => $['operation.more'], { ns: 'common' })}
                </div>
              </Button>
            </>
          )}
        </>
      )}
    </div>
  )
}
