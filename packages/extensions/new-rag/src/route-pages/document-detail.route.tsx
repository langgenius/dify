import { DocumentDetailPage } from '@dify-ext/new-rag/documents/detail/page'
import { useParams } from 'react-router'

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
