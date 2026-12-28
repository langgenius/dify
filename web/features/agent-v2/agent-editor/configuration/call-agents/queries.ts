import type { CallTargetIdentity } from '@dify/contracts/api/console/agent/types.gen'
import type { AgentConfigApiContext } from '../config-context'
import { skipToken, useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { useWorkflowConfig } from '../config-context'

export function useCallAgentReferences(agentId?: string) {
  const workflow = useWorkflowConfig()
  const meta = { errorToast: false as const }
  return useQuery(
    workflow
      ? consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.callAgents.references.get.queryOptions(
          {
            input: agentId
              ? { params: { app_id: workflow.appId, node_id: workflow.nodeId } }
              : skipToken,
            meta,
          },
        )
      : consoleQuery.agent.byAgentId.composer.callAgents.references.get.queryOptions({
          input: agentId ? { params: { agent_id: agentId } } : skipToken,
          meta,
        }),
  )
}

export function callAgentCardOptions(
  parent: string | NonNullable<AgentConfigApiContext['workflow']>,
  target: CallTargetIdentity,
) {
  const params = { kind: target.kind, target_id: target.id }
  const options = { meta: { errorToast: false as const }, retry: false, staleTime: 0 }
  return typeof parent !== 'string'
    ? consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.callAgents.byKind.byTargetId.card.get.queryOptions(
        {
          input: { params: { ...params, app_id: parent.appId, node_id: parent.nodeId } },
          ...options,
        },
      )
    : consoleQuery.agent.byAgentId.composer.callAgents.byKind.byTargetId.card.get.queryOptions({
        input: { params: { ...params, agent_id: parent } },
        ...options,
      })
}
