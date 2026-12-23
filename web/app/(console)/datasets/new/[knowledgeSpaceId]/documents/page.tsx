import { DocumentsPage } from '@/features/new-rag/documents/page'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <DocumentsPage knowledgeSpaceId={knowledgeSpaceId} />
}
