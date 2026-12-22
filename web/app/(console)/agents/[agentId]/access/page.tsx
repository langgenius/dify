import { AgentAccessPage } from '@/features/agent-v2/agent-detail/access/page'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <AgentAccessPage agentId={agentId} />
}
