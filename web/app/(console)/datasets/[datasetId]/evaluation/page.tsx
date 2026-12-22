import EvaluationPlanGuard from '@/app/components/billing/evaluation-plan-guard'
import Evaluation from '@/app/components/evaluation'
import { useParams } from '@/next/navigation'

const Page = () => {
  const { datasetId = '' } = useParams<{ datasetId: string }>()

  return (
    <EvaluationPlanGuard fallbackHref={`/datasets/${datasetId}/documents`} resourceType="datasets">
      <Evaluation resourceType="datasets" resourceId={datasetId} />
    </EvaluationPlanGuard>
  )
}

export default Page
