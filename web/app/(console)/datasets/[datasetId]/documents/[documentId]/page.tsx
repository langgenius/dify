import { useParams } from 'react-router'
import MainDetail from '@/app/components/datasets/documents/detail'

const DocumentDetail = () => {
  const { datasetId = '', documentId = '' } = useParams<{ datasetId: string; documentId: string }>()

  return <MainDetail datasetId={datasetId} documentId={documentId} />
}

export default DocumentDetail
