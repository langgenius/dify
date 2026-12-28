import { useParams } from 'react-router'
import { ExternalAgentDetailSidebar } from './detail-sidebar'

export function ExternalAgentDetailSidebarSlot() {
  const { agentId = '' } = useParams<{ agentId: string }>()
  return <ExternalAgentDetailSidebar agentId={agentId} />
}
