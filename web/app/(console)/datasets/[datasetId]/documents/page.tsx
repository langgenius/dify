import Main from '@/app/components/datasets/documents'
import { useParams } from '@/next/navigation'

const Documents = () => {
  const { datasetId = '' } = useParams<{ datasetId: string }>()

  return <Main datasetId={datasetId} />
}

export default Documents
