import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import type { PluginCategoryEnum, PluginDetail, UpdatePluginPayload } from '../types'
import type { PluginPageCategory } from './category-marketplace'
import type { FilterState } from './filter-management'
import type { UninstallPluginDialogPayload } from './uninstall-plugin-dialog'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { useQueryClient } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useMemo, useRef, useState } from 'react'
import { isSearchResultEmpty } from '@/app/components/base/search-input/search-state'
import useRefreshPluginList from '@/app/components/plugins/install-plugin/hooks/use-refresh-plugin-list'
import PluginDetailPanel from '@/app/components/plugins/plugin-detail-panel'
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
import { usePluginAccess } from '../plugin-access'
import Empty from './empty'
import FilterManagement from './filter-management'
import PluginsPanelResults from './plugins-panel-results'
import { EMPTY_BUILTIN_TOOLS, filterBuiltinTools } from './plugins-panel-utils'
import { UninstallPluginDialog } from './uninstall-plugin-dialog'

const PAGE_SIZE = 30
const LIST_STALE_TIME = 5 * 60 * 1000
const LIST_GC_TIME = 10 * 60 * 1000
const FILTER_DEBOUNCE_MS = 500

type Selection = { type: 'builtinTool' | 'plugin'; id: string }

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
  category: PluginPageCategory
  githubDialog: DialogHandle<UpdatePluginPayload>
  layout: (parts: { body: ReactNode; toolbar: ReactNode }) => ReactNode
  localPackageDialog: DialogHandle<File>
  toolbarAction?: ReactNode
}

const PluginsPanel = ({
  category,
  githubDialog,
  layout,
  localPackageDialog,
  toolbarAction,
}: PluginsPanelProps) => {
  const locale = useGetLanguage()
  const marketplace = useMarketplace()
  const queryClient = useQueryClient()
  const { canDelete, canInstall } = usePluginAccess()
  const { refreshPluginList } = useRefreshPluginList()
  const containerRef = useRef<HTMLDivElement>(null)
  const toolbarRef = useRef<HTMLDivElement>(null)
  const [uninstallDialog] = useState(() => createAlertDialogHandle<UninstallPluginDialogPayload>())
  const [selection, setSelection] = useState<Selection>()
  const [filters, setFilters] = useState<FilterState>({ tags: [], searchQuery: '' })
  const debouncedFilters = useDebouncedValue(filters, FILTER_DEBOUNCE_MS)
  const appliedFilters = useMemo(
    () => ({ ...debouncedFilters, searchQuery: debouncedFilters.searchQuery.trim() }),
    [debouncedFilters],
  )
  const { searchQuery, tags } = appliedFilters
  const requestFilters = useMemo(
    () => ({ language: normalizePluginCategoryListLanguage(locale), query: searchQuery, tags }),
    [locale, searchQuery, tags],
  )
  const list = useInstalledPluginList({
    category,
    filters: requestFilters,
    gcTime: LIST_GC_TIME,
    pageSize: PAGE_SIZE,
    staleTime: LIST_STALE_TIME,
  })
  useRemoveFilteredInstalledPluginPageOnUnmount(category, PAGE_SIZE, requestFilters)
  const installedPlugins = usePluginsWithLatestVersion(list.data?.plugins)

  // The previous result stays on screen as it was until the one for the new filters arrives.
  const [listFilters, setListFilters] = useState(appliedFilters)
  if (!list.isPlaceholderData && listFilters !== appliedFilters) setListFilters(appliedFilters)

  const categoryPlugins = installedPlugins.filter(
    (plugin) => plugin.declaration.category === category,
  )
  const plugins = categoryPlugins.filter(
    (plugin) =>
      (listFilters.tags.length === 0 ||
        listFilters.tags.some((tag) => plugin.declaration.tags.includes(tag))) &&
      matchesSearchQuery(plugin, listFilters.searchQuery, locale),
  )
  const categoryBuiltinTools =
    category === 'tool' ? (list.data?.builtin_tools ?? EMPTY_BUILTIN_TOOLS) : EMPTY_BUILTIN_TOOLS
  const builtinTools = filterBuiltinTools(
    categoryBuiltinTools,
    listFilters.searchQuery,
    locale,
    listFilters.tags,
  )
  const resultCount = plugins.length + builtinTools.length
  const isListPending = list.isPending || (list.isPlaceholderData && resultCount === 0)
  const isFiltering = !!searchQuery || tags.length > 0
  const isSearchEmpty = isSearchResultEmpty({
    hasActiveFilter: isFiltering,
    isLoading: isListPending,
    resultCount,
    sourceCount: categoryPlugins.length + categoryBuiltinTools.length,
  })
  const hasMarketplaceSection = category !== 'tool' || marketplace !== null

  const selectedPluginId = selection?.type === 'plugin' ? selection.id : undefined
  const selectedBuiltinToolId = selection?.type === 'builtinTool' ? selection.id : undefined
  const selectedPlugin = installedPlugins.find((plugin) => plugin.plugin_id === selectedPluginId)
  const selectedBuiltinTool = builtinTools.find((tool) => tool.id === selectedBuiltinToolId)

  const openUninstallDialog = (plugin: PluginDetail, item: HTMLDivElement | null) => {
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
  }

  return (
    <>
      {layout({
        toolbar: (
          <div
            ref={toolbarRef}
            tabIndex={-1}
            className="flex w-full items-center bg-components-panel-bg outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          >
            <FilterManagement
              filters={filters}
              hideTagFilter={category !== 'tool' && category !== 'trigger'}
              onFiltersChange={setFilters}
              rightSlot={toolbarAction}
            />
          </div>
        ),
        body:
          isListPending || list.isLoadingError || resultCount > 0 || hasMarketplaceSection ? (
            <PluginsPanelResults
              builtinTools={builtinTools}
              category={category}
              containerRef={containerRef}
              hasLoadError={list.isLoadingError}
              hasNextPage={!list.isLastPage}
              hasNextPageError={list.isFetchNextPageError}
              isFetching={list.isFetching}
              isFetchingNextPage={list.isFetchingNextPage}
              isFiltering={isFiltering}
              isListPending={isListPending}
              isPlaceholderData={list.isPlaceholderData}
              keywords={searchQuery}
              loadNextPage={list.loadNextPage}
              marketplace={marketplace}
              onDeletePlugin={openUninstallDialog}
              onRetry={list.refetch}
              onSelectBuiltinTool={(id) => setSelection({ type: 'builtinTool', id })}
              onSelectPlugin={(id) => setSelection({ type: 'plugin', id })}
              plugins={plugins}
              selectedBuiltinToolId={selectedBuiltinToolId}
              selectedPluginId={selectedPluginId}
              tags={tags}
            />
          ) : isSearchEmpty ? (
            <div className="mx-auto box-border min-h-0 w-full max-w-[1600px] grow bg-components-panel-bg px-6" />
          ) : (
            <Empty
              githubDialog={githubDialog}
              isFiltering={isFiltering}
              localPackageDialog={localPackageDialog}
            />
          ),
      })}
      <PluginDetailPanel
        detail={selectedPlugin}
        onUpdate={() => {
          void invalidateInstalledPluginList(queryClient, category)
        }}
        onHide={() => setSelection(undefined)}
        canDeletePlugin={canDelete}
        canUpdatePlugin={canInstall}
      />
      <ProviderDetail
        collection={
          selectedBuiltinTool && !selectedBuiltinTool.plugin_id ? selectedBuiltinTool : undefined
        }
        onHide={() => setSelection(undefined)}
        onRefreshData={() => {
          void invalidateInstalledPluginList(queryClient)
        }}
      />
      <UninstallPluginDialog
        handle={uninstallDialog}
        getFallbackFocus={() =>
          hasMarketplaceSection ? (containerRef.current ?? toolbarRef.current) : toolbarRef.current
        }
        onUninstalled={(uninstalledCategory: PluginCategoryEnum) => {
          void invalidateInstalledPluginList(queryClient, category)
          refreshPluginList({ category: uninstalledCategory })
        }}
      />
    </>
  )
}

export default PluginsPanel
