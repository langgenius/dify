'use client'

import { skipToken, useQuery } from '@tanstack/react-query'
import { DetailSidebarFrame } from '@/app/components/detail-sidebar'
import { isQuotaLockedConsoleResource } from '@/features/subscription-downgrade/locked-resource-error'
import { usePathname } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { AgentDetailSection, AgentDetailTop } from './navigation'
import { getAgentIdFromPathname } from './routes'

export function AgentDetailSidebar() {
  const agentId = getAgentIdFromPathname(usePathname())
  const { error } = useQuery(
    consoleQuery.agent.byAgentId.get.queryOptions({
      input: agentId ? { params: { agent_id: agentId } } : skipToken,
      enabled: false,
    }),
  )
  if (isQuotaLockedConsoleResource(error)) return null

  return (
    <DetailSidebarFrame
      renderTop={({ expand, onToggle }) => <AgentDetailTop expand={expand} onToggle={onToggle} />}
      renderSection={({ expand }) => <AgentDetailSection expand={expand} />}
    />
  )
}
