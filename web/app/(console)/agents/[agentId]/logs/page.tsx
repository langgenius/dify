import { useParams } from 'react-router'
import { AgentLogsPage } from '@/features/agent-v2/agent-detail/logs/page'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <AgentLogsPage agentId={agentId} />
}
