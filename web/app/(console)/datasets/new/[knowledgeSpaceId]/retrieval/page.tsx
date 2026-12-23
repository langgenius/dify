import { RetrievalTestPage } from '@/features/new-rag/retrieval/page'
import { useParams } from '@/next/navigation'

export default function Page() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <RetrievalTestPage knowledgeSpaceId={knowledgeSpaceId} />
}
