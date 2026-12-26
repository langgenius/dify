import type { AgentAppPartial } from '@dify/contracts/api/console/agent/types.gen'
import type { InfiniteData, QueryClient } from '@tanstack/react-query'
import { extractUsedAgentFaceIds } from '@/app/components/base/agent-faces/selection'
import { consoleQuery } from '@/service/console'

type CachedAgentListPage = {
  data?: readonly Pick<AgentAppPartial, 'icon' | 'icon_background'>[]
}

/** Best effort: covers the agents already loaded, without requesting more. */
export function readUsedAgentFaces(queryClient: QueryClient) {
  const cachedLists = queryClient.getQueriesData<
    InfiniteData<CachedAgentListPage> | CachedAgentListPage
  >({ queryKey: consoleQuery.agent.get.key() })
  return extractUsedAgentFaceIds(
    cachedLists.flatMap(([, list]) => {
      if (!list) return []
      return 'pages' in list ? list.pages.flatMap((page) => page.data ?? []) : (list.data ?? [])
    }),
  )
}
