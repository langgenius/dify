import type {
  AgentAppPagination,
  AgentAppPartial,
} from '@dify/contracts/api/console/agent/types.gen'
import type { InfiniteData, QueryClient } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'

/**
 * Looks up a roster summary from TanStack Query's cache for display-only identity presentation
 * while `agent.byAgentId.get` is pending. Never use this for permissions or access decisions.
 */
export function findCachedRosterAgent(
  queryClient: QueryClient,
  agentId: string,
): AgentAppPartial | undefined {
  for (const [, list] of queryClient.getQueriesData<InfiniteData<AgentAppPagination>>({
    queryKey: consoleQuery.agent.get.key({ type: 'infinite' }),
  })) {
    for (const page of list?.pages ?? []) {
      const match = page.data.find((item) => item.id === agentId)
      if (match) return match
    }
  }

  for (const [, list] of queryClient.getQueriesData<AgentAppPagination>({
    queryKey: consoleQuery.agent.get.key({ type: 'query' }),
  })) {
    const match = list?.data.find((item) => item.id === agentId)
    if (match) return match
  }

  return undefined
}
