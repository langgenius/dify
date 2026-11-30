import type { AgentInviteOptionResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { AgentRosterNodeData } from './types'

export const AGENT_SELECTOR_PAGE_SIZE = 8

export function toAgentRosterNodeData(agent: AgentInviteOptionResponse): AgentRosterNodeData {
  return {
    description: agent.description,
    icon: agent.icon,
    icon_background: agent.icon_background,
    icon_type: agent.icon_type,
    id: agent.id,
    name: agent.name,
    role: agent.role,
  }
}
