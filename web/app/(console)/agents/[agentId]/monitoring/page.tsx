import { useParams } from 'react-router'
import { AgentMonitoringPage } from '@/features/agent-v2/agent-detail/monitoring/page'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <AgentMonitoringPage agentId={agentId} />
}
