import type { ToolCollectionNeeds } from '../utils/tool-provider'
import { useQuery } from '@tanstack/react-query'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { consoleQuery } from '@/service/console'

export const useToolCollections = (needs: ToolCollectionNeeds) => {
  const buildInQuery = useQuery(
    consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
      enabled: needs.buildIn,
      select: selectToolsWithProvider,
    }),
  )
  const customQuery = useQuery(
    consoleQuery.workspaces.current.tools.api.get.queryOptions({
      enabled: needs.custom,
      select: selectToolsWithProvider,
    }),
  )
  const workflowQuery = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      enabled: needs.workflow,
      select: selectToolsWithProvider,
    }),
  )
  const mcpQuery = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({
      enabled: needs.mcp,
      select: selectToolsWithProvider,
    }),
  )

  const isToolsPending =
    (needs.buildIn && buildInQuery.data === undefined && buildInQuery.isPending) ||
    (needs.custom && customQuery.data === undefined && customQuery.isPending) ||
    (needs.workflow && workflowQuery.data === undefined && workflowQuery.isPending) ||
    (needs.mcp && mcpQuery.data === undefined && mcpQuery.isPending)

  return {
    buildInTools: buildInQuery.data,
    customTools: customQuery.data,
    workflowTools: workflowQuery.data,
    mcpTools: mcpQuery.data,
    buildInToolsError: buildInQuery.isError,
    customToolsError: customQuery.isError,
    workflowToolsError: workflowQuery.isError,
    mcpToolsError: mcpQuery.isError,
    isToolsPending,
  }
}
