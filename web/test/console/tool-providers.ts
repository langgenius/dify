import type { ToolProviderListResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import { zToolProviderListResponse } from '@dify/contracts/api/console/workspaces/zod.gen'
import { consoleQueryKey } from './operation-hooks'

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
  if (providers.builtInTools !== undefined)
    queryClient.setQueryData(
      consoleQueryKey('workspaces.current.tools.builtin.get'),
      zToolProviderListResponse.parse(providers.builtInTools),
    )
  if (providers.customTools !== undefined)
    queryClient.setQueryData(
      consoleQueryKey('workspaces.current.tools.api.get'),
      zToolProviderListResponse.parse(providers.customTools),
    )
  if (providers.workflowTools !== undefined)
    queryClient.setQueryData(
      consoleQueryKey('workspaces.current.tools.workflow.get'),
      zToolProviderListResponse.parse(providers.workflowTools),
    )
  if (providers.mcpTools !== undefined)
    queryClient.setQueryData(
      consoleQueryKey('workspaces.current.tools.mcp.get'),
      zToolProviderListResponse.parse(providers.mcpTools),
    )
}
