import type { RagPipelineDatasourceProviderResponse } from '@dify/contracts/api/console/rag/types.gen'
import type { TriggerWithProvider } from '../block-selector/types'
import type { DataSourceNodeType } from '../nodes/data-source/types'
import type { ToolNodeType } from '../nodes/tool/types'
import type { PluginTriggerNodeType } from '../nodes/trigger-plugin/types'
import type { Node } from '../types'
import type { ToolIconSources } from '../utils/tool-icon-sources'
import type { ToolProviderCollections } from '../utils/tool-provider'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { resolveDatasourceIcon } from '@/app/components/rag-pipeline/utils/datasource-icon'
import { useResolvedTheme } from '@/features/theme/hooks'
import { allTriggerPluginsQueryOptions } from '@/service/trigger-queries'
import { canFindTool } from '@/utils'
import { useStore } from '../store/workflow'
import { BlockEnum } from '../types'
import { matchDataSource } from '../utils/plugin-install-check'
import { findToolProvider, getToolProviders } from '../utils/tool-provider'
import { useDeferredCatalogEnabled } from './use-deferred-catalog-enabled'
import { useToolCollections } from './use-tool-collections'

const isTriggerPluginNode = (data: Node['data']): data is PluginTriggerNodeType =>
  data.type === BlockEnum.TriggerPlugin

const isToolNode = (data: Node['data']): data is ToolNodeType => data.type === BlockEnum.Tool

const isDataSourceNode = (data: Node['data']): data is DataSourceNodeType =>
  data.type === BlockEnum.DataSource

const resolveIconByTheme = (theme: string | undefined, sources: ToolIconSources) =>
  theme === 'dark' ? sources.toolIconDark || sources.toolIcon : sources.toolIcon

const findTriggerPlugin = (
  identifiers: (string | undefined)[],
  triggers: TriggerWithProvider[] | undefined,
) => {
  for (const identifier of identifiers) {
    if (!identifier) continue
    const matched = triggers?.find(
      (trigger) => trigger.id === identifier || canFindTool(trigger.id, identifier),
    )
    if (matched) return matched
  }
  return undefined
}

type NodeIconOptions = {
  data?: Node['data']
  collections: ToolProviderCollections
  dataSourceList?: RagPipelineDatasourceProviderResponse[]
  triggerPlugins?: TriggerWithProvider[]
}

const findNodeIconSources = ({
  data,
  collections,
  dataSourceList,
  triggerPlugins,
}: NodeIconOptions): ToolIconSources => {
  if (data && isTriggerPluginNode(data)) {
    const trigger = findTriggerPlugin(
      [data.plugin_id, data.provider_id, data.provider_name],
      triggerPlugins,
    )
    return { toolIcon: trigger?.icon, toolIconDark: trigger?.icon_dark }
  }
  if (data && isToolNode(data)) {
    const provider = findToolProvider(getToolProviders(data.provider_type, collections), data)
    return {
      toolProviderType: provider?.type ?? data.provider_type,
      toolIcon: provider?.icon || data.provider_icon,
      toolIconDark: provider?.icon_dark || (provider?.icon ? undefined : data.provider_icon_dark),
    }
  }
  if (data && isDataSourceNode(data)) {
    const provider = matchDataSource(dataSourceList ?? [], data)
    return {
      toolIcon: provider ? resolveDatasourceIcon(provider.declaration.identity.icon) : undefined,
    }
  }
  return { toolIcon: undefined }
}

export const findNodeIcon = (options: NodeIconOptions & { theme?: string }) =>
  resolveIconByTheme(options.theme, findNodeIconSources(options))

export const useToolIconSources = (data?: Node['data']) => {
  const catalogsReady = useDeferredCatalogEnabled()
  const { buildInTools, customTools, workflowTools, mcpTools } = useToolCollections(catalogsReady)
  const dataSourceList = useStore((s) => s.dataSourceList)
  const { data: triggerPlugins } = useQuery(allTriggerPluginsQueryOptions(catalogsReady))
  return useMemo(
    () =>
      findNodeIconSources({
        data,
        collections: { buildInTools, customTools, workflowTools, mcpTools },
        dataSourceList,
        triggerPlugins,
      }),
    [data, buildInTools, customTools, workflowTools, mcpTools, dataSourceList, triggerPlugins],
  )
}

export const useToolIcon = (data?: Node['data']) => {
  const sources = useToolIconSources(data)
  return resolveIconByTheme(useResolvedTheme(), sources) || ''
}

export const useGetToolIconSources = () => {
  const catalogsReady = useDeferredCatalogEnabled()
  const { buildInTools, customTools, workflowTools, mcpTools } = useToolCollections(catalogsReady)
  const { data: triggerPlugins } = useQuery(allTriggerPluginsQueryOptions(catalogsReady))
  const storeBuiltInTools = useStore((s) => s.buildInTools)
  const storeCustomTools = useStore((s) => s.customTools)
  const storeWorkflowTools = useStore((s) => s.workflowTools)
  const storeMcpTools = useStore((s) => s.mcpTools)
  const dataSourceList = useStore((s) => s.dataSourceList)

  const getToolIconSources = (data: Node['data']) =>
    findNodeIconSources({
      data,
      collections: {
        buildInTools: storeBuiltInTools ?? buildInTools,
        customTools: storeCustomTools ?? customTools,
        workflowTools: storeWorkflowTools ?? workflowTools,
        mcpTools: storeMcpTools ?? mcpTools,
      },
      dataSourceList,
      triggerPlugins,
    })

  return getToolIconSources
}
