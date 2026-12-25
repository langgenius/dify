import { skipToken, useQuery } from '@tanstack/react-query'
import { useLocation } from 'react-router'
import { DetailSidebarFrame } from '@/app/components/detail-sidebar'
import { isQuotaLockedConsoleResource } from '@/features/subscription-downgrade/locked-resource-error'
import { consoleQuery } from '@/service/console'
import { AgentDetailSection, AgentDetailTop } from './navigation'
import { getAgentIdFromPathname } from './routes'

export function AgentDetailSidebar() {
  const agentId = getAgentIdFromPathname(useLocation().pathname)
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
