import { AgentLogsPage } from '@/features/agent-v2/agent-detail/logs/page'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <AgentLogsPage agentId={agentId} />
}
