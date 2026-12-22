import type { AgentCollaborationState } from './client'
import type { useAgentCollaboration } from './use-agent-collaboration'
import { createContext, use } from 'react'

export const AgentCollaborationContext = createContext<ReturnType<
  typeof useAgentCollaboration
> | null>(null)
export const useAgentCollaborationContext = () => use(AgentCollaborationContext)

export const AgentCollaborationSectionContext = createContext<string | null>(null)

export function getOtherEditorTabs(
  { users, currentUserId }: AgentCollaborationState,
  section: string,
) {
  if (!currentUserId) return []
  return users.filter((user) => user.section === section && user.user_id !== currentUserId)
}
