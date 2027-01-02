import { useParams } from 'react-router'
import { DocumentsPage } from '@/features/new-rag/documents/page'

export function Component() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <DocumentsPage knowledgeSpaceId={knowledgeSpaceId} />
}
