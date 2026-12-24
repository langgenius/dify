import { getRouteMetadata } from '@/app/route-metadata'
import { ExternalAgentMonitoringPage } from '@/features/agent-v2/external-agent/monitoring/page'
import { useParams } from '@/next/navigation'

export function generateMetadata() {
  return getRouteMetadata('agentRoster', ($) => $['external.overview.monitoring'])
}

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <ExternalAgentMonitoringPage key={agentId} agentId={agentId} />
}
