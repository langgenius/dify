import { useParams } from 'react-router'
import { ExternalAgentOverviewPage } from '@/features/agent-v2/external-agent/overview/page'

export function Component() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <ExternalAgentOverviewPage key={agentId} agentId={agentId} />
}
