import { useParams } from 'react-router'
import Main from '@/app/components/datasets/hit-testing'

const HitTesting = () => {
  const { datasetId = '' } = useParams<{ datasetId: string }>()

  return <Main datasetId={datasetId} />
}

export default HitTesting
