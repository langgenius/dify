import { useParams } from 'react-router'
import EvaluationPlanGuard from '@/app/components/billing/evaluation-plan-guard'
import Evaluation from '@/app/components/evaluation'

export function Component() {
  const { appId = '' } = useParams<{ appId: string }>()

  return (
    <EvaluationPlanGuard fallbackHref={`/app/${appId}/overview`} resourceType="apps">
      <Evaluation resourceType="apps" resourceId={appId} />
    </EvaluationPlanGuard>
  )
}
