import type { ToolCollectionNeeds } from '../utils/tool-provider'
import { useQuery } from '@tanstack/react-query'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { consoleQuery } from '@/service/console'

export const useToolCollections = (needs: ToolCollectionNeeds) => {
  const { data: buildInTools, isError: buildInToolsError } = useQuery(
    consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
      enabled: needs.buildIn,
      select: selectToolsWithProvider,
    }),
  )
  const { data: customTools, isError: customToolsError } = useQuery(
    consoleQuery.workspaces.current.tools.api.get.queryOptions({
      enabled: needs.custom,
      select: selectToolsWithProvider,
    }),
  )
  const { data: workflowTools, isError: workflowToolsError } = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      enabled: needs.workflow,
      select: selectToolsWithProvider,
    }),
  )
  const { data: mcpTools, isError: mcpToolsError } = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({
      enabled: needs.mcp,
      select: selectToolsWithProvider,
    }),
  )

  return {
    buildInTools,
    customTools,
    workflowTools,
    mcpTools,
    buildInToolsError,
    customToolsError,
    workflowToolsError,
    mcpToolsError,
  }
}
