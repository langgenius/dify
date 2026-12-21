import type { CallTargetIdentity } from '@dify/contracts/api/console/agent/types.gen'
import type { AgentConfigApiContext } from '../config-context'
import { consoleQuery } from '@/service/console'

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
