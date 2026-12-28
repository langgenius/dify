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
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { useResolvedTheme } from '@/features/theme/hooks'
import { consoleQuery } from '@/service/console'
import { allTriggerPluginsQueryOptions } from '@/service/trigger-queries'
import { canFindTool } from '@/utils'
import { useStore } from '../store/workflow'
import { BlockEnum } from '../types'
import { matchDataSource } from '../utils/plugin-install-check'
import {
  findToolProvider,
  getNeededToolCollections,
  getToolProviders,
} from '../utils/tool-provider'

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
  const toolNeeds =
    data && isToolNode(data)
      ? getNeededToolCollections(data.provider_type)
      : { buildIn: false, custom: false, workflow: false, mcp: false }
  const isTriggerPlugin = Boolean(data && isTriggerPluginNode(data))
  const { data: buildInTools } = useQuery(
    consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
      enabled: toolNeeds.buildIn,
      select: selectToolsWithProvider,
    }),
  )
  const { data: customTools } = useQuery(
    consoleQuery.workspaces.current.tools.api.get.queryOptions({
      enabled: toolNeeds.custom,
      select: selectToolsWithProvider,
    }),
  )
  const { data: workflowTools } = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      enabled: toolNeeds.workflow,
      select: selectToolsWithProvider,
    }),
  )
  const { data: mcpTools } = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({
      enabled: toolNeeds.mcp,
      select: selectToolsWithProvider,
    }),
  )
  const dataSourceList = useStore((s) => s.dataSourceList)
  const { data: triggerPlugins } = useQuery(allTriggerPluginsQueryOptions(isTriggerPlugin))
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

type ToolIconQueryOptions = {
  buildIn?: boolean
  custom?: boolean
  workflow?: boolean
  mcp?: boolean
  triggers?: boolean
}

export const useGetToolIconSources = (options: ToolIconQueryOptions = {}) => {
  const { buildIn = true, custom = true, workflow = true, mcp = true, triggers = true } = options
  const { data: buildInTools } = useQuery(
    consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
      enabled: buildIn,
      select: selectToolsWithProvider,
    }),
  )
  const { data: customTools } = useQuery(
    consoleQuery.workspaces.current.tools.api.get.queryOptions({
      enabled: custom,
      select: selectToolsWithProvider,
    }),
  )
  const { data: workflowTools } = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      enabled: workflow,
      select: selectToolsWithProvider,
    }),
  )
  const { data: mcpTools } = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({
      enabled: mcp,
      select: selectToolsWithProvider,
    }),
  )
  const { data: triggerPlugins } = useQuery(allTriggerPluginsQueryOptions(triggers))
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
