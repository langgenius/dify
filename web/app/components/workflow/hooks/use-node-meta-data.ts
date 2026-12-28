import type { Node } from '@/app/components/workflow/types'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { CollectionType } from '@/app/components/tools/types'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { useStore } from '@/app/components/workflow/store/workflow'
import { BlockEnum } from '@/app/components/workflow/types'
import { getNodeCatalogType } from '@/app/components/workflow/utils/node'
import { useGetLanguage } from '@/context/language'
import { renderI18nObject } from '@/i18n/metadata'
import { consoleQuery } from '@/service/console'
import { matchesProviderReference } from '@/utils/provider-reference'
import { matchDataSource } from '../utils/plugin-install-check'
import { getNeededToolCollections } from '../utils/tool-provider'
import { useNodesMetaData } from './use-nodes-meta-data'

export const useNodeMetaData = (node: Node) => {
  const language = useGetLanguage()
  const { data } = node
  const toolNeeds =
    data.type === BlockEnum.Tool
      ? getNeededToolCollections(data.provider_type)
      : { buildIn: false, custom: false, workflow: false, mcp: false }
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
  const dataSourceList = useStore((s) => s.dataSourceList)
  const availableNodesMetaData = useNodesMetaData()
  const nodeMetaData = availableNodesMetaData.nodesMap?.[getNodeCatalogType(data)]
  const author = useMemo(() => {
    if (data.type === BlockEnum.DataSource)
      return matchDataSource(dataSourceList ?? [], data)?.declaration.identity.author

    if (data.type === BlockEnum.Tool) {
      if (data.provider_type === CollectionType.builtIn)
        return buildInTools?.find((toolWithProvider) =>
          matchesProviderReference(toolWithProvider, data.provider_id),
        )?.author
      if (data.provider_type === CollectionType.workflow)
        return workflowTools?.find((toolWithProvider) =>
          matchesProviderReference(toolWithProvider, data.provider_id),
        )?.author
      return customTools?.find((toolWithProvider) =>
        matchesProviderReference(toolWithProvider, data.provider_id),
      )?.author
    }
    return nodeMetaData?.metaData.author
  }, [data, buildInTools, customTools, workflowTools, nodeMetaData, dataSourceList])

  const description = useMemo(() => {
    if (data.type === BlockEnum.DataSource)
      return renderI18nObject(
        matchDataSource(dataSourceList ?? [], data)?.declaration.identity.description,
        language,
      )
    if (data.type === BlockEnum.Tool) {
      if (data.provider_type === CollectionType.builtIn)
        return buildInTools?.find((toolWithProvider) =>
          matchesProviderReference(toolWithProvider, data.provider_id),
        )?.description[language]
      if (data.provider_type === CollectionType.workflow)
        return workflowTools?.find((toolWithProvider) =>
          matchesProviderReference(toolWithProvider, data.provider_id),
        )?.description[language]
      return customTools?.find((toolWithProvider) =>
        matchesProviderReference(toolWithProvider, data.provider_id),
      )?.description[language]
    }
    return nodeMetaData?.metaData.description
  }, [data, buildInTools, customTools, workflowTools, nodeMetaData, dataSourceList, language])

  return useMemo(() => {
    return {
      ...nodeMetaData?.metaData,
      author,
      description,
    }
  }, [author, nodeMetaData, description])
}
