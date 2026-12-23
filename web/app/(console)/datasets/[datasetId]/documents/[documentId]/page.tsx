import MainDetail from '@/app/components/datasets/documents/detail'
import { useParams } from '@/next/navigation'

const DocumentDetail = () => {
  const { datasetId = '', documentId = '' } = useParams<{ datasetId: string; documentId: string }>()

  return <MainDetail datasetId={datasetId} documentId={documentId} />
}

export default DocumentDetail
