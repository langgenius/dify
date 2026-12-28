import type { QueryClient } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'

export function invalidateAgentWorkingDirectoryFiles({
  appId,
  conversationId,
  nodeId,
  queryClient,
}: {
  appId?: string
  conversationId?: string | null
  nodeId?: string
  queryClient: QueryClient
}) {
  if (appId && nodeId) {
    void invalidateQueryKeys(queryClient, [
      consoleQuery.apps.byAppId.workflowRuns.byWorkflowRunId.agentNodes.byNodeId.sandbox.files.get.key(
        { type: 'query' },
      ),
    ])
    return
  }

  if (!conversationId) return

  void invalidateQueryKeys(queryClient, [
    consoleQuery.agent.byAgentId.sandbox.files.get.key({ type: 'query' }),
  ])
}
