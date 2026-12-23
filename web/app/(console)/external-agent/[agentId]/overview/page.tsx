import { getRouteMetadata } from '@/app/route-metadata'
import { ExternalAgentOverviewPage } from '@/features/agent-v2/external-agent/overview/page'
import { useParams } from '@/next/navigation'

export function generateMetadata() {
  return getRouteMetadata('agentRoster', ($) => $['external.overview.title'])
}

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <ExternalAgentOverviewPage agentId={agentId} />
}
