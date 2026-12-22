import { AgentConfigurePage } from '@/features/agent-v2/agent-editor/roster-page'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return <AgentConfigurePage agentId={agentId} />
}
