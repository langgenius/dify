import { useParams } from 'react-router'
import DatasetUpdateForm from '@/app/components/datasets/create'

const Create = () => {
  const { datasetId = '' } = useParams<{ datasetId: string }>()

  return <DatasetUpdateForm datasetId={datasetId} />
}

export default Create
