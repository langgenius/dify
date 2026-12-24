import { useParams } from 'react-router'
import { RetrievalTestPage } from '@/features/new-rag/retrieval/page'

export default function Page() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()

  return <RetrievalTestPage knowledgeSpaceId={knowledgeSpaceId} />
}
