import { useParams } from 'react-router'
import Settings from '@/app/components/datasets/documents/detail/settings'

export function Component() {
  const { datasetId = '', documentId = '' } = useParams<{ datasetId: string; documentId: string }>()

  return <Settings key={documentId} datasetId={datasetId} documentId={documentId} />
}
