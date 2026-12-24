import DatasetUpdateForm from '@/app/components/datasets/create'
import { useParams } from '@/next/navigation'

const Create = () => {
  const { datasetId = '' } = useParams<{ datasetId: string }>()

  return <DatasetUpdateForm datasetId={datasetId} />
}

export default Create
