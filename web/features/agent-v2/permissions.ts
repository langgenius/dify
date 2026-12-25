import { skipToken, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { canCreateAgentsAtom, canImportAgentsAtom } from '@/context/permission-state'
import { retryConsoleResourceDetail } from '@/features/subscription-downgrade/locked-resource-error'
import { resourceAccessConfigAvailableAtom } from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'
import { getAgentACLCapabilities } from './acl'

export function useCanCreateAgents() {
  return useAtomValue(canCreateAgentsAtom)
}

export function useCanImportAgents() {
  return useAtomValue(canImportAgentsAtom)
}

export function useAgentACLCapabilities(permissionKeys: readonly string[] | undefined) {
  const resourceAccessConfigAvailable = useAtomValue(resourceAccessConfigAvailableAtom)
  return getAgentACLCapabilities(permissionKeys, { resourceAccessConfigAvailable })
}

export function useAgentPermissions(agentId: string | undefined) {
  const agentQuery = useQuery(
    consoleQuery.agent.byAgentId.get.queryOptions({
      input: agentId ? { params: { agent_id: agentId } } : skipToken,
      staleTime: 0,
      retry: retryConsoleResourceDetail,
    }),
  )

  const capabilities = useAgentACLCapabilities(agentQuery.data?.permission_keys)
  return {
    agentQuery,
    ...capabilities,
  }
}
