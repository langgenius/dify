import { useParams } from 'react-router'
import { DocumentDetailPage } from '@/features/new-rag/documents/detail/page'

export default function Page() {
  const { documentId = '', knowledgeSpaceId = '' } = useParams<{
    documentId: string
    knowledgeSpaceId: string
  }>()

  return <DocumentDetailPage documentId={documentId} knowledgeSpaceId={knowledgeSpaceId} />
}
