import type {
  AgentAppPublishedReferenceResponse,
  AgentAppReferenceResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import { getAgentDetailPath } from './agent-detail/routes'

// Keep publication impact separate. Only application-level views combine the two lists.
export function referencingApps<T extends AgentAppPublishedReferenceResponse>(
  agentId: string,
  workflows: readonly T[] = [],
  callers: readonly AgentAppReferenceResponse[] = [],
) {
  const apps = new Map<string, T | AgentAppReferenceResponse>()
  for (const workflow of workflows) apps.set(workflow.app_id, workflow)
  for (const caller of callers) {
    if (caller.agent_id !== agentId && !apps.has(caller.app_id)) apps.set(caller.app_id, caller)
  }
  return [...apps.values()]
}

export function getReferencedAppPath(appId: string, agentId?: string | null) {
  return agentId
    ? getAgentDetailPath(encodeURIComponent(agentId), 'configure')
    : `/app/${encodeURIComponent(appId)}/workflow`
}
