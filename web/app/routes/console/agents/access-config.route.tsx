import { useParams } from 'react-router'
import { AgentAccessConfigPage } from '@/features/agent-v2/agent-detail/access-config/page'

export function Component() {
  const { agentId = '' } = useParams<{ agentId: string }>()
  return <AgentAccessConfigPage agentId={agentId} />
}
