import { useParams } from 'react-router'
import { DocumentDetailPage } from '@/features/new-rag/documents/detail/page'

export function Component() {
  const { documentId = '', knowledgeSpaceId = '' } = useParams<{
    documentId: string
    knowledgeSpaceId: string
  }>()

  return (
    <DocumentDetailPage
      key={documentId}
      documentId={documentId}
      knowledgeSpaceId={knowledgeSpaceId}
    />
  )
}
