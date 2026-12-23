import { useParams } from '@/next/navigation'
import { ExternalAgentDetailSidebar } from './detail-sidebar'

export function ExternalAgentDetailSidebarSlot() {
  const { agentId = '' } = useParams<{ agentId: string }>()
  return <ExternalAgentDetailSidebar agentId={agentId} />
}
