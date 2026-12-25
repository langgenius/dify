import { useParams } from 'react-router'
import Main from '@/app/components/datasets/hit-testing'

export function Component() {
  const { datasetId = '' } = useParams<{ datasetId: string }>()

  return <Main datasetId={datasetId} />
}
