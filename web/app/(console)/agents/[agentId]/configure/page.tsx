import { useParams } from 'react-router'
import { AgentConfigurePage } from '@/features/agent-v2/agent-editor/roster-page'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <AgentConfigurePage agentId={agentId} />
}
