import EvaluationPlanGuard from '@/app/components/billing/evaluation-plan-guard'
import { AgentDetailPage } from '@/features/agent-v2/agent-detail/page'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return (
    <EvaluationPlanGuard fallbackHref={`/agents/${agentId}/configure`} resourceType="agents">
      <AgentDetailPage agentId={agentId} section="evaluation" />
    </EvaluationPlanGuard>
  )
}
