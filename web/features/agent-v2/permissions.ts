'use client'

import { skipToken, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { canCreateAgentsAtom, canImportAgentsAtom } from '@/context/permission-state'
import { retryConsoleResourceDetail } from '@/features/subscription-downgrade/locked-resource-error'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { getAgentACLCapabilities } from './acl'

export function useCanCreateAgents() {
  return useAtomValue(canCreateAgentsAtom)
}

export function useCanImportAgents() {
  return useAtomValue(canImportAgentsAtom)
}

export function useAgentPermissions(agentId: string | undefined) {
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const agentQuery = useQuery(
    consoleQuery.agent.byAgentId.get.queryOptions({
      input: agentId ? { params: { agent_id: agentId } } : skipToken,
      staleTime: 0,
      retry: retryConsoleResourceDetail,
    }),
  )

  const capabilities = getAgentACLCapabilities(agentQuery.data?.permission_keys)
  return {
    agentQuery,
    ...capabilities,
    canAccessConfig: capabilities.canAccessConfig && systemFeatures.rbac_enabled,
  }
}
