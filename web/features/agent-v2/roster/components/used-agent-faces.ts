import type { AgentAppPagination } from '@dify/contracts/api/console/agent/types.gen'
import type { InfiniteData, QueryClient } from '@tanstack/react-query'
import { extractUsedAgentFaceIds } from '@/app/components/base/agent-faces/selection'
import { consoleQuery } from '@/service/console'

/** Best effort: covers the roster pages already loaded, without requesting more. */
export function readUsedAgentFaces(queryClient: QueryClient) {
  const rosters = queryClient.getQueriesData<InfiniteData<AgentAppPagination>>({
    queryKey: consoleQuery.agent.get.key({ type: 'infinite' }),
  })
  return extractUsedAgentFaceIds(
    rosters.flatMap(([, roster]) => roster?.pages.flatMap((page) => page.data) ?? []),
  )
}
