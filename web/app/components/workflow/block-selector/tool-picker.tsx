'use client'
import type { PopoverContentProps } from '@langgenius/dify-ui/popover'
import type { ReactElement } from 'react'
import type { ToolDefaultValue, ToolValue } from './types'
import type { CustomCollectionBackend } from '@/app/components/tools/types'
import type { BlockEnum } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { lazy, Suspense, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PluginSearchInput } from '@/app/components/plugins/plugin-search-input'
import EditCustomToolModal from '@/app/components/tools/edit-custom-collection-modal'
import { useCanManageTools } from '@/app/components/tools/hooks/use-tool-permissions'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { toCustomCollectionCreateBody } from '@/app/components/tools/utils/request-body'
import { reportRequestError } from '@/app/query-error-toast'
import { useMarketplace } from '@/features/marketplace/client'
import { consoleQuery } from '@/service/console'
import { marketplaceCollectionPluginsQueryOptions } from '@/service/plugin-list-queries'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { ToolBrowserSkeleton } from './tool-browser-skeleton'

const ToolBrowser = lazy(() => import('./tool-browser'))

type Props = Pick<PopoverContentProps, 'side' | 'align' | 'sideOffset'> & {
  disabled: boolean
  trigger: ReactElement
  isShow: boolean
  onShowChange: (isShow: boolean) => void
} & ToolPickerContentProps

export type ToolPickerContentProps = {
  focusSearchOnMount?: boolean
  panelClassName?: string
  onSelect: (tool: ToolDefaultValue) => void
  onSelectMultiple: (tools: ToolDefaultValue[]) => void
  supportAddCustomTool?: boolean
  scope?: ToolPickerScope
  selectedTools?: ToolValue[]
}

export type ToolPickerScope = 'all' | 'plugins' | 'custom' | 'workflow'

export function ToolPickerContent({
  focusSearchOnMount = false,
  onSelect,
  onSelectMultiple,
  supportAddCustomTool,
  scope = 'all',
  selectedTools,
  panelClassName,
}: ToolPickerContentProps) {
  const { t } = useTranslation(['common', 'plugin', 'tools'])
  const [searchText, setSearchText] = useState('')
  const [tags, setTags] = useState<string[]>([])
  const canManageTools = useCanManageTools()

  const enable_marketplace = useMarketplace() !== null
  const { data: buildInTools } = useQuery(
    consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
      select: selectToolsWithProvider,
    }),
  )
  const installedPluginIds = useMemo(
    () => new Set(buildInTools?.map((provider) => provider.plugin_id || provider.id)),
    [buildInTools],
  )
  const shouldFetchCustomTools = scope !== 'plugins' && scope !== 'workflow'
  const { data: customTools } = useQuery(
    consoleQuery.workspaces.current.tools.api.get.queryOptions({
      enabled: shouldFetchCustomTools,
      select: selectToolsWithProvider,
    }),
  )
  const queryClient = useQueryClient()
  const shouldFetchWorkflowTools = scope !== 'plugins' && scope !== 'custom'
  const { data: workflowTools } = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      enabled: shouldFetchWorkflowTools,
      select: selectToolsWithProvider,
    }),
  )
  const { data: mcpTools } = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({ select: selectToolsWithProvider }),
  )

  const { data: featuredPlugins = [], isLoading: isFeaturedLoading } = useQuery(
    marketplaceCollectionPluginsQueryOptions({
      collection: '__recommended-plugins-tools',
      enabled: enable_marketplace,
    }),
  )

  const { builtinToolList, customToolList, workflowToolList } = useMemo(() => {
    if (scope === 'plugins') {
      return {
        builtinToolList: buildInTools,
        customToolList: [],
        workflowToolList: [],
      }
    }
    if (scope === 'custom') {
      return {
        builtinToolList: [],
        customToolList: customTools,
        workflowToolList: [],
      }
    }
    if (scope === 'workflow') {
      return {
        builtinToolList: [],
        customToolList: [],
        workflowToolList: workflowTools,
      }
    }
    return {
      builtinToolList: buildInTools,
      customToolList: customTools,
      workflowToolList: workflowTools,
    }
  }, [scope, buildInTools, customTools, workflowTools])

  const showFeatured = scope === 'all' && enable_marketplace
  const toolCount = [builtinToolList, customToolList, workflowToolList, mcpTools].flatMap(
    (providers) => providers?.filter(({ tools }) => tools.length > 0) ?? [],
  ).length

  const handleSelect = (_type: BlockEnum, tool?: ToolDefaultValue) => {
    onSelect(tool!)
  }

  const handleSelectMultiple = (_type: BlockEnum, tools: ToolDefaultValue[]) => {
    onSelectMultiple(tools)
  }

  const [isShowEditCollectionToolModal, setIsShowEditCollectionToolModal] = useState(false)
  const { mutateAsync: createCustomCollection } = useMutation(
    consoleQuery.workspaces.current.toolProvider.api.add.post.mutationOptions(),
  )

  const doCreateCustomToolCollection = async (data: CustomCollectionBackend) => {
    if (!canManageTools) return

    try {
      await createCustomCollection({ body: toCustomCollectionCreateBody(data) })
    } catch (error) {
      reportRequestError(error)
      return
    }
    setIsShowEditCollectionToolModal(false)
  }

  return (
    <>
      {canManageTools && (
        <EditCustomToolModal
          open={isShowEditCollectionToolModal}
          payload={null}
          onHide={() => setIsShowEditCollectionToolModal(false)}
          onAdd={doCreateCustomToolCollection}
        />
      )}
      <div
        className={cn(
          'relative min-h-20 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg backdrop-blur-xs',
          panelClassName,
        )}
      >
        <div className="flex items-center gap-2 p-2 pb-1">
          <PluginSearchInput
            value={searchText}
            onValueChange={setSearchText}
            tags={tags}
            onTagsChange={setTags}
            placeholder={t(($) => $.searchTools, { ns: 'plugin' })}
            // The picker replaces the focused menu item inside an already-open popover.
            // Focusing search keeps keyboard users in the same add-tool workflow.
            /* oxlint-disable-next-line jsx-a11y/no-autofocus -- The picker replaces the focused menu item in an open popover. */
            autoFocus={focusSearchOnMount}
            className="flex-1"
          />
          {supportAddCustomTool && canManageTools && (
            <IconButton
              variant="primary"
              size="md"
              aria-label={t(($) => $['addToolModal.custom.tip'], { ns: 'tools' })}
              className="shrink-0 rounded-full"
              onClick={() => setIsShowEditCollectionToolModal(true)}
            >
              <span className="i-ri-add-line size-4" aria-hidden />
            </IconButton>
          )}
        </div>
        <Suspense
          fallback={
            <ToolBrowserSkeleton
              className="mt-1"
              toolCount={showFeatured ? undefined : toolCount}
            />
          }
        >
          <ToolBrowser
            className="mt-1"
            toolContentClassName="max-w-full"
            tags={tags}
            searchText={searchText}
            onSelect={handleSelect}
            onSelectMultiple={handleSelectMultiple}
            buildInTools={builtinToolList || []}
            installedPluginIds={installedPluginIds}
            customTools={customToolList || []}
            workflowTools={workflowToolList || []}
            mcpTools={mcpTools || []}
            selectedTools={selectedTools}
            onTagsChange={setTags}
            featuredPlugins={featuredPlugins}
            featuredLoading={isFeaturedLoading}
            showFeatured={showFeatured}
            onFeaturedInstallSuccess={async () => {
              const tools = consoleQuery.workspaces.current.tools
              await invalidateQueryKeys(queryClient, [
                tools.builtin.get.queryKey(),
                tools.api.get.queryKey(),
                tools.workflow.get.queryKey(),
                tools.mcp.get.queryKey(),
              ])
            }}
          />
        </Suspense>
      </div>
    </>
  )
}

function ToolPicker({
  disabled,
  trigger,
  side = 'right',
  align = 'start',
  sideOffset = 0,
  isShow,
  onShowChange,
  ...contentProps
}: Props) {
  const { t } = useTranslation(['plugin'])
  const handleOpenChange = (nextOpen: boolean) => {
    if (nextOpen && disabled) return
    onShowChange(nextOpen)
  }
  return (
    <Popover open={isShow} onOpenChange={handleOpenChange}>
      <PopoverTrigger disabled={disabled} render={trigger} />

      <PopoverContent
        side={side}
        align={align}
        sideOffset={sideOffset}
        className="border-none bg-transparent shadow-none"
      >
        <PopoverTitle className="sr-only">
          {t(($) => $['detailPanel.toolSelector.title'], { ns: 'plugin' })}
        </PopoverTitle>
        <ToolPickerContent {...contentProps} />
      </PopoverContent>
    </Popover>
  )
}

export default ToolPicker
