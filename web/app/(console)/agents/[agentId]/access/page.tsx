import { useParams } from 'react-router'
import { AgentAccessPage } from '@/features/agent-v2/agent-detail/access/page'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <AgentAccessPage agentId={agentId} />
}
