import { useParams } from 'react-router'
import Settings from '@/app/components/datasets/documents/detail/settings'

const DocumentSettings = () => {
  const { datasetId = '', documentId = '' } = useParams<{ datasetId: string; documentId: string }>()

  return <Settings datasetId={datasetId} documentId={documentId} />
}

export default DocumentSettings
