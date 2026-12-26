import { useParams } from 'react-router'
import DatasetUpdateForm from '@/app/components/datasets/create'

export function Component() {
  const { datasetId = '' } = useParams<{ datasetId: string }>()

  return <DatasetUpdateForm datasetId={datasetId} />
}
