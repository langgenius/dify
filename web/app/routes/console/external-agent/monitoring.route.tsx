import { useParams } from 'react-router'
import { ExternalAgentMonitoringPage } from '@/features/agent-v2/external-agent/monitoring/page'

export function Component() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <ExternalAgentMonitoringPage key={agentId} agentId={agentId} />
}
