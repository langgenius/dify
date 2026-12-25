import { useParams } from 'react-router'
import EvaluationPlanGuard from '@/app/components/billing/evaluation-plan-guard'
import { AgentEvaluationPage } from '@/features/agent-v2/agent-detail/evaluation/page'

export default function Page() {
  const { agentId = '' } = useParams<{ agentId: string }>()

  return (
    <EvaluationPlanGuard fallbackHref={`/agents/${agentId}/configure`} resourceType="agents">
      <AgentEvaluationPage agentId={agentId} />
    </EvaluationPlanGuard>
  )
}
