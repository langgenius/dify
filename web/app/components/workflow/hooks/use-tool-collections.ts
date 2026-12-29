import type { ToolCollectionNeeds } from '../utils/tool-provider'
import { useQuery } from '@tanstack/react-query'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { consoleQuery } from '@/service/console'

const isToolQueryLoading = (
  required: boolean,
  query: { data: unknown; isPending: boolean; isFetching: boolean },
) => required && query.data === undefined && (query.isPending || query.isFetching)

const isToolQueryError = (
  required: boolean,
  query: { data: unknown; isFetching: boolean; isError: boolean },
) => required && query.data === undefined && !query.isFetching && query.isError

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
    isToolQueryLoading(needs.buildIn, buildInQuery) ||
    isToolQueryLoading(needs.custom, customQuery) ||
    isToolQueryLoading(needs.workflow, workflowQuery) ||
    isToolQueryLoading(needs.mcp, mcpQuery)

  const isToolsError =
    isToolQueryError(needs.buildIn, buildInQuery) ||
    isToolQueryError(needs.custom, customQuery) ||
    isToolQueryError(needs.workflow, workflowQuery) ||
    isToolQueryError(needs.mcp, mcpQuery)

  const refetchTools = () => {
    if (needs.buildIn && buildInQuery.isError) void buildInQuery.refetch()
    if (needs.custom && customQuery.isError) void customQuery.refetch()
    if (needs.workflow && workflowQuery.isError) void workflowQuery.refetch()
    if (needs.mcp && mcpQuery.isError) void mcpQuery.refetch()
  }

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
    isToolsError,
    refetchTools,
  }
}
