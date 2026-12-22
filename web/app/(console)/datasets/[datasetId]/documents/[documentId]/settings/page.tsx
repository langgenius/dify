import Settings from '@/app/components/datasets/documents/detail/settings'
import { useParams } from '@/next/navigation'

const DocumentSettings = () => {
  const { datasetId = '', documentId = '' } = useParams<{ datasetId: string; documentId: string }>()

  return <Settings datasetId={datasetId} documentId={documentId} />
}

export default DocumentSettings
