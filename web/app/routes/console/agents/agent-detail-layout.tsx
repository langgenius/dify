import { useParams } from 'react-router'
import { AgentDetailLayout } from '@/features/agent-v2/agent-detail/layout'
import { RouteOutlet } from '../../helpers'

export function Component() {
  const { agentId = '' } = useParams<{ agentId: string }>()
  return (
    <AgentDetailLayout key={agentId} agentId={agentId}>
      <RouteOutlet />
    </AgentDetailLayout>
  )
}
