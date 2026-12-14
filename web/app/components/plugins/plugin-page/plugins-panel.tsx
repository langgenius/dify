'use client'
import type { ReactNode } from 'react'
import type { PluginDetail } from '../types'
import type { PluginPageContentInset } from './content-inset'
import type { FilterState } from './filter-management'
import type { UninstallPluginDialogPayload } from './uninstall-plugin-dialog'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { isSearchResultEmpty } from '@/app/components/base/search-input/search-state'
import useRefreshPluginList from '@/app/components/plugins/install-plugin/hooks/use-refresh-plugin-list'
import PluginDetailPanel from '@/app/components/plugins/plugin-detail-panel'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import ProviderDetail from '@/app/components/tools/provider/detail'
import { useGetLanguage } from '@/context/i18n'
import { useMarketplace } from '@/features/marketplace/client'
import { renderI18nObject } from '@/i18n/metadata'
import { invalidateInstalledPluginList } from '@/service/plugin-refresh'
import {
  normalizePluginCategoryListLanguage,
  useInstalledPluginList,
  useRemoveFilteredInstalledPluginPageOnUnmount,
} from '@/service/use-plugins'
import { getAdjacentFocusTargets } from '@/utils/get-adjacent-focus-targets'
import { usePluginsWithLatestVersion } from '../hooks'
import { PluginCategoryEnum } from '../types'
import { isEmbeddedMarketplaceCategory } from './category-marketplace'
import { pluginPageContentFrameClassNames, pluginPageContentInsetClassNames } from './content-inset'
import { usePluginPageContext } from './context'
import Empty from './empty'
import FilterManagement from './filter-management'
import PluginListSkeleton from './plugin-list-skeleton'
import PluginsPanelResults from './plugins-panel-results'
import { EMPTY_BUILTIN_TOOLS, filterBuiltinTools } from './plugins-panel-utils'
import { UninstallPluginDialog } from './uninstall-plugin-dialog'

const INTEGRATION_PLUGIN_PAGE_SIZE = 30
const INTEGRATION_PLUGIN_STALE_TIME = 5 * 60 * 1000
const INTEGRATION_PLUGIN_GC_TIME = 10 * 60 * 1000

const matchesSearchQuery = (
  plugin: PluginDetail & { latest_version: string },
  query: string,
  locale: string,
): boolean => {
  if (!query) return true
  const lowerQuery = query.toLowerCase()
  const { declaration } = plugin
  // Match plugin_id
  if (plugin.plugin_id.toLowerCase().includes(lowerQuery)) return true
  // Match plugin name
  if (plugin.name?.toLowerCase().includes(lowerQuery)) return true
  // Match declaration name
  if (declaration.name?.toLowerCase().includes(lowerQuery)) return true
  // Match localized label
  const label = renderI18nObject(declaration.label, locale)
  if (label?.toLowerCase().includes(lowerQuery)) return true
  // Match localized description
  const description = renderI18nObject(declaration.description, locale)
  if (description?.toLowerCase().includes(lowerQuery)) return true
  return false
}

type PluginsPanelProps = {
  canInstall?: boolean
  canDeletePlugin?: boolean
  canUpdatePlugin?: boolean
  contentInset?: PluginPageContentInset
  fixedCategory?: PluginCategoryEnum
  layout?: (parts: { body: ReactNode; toolbar: ReactNode }) => ReactNode
  onSwitchToMarketplace?: () => void
  toolbarAction?: ReactNode
}

const PluginsPanel = ({
  canInstall = true,
  canDeletePlugin = true,
  canUpdatePlugin = true,
  contentInset = 'default',
  fixedCategory,
  layout,
  onSwitchToMarketplace,
  toolbarAction,
}: PluginsPanelProps) => {
  const { t } = useTranslation(['plugin'])
  const locale = useGetLanguage()
  const filters = usePluginPageContext((v) => v.filters)
  const setFilters = usePluginPageContext((v) => v.setFilters)
  const isToolIntegrationPage = fixedCategory === PluginCategoryEnum.tool
  const isTriggerIntegrationPage = fixedCategory === PluginCategoryEnum.trigger
  const isAgentStrategyIntegrationPage = fixedCategory === PluginCategoryEnum.agent
  const isExtensionIntegrationPage = fixedCategory === PluginCategoryEnum.extension
  const hasEmbeddedMarketplace = isEmbeddedMarketplaceCategory(fixedCategory)
  const isIntegrationCategoryPage =
    isToolIntegrationPage ||
    isTriggerIntegrationPage ||
    isAgentStrategyIntegrationPage ||
    isExtensionIntegrationPage
  const supportsTagFilter = !fixedCategory || isToolIntegrationPage || isTriggerIntegrationPage
  const installedPluginFilters = useMemo(
    () =>
      isIntegrationCategoryPage
        ? {
            language: normalizePluginCategoryListLanguage(locale),
            query: filters.searchQuery,
            tags: supportsTagFilter ? filters.tags : [],
          }
        : undefined,
    [filters.searchQuery, filters.tags, isIntegrationCategoryPage, locale, supportsTagFilter],
  )
  const marketplace = useMarketplace()
  const {
    data: pluginList,
    isLoading: isPluginListLoading,
    isFetching,
    isLastPage,
    loadNextPage,
  } = useInstalledPluginList({
    category: fixedCategory,
    filters: installedPluginFilters,
    gcTime: isIntegrationCategoryPage ? INTEGRATION_PLUGIN_GC_TIME : undefined,
    pageSize: isIntegrationCategoryPage ? INTEGRATION_PLUGIN_PAGE_SIZE : 100,
    staleTime: isIntegrationCategoryPage ? INTEGRATION_PLUGIN_STALE_TIME : undefined,
  })
  const pluginListWithLatestVersion = usePluginsWithLatestVersion(pluginList?.plugins)
  const queryClient = useQueryClient()
  useRemoveFilteredInstalledPluginPageOnUnmount(
    isIntegrationCategoryPage ? fixedCategory : undefined,
    INTEGRATION_PLUGIN_PAGE_SIZE,
    installedPluginFilters,
  )
  const selectedItem = usePluginPageContext((v) => v.selectedItem)
  const setSelectedItem = usePluginPageContext((v) => v.setSelectedItem)
  const containerRef = useRef<HTMLDivElement>(null)
  const toolbarRef = useRef<HTMLDivElement>(null)
  const [uninstallDialog] = useState(() => createAlertDialogHandle<UninstallPluginDialogPayload>())
  const { refreshPluginList } = useRefreshPluginList()

  const filterTimeout = useTimeout()

  const handleFilterChange = (nextFilters: FilterState) => {
    filterTimeout.start(500, () => {
      setFilters(nextFilters)
    })
  }

  const categoryList = useMemo(() => {
    if (!fixedCategory) return pluginListWithLatestVersion

    return pluginListWithLatestVersion.filter(
      (plugin) => plugin.declaration.category === fixedCategory,
    )
  }, [fixedCategory, pluginListWithLatestVersion])

  const filteredList = useMemo(() => {
    const { categories, searchQuery, tags } = filters
    const filteredList = categoryList.filter((plugin) => {
      return (
        (fixedCategory ||
          categories.length === 0 ||
          categories.includes(plugin.declaration.category)) &&
        (!supportsTagFilter ||
          tags.length === 0 ||
          tags.some((tag) => plugin.declaration.tags.includes(tag))) &&
        matchesSearchQuery(plugin, searchQuery, locale)
      )
    })
    return filteredList
  }, [categoryList, fixedCategory, supportsTagFilter, filters, locale])
  const builtinTools = isToolIntegrationPage
    ? (pluginList?.builtin_tools ?? EMPTY_BUILTIN_TOOLS)
    : EMPTY_BUILTIN_TOOLS
  const filteredBuiltinTools = useMemo(() => {
    if (!isToolIntegrationPage) return []

    return filterBuiltinTools(builtinTools, filters.searchQuery, locale, filters.tags)
  }, [builtinTools, filters.searchQuery, filters.tags, isToolIntegrationPage, locale])
  const hasVisiblePlugins = (filteredList?.length ?? 0) > 0
  const hasVisibleBuiltinTools = filteredBuiltinTools.length > 0
  const isFilteringCategory =
    !!filters.searchQuery.trim() || (supportsTagFilter && filters.tags.length > 0)
  const isIntegrationCategorySearchEmpty =
    isIntegrationCategoryPage &&
    isSearchResultEmpty({
      hasActiveFilter: isFilteringCategory,
      isLoading: isPluginListLoading,
      resultCount: filteredList.length + filteredBuiltinTools.length,
      sourceCount: categoryList.length + builtinTools.length,
    })

  const currentPluginID = selectedItem?.type === 'plugin' ? selectedItem.id : undefined
  const currentBuiltinToolID = selectedItem?.type === 'builtinTool' ? selectedItem.id : undefined
  const currentPluginDetail = useMemo(
    () => pluginListWithLatestVersion.find((plugin) => plugin.plugin_id === currentPluginID),
    [currentPluginID, pluginListWithLatestVersion],
  )
  const currentBuiltinTool = useMemo(() => {
    return filteredBuiltinTools.find((collection) => collection.id === currentBuiltinToolID)
  }, [currentBuiltinToolID, filteredBuiltinTools])

  const handleDetailHide = () => setSelectedItem(undefined)
  const hasToolMarketplacePanel = marketplace !== null && isToolIntegrationPage
  const categoryMarketplace = marketplace && hasEmbeddedMarketplace ? fixedCategory : undefined
  const handleDeletePlugin = useCallback(
    (plugin: PluginDetail, item: HTMLDivElement | null) => {
      uninstallDialog.openWithPayload({
        installationId: plugin.installation_id,
        pluginName: plugin.declaration.name,
        category: plugin.declaration.category,
        adjacentFocusTargets: getAdjacentFocusTargets(item, (sibling) =>
          sibling instanceof HTMLButtonElement
            ? sibling
            : sibling.querySelector<HTMLButtonElement>('button'),
        ),
        deleted: false,
      })
    },
    [uninstallDialog],
  )
  const getUninstallFallbackFocus = useCallback(() => {
    if (hasToolMarketplacePanel || hasEmbeddedMarketplace)
      return containerRef.current ?? toolbarRef.current
    return toolbarRef.current
  }, [hasEmbeddedMarketplace, hasToolMarketplacePanel])
  const handleUninstalled = useCallback(
    (category: PluginCategoryEnum) => {
      void invalidateInstalledPluginList(queryClient, fixedCategory)
      refreshPluginList({ category })
    },
    [fixedCategory, queryClient, refreshPluginList],
  )
  const contentPaddingClassName = pluginPageContentInsetClassNames[contentInset]
  const contentFrameClassName = cn(
    pluginPageContentFrameClassNames[contentInset],
    contentPaddingClassName,
  )
  const scrollAreaLabel = isTriggerIntegrationPage
    ? t(($) => $['categorySingle.trigger'], { ns: 'plugin' })
    : isAgentStrategyIntegrationPage
      ? t(($) => $['categorySingle.agent'], { ns: 'plugin' })
      : isExtensionIntegrationPage
        ? t(($) => $['categorySingle.extension'], { ns: 'plugin' })
        : isToolIntegrationPage
          ? t(($) => $['categorySingle.tool'], { ns: 'plugin' })
          : undefined
  const resultTarget = isTriggerIntegrationPage
    ? STEP_BY_STEP_TOUR_TARGETS.integrationTriggerGrid
    : isAgentStrategyIntegrationPage
      ? STEP_BY_STEP_TOUR_TARGETS.integrationAgentStrategyEmpty
      : isExtensionIntegrationPage
        ? STEP_BY_STEP_TOUR_TARGETS.integrationExtensionGrid
        : undefined

  const toolbar = (
    <div
      ref={toolbarRef}
      tabIndex={-1}
      className={cn(
        'outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        layout
          ? 'flex w-full items-center bg-components-panel-bg'
          : [
              isIntegrationCategoryPage
                ? 'flex h-12 shrink-0 items-center bg-components-panel-bg py-2'
                : 'sticky top-0 z-10 flex flex-col items-start justify-center gap-3 self-stretch bg-components-panel-bg pt-1 pb-3',
              contentFrameClassName,
            ],
      )}
    >
      {!layout && !isIntegrationCategoryPage && (
        <div className="h-px self-stretch bg-divider-subtle"></div>
      )}
      <FilterManagement
        hideCategoryFilter={!!fixedCategory}
        hideTagFilter={!supportsTagFilter}
        onFilterChange={handleFilterChange}
        rightSlot={toolbarAction}
      />
    </div>
  )

  const body = (
    <>
      {isPluginListLoading && <PluginListSkeleton contentFrameClassName={contentFrameClassName} />}
      {!isPluginListLoading && (
        <>
          {hasVisiblePlugins ||
          hasVisibleBuiltinTools ||
          hasToolMarketplacePanel ||
          hasEmbeddedMarketplace ? (
            <PluginsPanelResults
              autoLoadNextPage={isIntegrationCategoryPage}
              containerRef={containerRef}
              contentFrameClassName={contentFrameClassName}
              contentInset={contentInset}
              currentBuiltinToolID={currentBuiltinToolID}
              firstBuiltinToolTarget={
                isToolIntegrationPage
                  ? STEP_BY_STEP_TOUR_TARGETS.integrationToolPluginFirstCard
                  : undefined
              }
              firstPluginTarget={
                isToolIntegrationPage
                  ? STEP_BY_STEP_TOUR_TARGETS.integrationToolPluginFirstCard
                  : resultTarget
              }
              filteredBuiltinTools={filteredBuiltinTools}
              filteredList={filteredList}
              hasToolMarketplacePanel={hasToolMarketplacePanel}
              marketplace={marketplace}
              hasVisibleBuiltinTools={hasVisibleBuiltinTools}
              hasVisiblePlugins={hasVisiblePlugins}
              hasEmbeddedMarketplace={hasEmbeddedMarketplace}
              isFetching={isFetching}
              isLastPage={isLastPage}
              keywords={filters.searchQuery}
              loadNextPage={loadNextPage}
              onDeletePlugin={handleDeletePlugin}
              scrollAreaLabel={scrollAreaLabel}
              onSelectBuiltinTool={(id) => setSelectedItem({ type: 'builtinTool', id })}
              tagFilterValue={filters.tags}
              canDeletePlugin={canDeletePlugin}
              canUpdatePlugin={canUpdatePlugin}
              categoryEmptyState={hasEmbeddedMarketplace ? fixedCategory : undefined}
              categoryMarketplace={categoryMarketplace}
              showCategoryEmptyState={
                hasEmbeddedMarketplace &&
                !isFilteringCategory &&
                !hasVisiblePlugins &&
                !hasVisibleBuiltinTools
              }
            />
          ) : isIntegrationCategorySearchEmpty ? (
            <div className={cn('min-h-0 grow bg-components-panel-bg', contentFrameClassName)} />
          ) : (
            <Empty
              canInstall={canInstall}
              contentInset={contentInset}
              onSwitchToMarketplace={onSwitchToMarketplace}
              installContextCategory={fixedCategory}
            />
          )}
        </>
      )}
    </>
  )

  return (
    <>
      {layout ? (
        layout({ body, toolbar })
      ) : (
        <>
          {toolbar}
          {body}
        </>
      )}
      <PluginDetailPanel
        detail={currentPluginDetail}
        onUpdate={() => {
          void invalidateInstalledPluginList(queryClient, fixedCategory)
        }}
        onHide={handleDetailHide}
        canDeletePlugin={canDeletePlugin}
        canUpdatePlugin={canUpdatePlugin}
      />
      {currentBuiltinTool && !currentBuiltinTool.plugin_id && (
        <ProviderDetail
          collection={currentBuiltinTool}
          onHide={handleDetailHide}
          onRefreshData={() => {
            void invalidateInstalledPluginList(queryClient)
          }}
        />
      )}
      <UninstallPluginDialog
        handle={uninstallDialog}
        getFallbackFocus={getUninstallFallbackFocus}
        onUninstalled={handleUninstalled}
      />
    </>
  )
}

export default PluginsPanel
