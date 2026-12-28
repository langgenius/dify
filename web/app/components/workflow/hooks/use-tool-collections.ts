import type { ToolCollectionNeeds } from '../utils/tool-provider'
import { useQuery } from '@tanstack/react-query'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { consoleQuery } from '@/service/console'

const isToolQueryUnready = (
  required: boolean,
  query: { isPending: boolean; isFetching: boolean; isError: boolean },
) => required && (query.isPending || query.isFetching || query.isError)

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
    isToolQueryUnready(needs.buildIn, buildInQuery) ||
    isToolQueryUnready(needs.custom, customQuery) ||
    isToolQueryUnready(needs.workflow, workflowQuery) ||
    isToolQueryUnready(needs.mcp, mcpQuery)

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
