import { skipToken, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { canCreateAgentsAtom, canImportAgentsAtom } from '@/context/permission-state'
import { resourceAccessConfigAvailableAtom } from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'
import { getAgentACLCapabilities } from './acl'

export function useCanCreateAgents() {
  return useAtomValue(canCreateAgentsAtom)
}

export function useCanImportAgents() {
  return useAtomValue(canImportAgentsAtom)
}

export function useAgentPermissions(agentId: string | undefined) {
  const resourceAccessConfigAvailable = useAtomValue(resourceAccessConfigAvailableAtom)
  const agentQuery = useQuery(
    consoleQuery.agent.byAgentId.get.queryOptions({
      input: agentId ? { params: { agent_id: agentId } } : skipToken,
    }),
  )

  const capabilities = getAgentACLCapabilities(agentQuery.data?.permission_keys, {
    resourceAccessConfigAvailable,
  })
  return {
    agentQuery,
    ...capabilities,
  }
}
