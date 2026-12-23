import EvaluationPlanGuard from '@/app/components/billing/evaluation-plan-guard'
import Evaluation from '@/app/components/evaluation'
import { useParams } from '@/next/navigation'

const Page = () => {
  const { appId = '' } = useParams<{ appId: string }>()

  return (
    <EvaluationPlanGuard fallbackHref={`/app/${appId}/overview`} resourceType="apps">
      <Evaluation resourceType="apps" resourceId={appId} />
    </EvaluationPlanGuard>
  )
}

export default Page
