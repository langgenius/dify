import { useParams } from 'react-router'
import DatasetAccessConfigPage from '@/app/components/datasets/access-config'

export function Component() {
  const { datasetId = '' } = useParams<{ datasetId: string }>()

  return <DatasetAccessConfigPage datasetId={datasetId} />
}
