import { AgentMonitoringPage } from '@/features/agent-v2/agent-detail/monitoring/page'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <AgentMonitoringPage agentId={agentId} />
}
