import { AgentDetailPage } from '@/features/agent-v2/agent-detail/page'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()
  return <AgentDetailPage agentId={agentId} section="access-config" />
}
