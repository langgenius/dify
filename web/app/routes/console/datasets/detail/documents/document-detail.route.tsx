import { useParams } from 'react-router'
import MainDetail from '@/app/components/datasets/documents/detail'

export function Component() {
  const { datasetId = '', documentId = '' } = useParams<{ datasetId: string; documentId: string }>()

  return <MainDetail key={documentId} datasetId={datasetId} documentId={documentId} />
}
