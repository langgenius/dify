import { DocumentDetailPage } from '@/features/new-rag/documents/detail/page'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { documentId = '', knowledgeSpaceId = '' } = useParams<{
    documentId: string
    knowledgeSpaceId: string
  }>()

  return <DocumentDetailPage documentId={documentId} knowledgeSpaceId={knowledgeSpaceId} />
}
