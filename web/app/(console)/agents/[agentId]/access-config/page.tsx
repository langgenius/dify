import { AgentAccessConfigPage } from '@/features/agent-v2/agent-detail/access-config/page'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()
  return <AgentAccessConfigPage agentId={agentId} />
}
