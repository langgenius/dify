import type { ToolProviderListResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import { zToolProviderListResponse } from '@dify/contracts/api/console/workspaces/zod.gen'
import { consoleQuery } from '@/service/console'

/** Cached provider metadata for tests whose subject is its consumer, not fetching. */
export function seedToolProviders(
  queryClient: QueryClient,
  providers: {
    builtInTools?: ToolProviderListResponse
    customTools?: ToolProviderListResponse
    workflowTools?: ToolProviderListResponse
    mcpTools?: ToolProviderListResponse
  },
) {
  const tools = consoleQuery.workspaces.current.tools
  if (providers.builtInTools !== undefined)
    queryClient.setQueryData(
      tools.builtin.get.queryKey(),
      zToolProviderListResponse.parse(providers.builtInTools),
    )
  if (providers.customTools !== undefined)
    queryClient.setQueryData(
      tools.api.get.queryKey(),
      zToolProviderListResponse.parse(providers.customTools),
    )
  if (providers.workflowTools !== undefined)
    queryClient.setQueryData(
      tools.workflow.get.queryKey(),
      zToolProviderListResponse.parse(providers.workflowTools),
    )
  if (providers.mcpTools !== undefined)
    queryClient.setQueryData(
      tools.mcp.get.queryKey(),
      zToolProviderListResponse.parse(providers.mcpTools),
    )
}
