import Main from '@/app/components/datasets/hit-testing'
import { useParams } from '@/next/navigation'

const HitTesting = () => {
  const { datasetId = '' } = useParams<{ datasetId: string }>()

  return <Main datasetId={datasetId} />
}

export default HitTesting
